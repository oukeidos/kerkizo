"""Create temporary review bundles and restore archived local review files."""

import argparse
import base64
import json
import re
import shutil
import subprocess
import tempfile
import tomllib
import zipfile
import zlib
from pathlib import Path

from .formats import digest, sha
from .i18n import tr
from .restore_media import relative


def location(root, name):
    path = (root / relative(name)).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(name)
    return path


def checked(data, expected):
    if sha(data) != expected:
        raise ValueError(
            tr("Review data fingerprint mismatch · {digest}").format(digest=expected)
        )
    return data


def page(raw, folder):
    """Share identical inline audio and images between pages in this folder."""
    types = {
        b"image/jpeg": "jpg",
        b"image/png": "png",
        b"audio/mpeg": "mp3",
        b"audio/wav": "wav",
        b"audio/flac": "flac",
    }

    def reference(match):
        data = base64.b64decode(match[3], validate=True)
        key = sha(data)
        name = "assets/" + key + "." + types[match[2]]
        target = location(folder, name)
        target.parent.mkdir(exist_ok=True)
        if not target.exists():
            with target.open("xb") as stream:
                stream.write(data)
        if digest(target) != key:
            raise ValueError(name)
        return match[1] + name.encode()

    return re.sub(
        rb"""(\bsrc\s*=\s*["'])data:(image/jpeg|image/png|audio/mpeg|audio/wav|audio/flac);base64,([a-zA-Z0-9+/]+=*)(?=["'])""",
        reference,
        raw,
    )


def preview(unit, subtitle, start, end, out, *, expected=None):
    """Render an excerpt from a full-length subtitle track, in milliseconds."""
    if type(start) is not int or type(end) is not int or not 0 <= start < end:
        raise ValueError(tr("Invalid review interval"))
    config = tomllib.loads((unit / "inputs/media.toml").read_text())
    source = (unit / config["path"]).resolve(strict=True)
    caption = location(unit, subtitle)
    ext = caption.suffix.lower()
    if ext not in {".srt", ".ass"}:
        raise ValueError(tr("Choose an SRT or ASS file"))
    data = caption.read_bytes()
    track = "track" + ext
    effect = "subtitles=" + track
    if ext == ".ass":
        from .ass import inspect

        report = inspect(data)
        if report["status"] != "editable":
            raise ValueError(
                tr("Unsupported ASS · {issues}").format(issues=report["issues"][:3])
            )
        effect = "ass=" + track
        record = dict(
            version=1,
            subtitle=str(subtitle),
            start=start,
            end=end,
            subtitle_sha256=sha(data),
            media_sha256=config.get("media_sha256"),
            audio_index=int(config["audio_index"]),
            ffmpeg=subprocess.check_output(
                ["ffmpeg", "-version"], text=True
            ).splitlines()[0],
        )
        if expected is not None and record != expected:
            raise ValueError(tr("Review video input mismatch"))
    elif expected is not None:
        raise ValueError(tr("An ASS replay record is required"))
    with tempfile.TemporaryDirectory(dir=out) as folder:
        (Path(folder) / track).write_bytes(data)
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-n",
                "-ss",
                str(start / 1000),
                "-i",
                source,
                "-t",
                str((end - start) / 1000),
                "-map",
                "0:V:0",
                "-map",
                f"0:a:{int(config['audio_index'])}",
                "-vf",
                f"scale='min(1280,iw)':-2,settb=1/1000,setpts=PTS+{start},{effect},setpts=PTS-{start}",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-movflags",
                "+faststart",
                out.resolve() / "preview.mp4",
            ],
            cwd=folder,
            check=True,
        )
    if ext == ".ass":
        record["preview_sha256"] = digest(out / "preview.mp4")
        with (out / "preview.json").open("x") as f:
            json.dump(record, f, ensure_ascii=False, indent=2)


def replay(unit, manifest, out):
    record = json.loads(manifest.read_bytes())
    fingerprint = record.pop("preview_sha256")
    preview(
        unit, record["subtitle"], record["start"], record["end"], out, expected=record
    )
    if digest(out / "preview.mp4") != fingerprint:
        raise ValueError(tr("Recreated review video fingerprint mismatch"))


def bundle(root, names, dest):
    """Include only the requested files, preserving their relative links."""
    paths = {}
    for name in names:
        path = location(root, name)
        if (
            not path.is_file()
            or path.name.startswith(".env")
            or path.suffix.lower() == ".zip"
        ):
            raise ValueError(name)
        paths[str(relative(name))] = path
    with zipfile.ZipFile(dest, "x", compression=zipfile.ZIP_DEFLATED) as z:
        for name, path in paths.items():
            z.write(path, name)
    with zipfile.ZipFile(dest) as z:
        if z.testzip() is not None:
            raise ValueError(tr("ZIP verification failed"))


def deflate(data, level):
    if level is None:
        return data
    encoder = zlib.compressobj(level, zlib.DEFLATED, -15)
    return encoder.compress(data) + encoder.flush()


def assemble(row, get):
    """Keep archive metadata and HTML edits, never another copy of the payload."""
    if "members" in row:
        parts = []
        for prefix, key, level in row["members"]:
            parts.extend([base64.b64decode(prefix), deflate(get(key), level)])
        parts.append(base64.b64decode(row["tail"]))
    else:
        raw = checked(get(row["page"], original=False), row["compact"])
        start = 0
        parts = []
        for pos, length, prefix, key in row["edits"]:
            parts.extend([raw[start:pos], prefix.encode()])
            if key:
                parts.append(base64.b64encode(get(key)))
            start = pos + length
        parts.append(raw[start:])
    return checked(b"".join(parts), row["sha256"])


class Review:
    def __init__(self, unit, out):
        self.unit = unit.resolve()
        self.out = out.resolve()
        self.plan = json.loads((unit / "review-restore.json").read_bytes())
        if self.plan["version"] != 1:
            raise ValueError(tr("Invalid restore manifest version"))
        self.files = self.plan["files"]
        self.active = set()

    def get(self, key, original=True):
        if original and key in self.files:
            return self.restore(key).read_bytes()
        return location(self.unit, key).read_bytes()

    def restore(self, key):
        target = location(self.out, key)
        row = self.files[key]
        if target.exists():
            if digest(target) != row["sha256"]:
                raise ValueError(key)
            return target
        if key in self.active:
            raise ValueError(tr("Circular reference"))
        self.active.add(key)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            if "job" in row:
                self.render(row["job"])
            elif "clip" in row:
                from .raw_media import extract

                info = json.loads(
                    location(self.unit, Path(key).parent / "manifest.json").read_bytes()
                )
                with tempfile.TemporaryDirectory() as td:
                    folder = Path(td) / "clip"
                    extract(
                        self.media(),
                        folder,
                        *info["requested_ms"],
                        audio=info["audio"],
                        channel=info["channel"],
                        pad=info["pad_ms"],
                        speed=info["speed"],
                        frames=[f["requested_ms"] for f in info["frames"]],
                    )
                    with target.open("xb") as stream:
                        stream.write(
                            checked((folder / target.name).read_bytes(), row["sha256"])
                        )
            else:
                data = assemble(row, self.get)
                with target.open("xb") as stream:
                    stream.write(data)
            if not target.exists() or digest(target) != row["sha256"]:
                raise ValueError(
                    tr("Restored file fingerprint mismatch · {file}").format(file=key)
                )
            return target
        finally:
            self.active.remove(key)

    def media(self):
        config = tomllib.loads((self.unit / "inputs/media.toml").read_text())
        if config["media_sha256"] != self.plan["media_sha256"]:
            raise ValueError(tr("Edition mismatch"))
        return (self.unit / config["path"]).resolve(strict=True)

    def render(self, index):
        job = self.plan["jobs"][index]
        folder = relative(job["folder"])
        cwd = location(self.out, folder)
        cwd.mkdir(parents=True, exist_ok=True)
        for key in job["deps"]:
            self.restore(key)
        for name, fingerprint in job["inputs"].items():
            data = checked(
                location(self.unit, folder / relative(name)).read_bytes(), fingerprint
            )
            if name.endswith(".list"):
                for line in data.decode().splitlines():
                    if not re.fullmatch(
                        r"ffconcat version 1\.0|duration [0-9.]+|file '[A-Za-z0-9-]+\.mp4'",
                        line,
                    ):
                        raise ValueError(tr("Invalid video list"))
            path = location(cwd, name)
            if not path.exists():
                with path.open("xb") as f:
                    f.write(data)
            if digest(path) != fingerprint:
                raise ValueError(name)
        args = job["args"]
        if not args or args[0] != "ffmpeg" or "-n" not in args:
            raise ValueError(tr("Invalid FFmpeg settings"))
        validate_command(job)
        cmd = [
            a.replace("{unit}", str(self.unit)).replace(
                "{media}", str(self.media()) if a == "{media}" else ""
            )
            for a in args
        ]
        subprocess.run(cmd, cwd=cwd, check=True)
        for name, expected in job["outputs"].items():
            if digest(location(cwd, name)) != expected:
                raise ValueError(
                    tr("Video or audio fingerprint mismatch · {file}").format(file=name)
                )

    def export(self, names):
        for key in names:
            if key not in self.files and key not in self.plan.get("views", {}):
                raise ValueError(
                    tr("Missing from restore manifest · {file}").format(file=key)
                )
            if key in self.plan.get("views", {}):
                for item in self.plan["views"][key]:
                    self.restore(item)
            if key in self.files:
                self.restore(key)
            else:
                target = location(self.out, key)
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as stream:
                    stream.write(self.get(key))


def validate_command(job):
    """Allow only local inputs and relative audio/video outputs in saved jobs."""
    flags = {"-n", "-sn", "-nostdin", "-copyts", "-xerror"}
    values = {
        "-loglevel",
        "-v",
        "-t",
        "-ss",
        "-threads",
        "-filter_complex_threads",
        "-filter_threads",
        "-map",
        "-map_metadata",
        "-map_chapters",
        "-vf",
        "-filter_complex",
        "-af",
        "-c:v",
        "-c:a",
        "-b:a",
        "-r",
        "-pix_fmt",
        "-movflags",
        "-ar",
        "-ac",
        "-preset",
        "-crf",
        "-i",
        "-f",
        "-safe",
    }
    args = iter(job["args"][1:])
    outputs = set()
    for option in args:
        if option in flags:
            continue
        if option in values:
            value = next(args)
            if option == "-i" and value != "{media}":
                if not re.fullmatch(r"[a-zA-Z0-9_./-]+\.(mp4|meta|list)", value):
                    raise ValueError(value)
                relative(value)
            if option == "-f" and value not in ("concat", "ffmetadata"):
                raise ValueError(value)
            if option in ("-vf", "-af", "-filter_complex") and re.search(
                r"movie|zmq|sendcmd|textfile|https?://|[.][.]/", value
            ):
                raise ValueError(tr("Unsupported filter"))
            continue
        if option not in job["outputs"] or not re.fullmatch(
            r"[a-zA-Z0-9_./-]+\.(mp4|wav)", option
        ):
            raise ValueError(option)
        relative(option)
        outputs.add(option)
    if outputs != set(job["outputs"]):
        raise ValueError(tr("Output path mismatch"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("zip", "restore", "preview", "replay"):
        sub = commands.add_parser(action)
        sub.add_argument("root", type=Path)
        if action == "preview":
            sub.add_argument("subtitle")
            sub.add_argument("start", type=int)
            sub.add_argument("end", type=int)
        elif action == "replay":
            sub.add_argument("manifest", type=Path)
        else:
            sub.add_argument("files", nargs="+")
    args = parser.parse_args()
    out = Path(tempfile.mkdtemp(prefix="kerkizo-review-", dir="/tmp"))
    try:
        if args.action == "zip":
            result = out / "review.zip"
            bundle(args.root, args.files, result)
        elif args.action == "preview":
            result = out / "preview.mp4"
            preview(args.root, args.subtitle, args.start, args.end, out)
        elif args.action == "replay":
            result = out / "preview.mp4"
            replay(args.root, args.manifest, out)
        else:
            Review(args.root, out).export(args.files)
            result = location(out, args.files[0]) if len(args.files) == 1 else out
    except BaseException:
        shutil.rmtree(out)
        raise
    print(result)


if __name__ == "__main__":
    main()

"""Rebuild selected temporary run files offline, into a new directory."""

import argparse
import json
import subprocess
import tempfile
import tomllib
from pathlib import Path

from . import raw_media
from .formats import digest, sha
from .i18n import tr


def relative(name):
    p = Path(name)
    if p.is_absolute() or ".." in p.parts or not p.parts:
        raise ValueError(name)
    return p


def extract(source, recipes, tmp):
    args = ["ffmpeg", "-nostdin", "-n", "-v", "error", "-xerror"]
    if any(r["mode"] == "timed" for r in recipes.values()):
        args.append("-copyts")
    args.extend(["-i", str(source.resolve(strict=True))])
    modes = {
        "mono": ["-ac", "1"],
        "timed": ["-ac", "1", "-af", "aresample=16000:first_pts=0"],
        "stereo": ["-af", "pan=mono|c0=0.5*FL+0.5*FR"],
        "center": ["-af", "pan=mono|c0=FC"],
    }
    paths = {}
    for i, (key, rec) in enumerate(recipes.items()):
        paths[key] = tmp / f"{i}.wav"
        args.extend(
            [
                "-map",
                f"0:{int(rec['stream'])}",
                "-vn",
                *modes[rec["mode"]],
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                str(paths[key]),
            ]
        )
    if recipes:
        subprocess.run(args, check=True)
    return paths


def rebuild(root, plan, paths, out, media=None):
    for key, path in paths.items():
        if digest(path) != plan["sources"][key]["sha256"]:
            raise ValueError(
                tr("Extracted audio fingerprint mismatch · {file}").format(file=key)
            )
    out.mkdir(mode=0o700, parents=True)
    for name, row in plan["files"].items():
        path = relative(name)
        target = out / path
        if "clip" in row:
            info = json.loads((root / path.parent / "manifest.json").read_bytes())
            with tempfile.TemporaryDirectory() as temp:
                folder = Path(temp) / "check"
                raw_media.extract(
                    media,
                    folder,
                    *info["requested_ms"],
                    audio=info["audio"],
                    channel=info["channel"],
                    pad=info["pad_ms"],
                    speed=info["speed"],
                    frames=[f["requested_ms"] for f in info["frames"]],
                )
                raw = (folder / path.name).read_bytes()
        else:
            head = bytes.fromhex(row.get("header", ""))
            with paths[row["source"]].open("rb") as f:
                f.seek(row["offset"])
                raw = head + f.read(row["size"] - len(head))
        if sha(raw) != row["sha256"]:
            raise ValueError(
                tr("Restored file fingerprint mismatch · {file}").format(file=name)
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as f:
            f.write(raw)


def restore(root, unit, out, only=None):
    plan = json.loads((root / "media-restore.json").read_bytes())
    if plan["version"] != 1:
        raise ValueError(tr("Unsupported restore manifest"))
    config = tomllib.loads((unit / "inputs/media.toml").read_text())
    media = Path(config["path"])
    if not media.is_absolute():
        media = unit / media
    if config["media_sha256"] != plan["media_sha256"]:
        raise ValueError(tr("Edition mismatch"))
    if out.exists():
        raise FileExistsError(out)
    if only:
        plan["files"] = {key: plan["files"][key] for key in only}
    keys = {r.get("source") for r in plan["files"].values()}
    recipes = {k: v for k, v in plan["sources"].items() if k in keys}
    with tempfile.TemporaryDirectory(prefix="kerkizo-") as temp:
        paths = extract(media, recipes, Path(temp))
        rebuild(root, plan, paths, out, media)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("root", "unit", "out"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--only", nargs="+")
    restore(**vars(parser.parse_args()))

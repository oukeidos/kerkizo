"""Local media only. All times are milliseconds relative to the container start."""

import argparse
import hashlib
import json
import re
import subprocess as sp
import tempfile
import wave
from pathlib import Path


def channel_filter(channel):
    if channel == "mono":
        return ""
    if not re.fullmatch(r"c[0-9]+", channel):
        raise ValueError("channel")
    return "pan=mono|c0=" + channel + ","


def fingerprint(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def info(path):
    return json.loads(
        sp.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-protocol_whitelist",
                "file",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                path,
            ]
        )
    )


def ff(*args, trace=False):
    return sp.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "info" if trace else "error",
            "-n",
            *args,
        ],
        check=True,
        stderr=sp.PIPE if trace else None,
        text=True,
    ).stderr


def duration(p):
    with wave.open(str(p)) as w:
        return round(1000 * w.getnframes() / w.getframerate())


def extract(
    source, out, start, end, *, audio=0, channel="mono", pad=0, speed=1.0, frames=()
):
    source = Path(source).resolve(strict=True)
    if not source.is_file():
        raise ValueError("local file")
    out = Path(out)
    original = source.stat()
    h = fingerprint(source)
    data = info(source)
    fmt = data["format"]
    origin = round(float(fmt.get("start_time", 0)) * 1000)
    limit = round(float(fmt["duration"]) * 1000)
    if "matroska" in fmt["format_name"] and origin > 0:
        limit -= origin
    sounds = [s for s in data["streams"] if s["codec_type"] == "audio"]
    video = any(
        s["codec_type"] == "video" and not s["disposition"].get("attached_pic")
        for s in data["streams"]
    )
    pan = channel_filter(channel)
    if not 0 <= audio < len(sounds) or (
        pan and int(channel[1:]) >= sounds[audio]["channels"]
    ):
        raise ValueError("audio or channel")
    if not (0 <= start < end and start < limit and pad >= 0 and 0.5 <= speed <= 2):
        raise ValueError("time or speed")
    a, b = max(start - pad, 0), min(end + pad, limit)
    if frames and (not video or not all(a <= v < b for v in frames)):
        raise ValueError("frame outside selection")
    out.mkdir(parents=True)

    def seek(ms):
        return ["-protocol_whitelist", "file", "-ss", str(ms / 1000), "-i", source]

    wav = out / "audio.wav"
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / "cut.wav"
        ff(
            *seek(a),
            "-map",
            f"0:a:{audio}",
            "-af",
            pan + "aresample=48000:async=1:first_pts=0",
            "-t",
            str((b - a) / 1000),
            "-ac",
            "1",
            raw,
        )
        measured = duration(raw)
        if not measured:
            raise ValueError("empty cut")
        b = min(b, a + measured)
        length = (b - a) / speed / 1000
        ff("-i", raw, "-af", f"atempo={speed},apad", "-t", str(length), wav)
    if abs(duration(wav) - length * 1000) > 2:
        raise ValueError("audio length")
    for name, filters in [
        ("wave", "showwavespic=s=1024x256"),
        ("spectrum", "showspectrumpic=s=1024x400:legend=disabled"),
    ]:
        ff(
            "-i",
            wav,
            "-filter_complex",
            filters,
            "-frames:v",
            "1",
            out / (name + ".png"),
        )
    result = dict(
        source_sha256=h,
        origin_ms=origin,
        requested_ms=[start, end],
        pad_ms=pad,
        source_ms=[a, b],
        absolute_ms=[origin + a, origin + b],
        audio=audio,
        channel=channel,
        speed=speed,
        wav_ms=duration(wav),
        frames=[],
    )
    if video:
        clip = out / "clip.mp4"
        ff(
            *seek(a),
            "-i",
            wav,
            "-map",
            "0:V:0",
            "-map",
            "1:a:0",
            "-vf",
            f"trim=duration={(b - a) / 1000},setpts=PTS/{speed},pad=ceil(iw/2)*2:ceil(ih/2)*2",
            "-fps_mode",
            "vfr",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            "-t",
            str(length),
            clip,
        )
        desc = info(clip)
        if not any(s["codec_type"] == "video" for s in desc["streams"]):
            raise ValueError("no video in selection")
        result["clip_ms"] = round(float(desc["format"]["duration"]) * 1000)
        for i, at in enumerate(frames):
            path = out / f"frame-{i}.png"
            log = ff(
                *seek(at),
                "-map",
                "0:V:0",
                "-vf",
                "showinfo",
                "-frames:v",
                "1",
                path,
                trace=True,
            )
            m = re.search(r"pts_time:\s*(\S+)", log)
            if not m or not path.exists():
                raise ValueError("frame unavailable")
            actual = at + round(float(m[1]) * 1000)
            if actual >= b:
                raise ValueError("frame beyond cut")
            result["frames"].append(
                dict(
                    file=path.name,
                    requested_ms=at,
                    actual_ms=actual,
                    pts_ms=origin + actual,
                )
            )
    now = source.stat()
    if (original.st_ino, original.st_size, original.st_mtime_ns) != (
        now.st_ino,
        now.st_size,
        now.st_mtime_ns,
    ):
        raise ValueError("source changed")
    result["files"] = {p.name: fingerprint(p) for p in sorted(out.iterdir())}
    (out / "manifest.json").write_text(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "out"):
        parser.add_argument(key)
    for key in ("start", "end"):
        parser.add_argument(key, type=int)
    for key in ("pad", "audio"):
        parser.add_argument("--" + key, type=int, default=0)
    parser.add_argument("--channel", default="mono")
    parser.add_argument("--frames", type=int, nargs="+", default=[])
    parser.add_argument("--speed", type=float, default=1.0)
    print(json.dumps(extract(**vars(parser.parse_args()))))

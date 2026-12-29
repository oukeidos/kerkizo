"""Independent mpv output and editor software frames around the same cue edges."""

import json
import subprocess
import sys
import time
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

from kerkizo.editor.player import Player
from kerkizo.formats import stamp

count = int(sys.argv[1])
rate = sys.argv[2] if len(sys.argv) > 2 else "25"
assert rate in {"24000/1001", "25", "30", "vfr"}
vfr = rate == "vfr"
print("rate", rate)


def pts(index):
    if vfr:
        # Alternate 60 ms and 20 ms picture durations on a 50 Hz time base.
        return 40 * index + 20 * (index % 2)
    return round(index * 1000 / Fraction(rate))


ass_mode = sys.argv[3:] == ["ass"]


def mask(a):
    if ass_mode:
        upper = (a[17:85, :, 0] > 150).sum() > 10
        lower = (a[96:, :, 0] > 150).sum() > 10
        assert upper == lower, ("one region missing", upper, lower)
        return bool(lower)
    return int((a[60:, :, 0] > 150).sum()) > 10


def number(frame):
    # A blank pre-roll frame must never look like frame zero.
    return sum(1 << i for i in range(16) if frame[8, i * 16 + 8, 0] > 128) - 1


def command(*args):
    subprocess.run(list(map(str, args)), check=True, timeout=150)


def edges(data):
    diff = np.diff(np.array(data, dtype=int), prepend=0)
    return np.where(diff == 1)[0], np.where(diff == -1)[0]


with TemporaryDirectory() as tmp:
    root = Path(tmp)
    sub = root / "input.srt"
    video = root / "video.mkv"
    total = 12 * count
    sub.write_text(
        "\n\n".join(
            f"{i + 1}\n{stamp(pts(12 * i + 3))} --> {stamp(pts(12 * i + 9))}\n한글 {i + 1}"
            for i in range(count)
        )
        + "\n"
    )
    if ass_mode:
        from kerkizo.formats import import_srt
        from kerkizo.presentation import new
        from kerkizo.projection import project

        profile = new("body", "signs")
        profile["styles"]["Label"].update(MarginV="170", Fontsize="77")
        body = import_srt(sub.read_bytes(), "body", "ko", "other")
        signs = dict(
            import_srt(sub.read_bytes(), "signs", "ko", "other"), content="signs"
        )
        sub = root / "input.ass"
        sub.write_bytes(
            project(dict(presentation=profile, tracks=[body, signs], links=[]), "ass")[
                0
            ]
        )
    assert 0 < total < 65536
    # Stamp each source frame. The image VO may redraw the same source
    # timestamp, so image filenames alone are not an alignment signal.
    with subprocess.Popen(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "gray",
            "-s",
            "320x180",
            "-r",
            "50" if vfr else rate,
            "-i",
            "-",
            *(["-vf", r"setpts=2*N+mod(N\,2)", "-fps_mode", "vfr"] if vfr else []),
            "-c:v",
            "mpeg4",
            "-g",
            "100",
            video,
        ],
        stdin=subprocess.PIPE,
    ) as proc:
        pixels = np.zeros((180, 320), np.uint8)
        for i in range(total):
            for bit in range(16):
                pixels[:16, bit * 16 : (bit + 1) * 16] = (
                    255 if (i + 1) & (1 << bit) else 0
                )
            proc.stdin.write(pixels.tobytes())
        proc.stdin.close()
        assert proc.wait(timeout=20) == 0
    command(
        "mpv",
        "--no-config",
        "--really-quiet",
        "--untimed",
        "--no-audio",
        "--sub-auto=no",
        f"--sub-file={sub}",
        "--sid=1",
        "--vo=image",
        "--vo-image-format=png",
        f"--vo-image-outdir={root}",
        video,
    )
    measured = {}
    duplicates = 0
    for f in sorted(root.glob("*.png")):
        with Image.open(f) as img:
            frame = np.asarray(img.convert("RGB"))
        key = number(frame)
        value = mask(frame)
        if key in measured:
            assert measured[key] == value, ("inconsistent redraw", key)
            duplicates += 1
        measured[key] = value
    print("identical redraws", duplicates)
    assert set(measured) == set(range(total))
    ref = [measured[k] for k in range(total)]
    print("standalone", len(ref), sum(ref))
    assert len(ref) == total and len(edges(ref)[0]) == count
    p = Player(video, True)
    try:
        p.stream(320, 180)

        def wait(fn):
            end = time.monotonic() + 4
            while not fn():
                assert time.monotonic() < end, (
                    p.prop("time-pos"),
                    p.prop("pause"),
                    p.prop("seeking"),
                    p.render_error,
                )
                time.sleep(0.001)

        wait(
            lambda: (
                p.prop("duration") and p.prop("seeking") == "no" and p.prop("time-pos")
            )
        )
        p.cmd("sub-add", sub, "select")
        out = []
        lag = []
        for i in range(total):
            t = pts(i) / 1000
            # Already paused at zero. An asynchronous seek to the same PTS
            # can still be pending when the first frame-step is issued.
            if i:
                p.cmd("frame-step")
            wait(
                lambda: (
                    p.prop("seeking") == "no"
                    and p.prop("pause") == "yes"
                    and abs(float(p.prop("time-pos") or -1) - t) < 0.005
                )
            )
            if i % 120 == 0:
                print("frame", i, time.monotonic())
            begin = time.monotonic()
            while True:
                raw = p.stream(320, 180)
                if raw is None:
                    assert time.monotonic() - begin < 1, ("stream timeout", i)
                    time.sleep(0.001)
                    continue
                frame = np.frombuffer(raw, np.uint8).reshape(180, 320, 4)
                assert (frame[:, :, 3] == 255).all()
                if number(frame) == i:
                    break
                assert time.monotonic() - begin < 1, (number(frame), i)
                time.sleep(0.001)
            lag.append((time.monotonic() - begin) * 1000)
            out.append(mask(frame))
        print("stamp wait ms p95/max", np.percentile(lag, 95), max(lag))
        print("editor", len(out), sum(out))
        for kind, a, b in zip(("on", "off"), edges(ref), edges(out)):
            assert len(a) == len(b) == count, (len(a), len(b))
            delta = abs(a - b)
            print(
                json.dumps(
                    dict(
                        rate=rate,
                        edge=kind,
                        p95=float(np.percentile(delta, 95)),
                        maximum=int(max(delta)),
                        gt2=int((delta > 2).sum()),
                        pairs=len(a),
                    )
                )
            )
            assert max(delta) <= 2 and np.percentile(delta, 95) <= 1
    finally:
        p.close()

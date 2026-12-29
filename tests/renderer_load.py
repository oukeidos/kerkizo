"""Synthetic multi-speed, high resolution SW rendering and reload measurements."""

import gc
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from kerkizo.editor.player import Player, spectrum
from kerkizo.editor.session import Session


def rss():
    return (
        int(Path("/proc/self/statm").read_text().split()[1])
        * os.sysconf("SC_PAGE_SIZE")
        // 1024
    )


def until(fn):
    end = time.monotonic() + 6
    while not fn():
        time.sleep(0.003)
        assert time.monotonic() < end


codec = sys.argv[1] if len(sys.argv) > 1 else "mpeg4"
assert codec in {"mpeg4", "libx264", "libx265"}
opts = ["-q:v", "7"] if codec == "mpeg4" else ["-preset", "veryfast", "-crf", "22"]
if codec == "libx265":
    opts += ["-x265-params", "pools=2:frame-threads=2:log-level=error"]


def drops(p):
    return tuple(
        int(p.prop(k)) for k in ("frame-drop-count", "decoder-frame-drop-count")
    )


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    os.environ["XDG_CACHE_HOME"] = str(root / "cache")
    sub = root / "test.srt"
    sub.write_text("1\n00:00:00,500 --> 00:00:02,500\n자막\n")
    s = Session(
        SimpleNamespace(
            media=None, unit=None, lang="ko", audio=0, srt=["ko=" + str(sub)]
        )
    )
    k = s.state["tracks"][0]["cues"][0]["cue_id"]
    for w, h in [(1280, 720), (1920, 1080), (3840, 2160)]:
        path = root / f"{w}.mkv"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"testsrc2=size={w}x{h}:rate=25:duration=4",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=500:duration=4:sample_rate=24000",
                "-af",
                "volume=enable='between(t,0.5,2.5)':volume=0",
                "-threads",
                "3",
                "-c:v",
                codec,
                *opts,
                "-g",
                "50",
                "-c:a",
                "pcm_s16le",
                path,
            ],
            check=True,
        )
        p = Player(path, True)
        try:
            p.stream(w, h)
            until(lambda: p.prop("duration") and p.prop("time-pos"))
            p.cmd("sub-add", sub, "select")
            for speed in (0.5, 1, 1.5, 2):
                p.cmd("set", "pause", "yes")
                if speed != 0.5:
                    p.cmd("seek", 0, "absolute+exact")
                until(
                    lambda: (
                        p.prop("seeking") == "no"
                        and float(p.prop("time-pos") or 1) < 0.05
                    ),
                )
                p.cmd("set", "speed", speed)
                counters = drops(p)
                p.stream(w, h)
                c = time.process_time()
                start = time.monotonic()
                p.cmd("set", "pause", "no")
                frames = set()
                change = 0
                while time.monotonic() - start < 1.5:
                    if p.stream(w, h) is None:
                        time.sleep(0.002)
                        continue
                    t = float(p.prop("time-pos") or 0)
                    frames.add(round(25 * t))
                    if t >= (change + 1) * 0.45:
                        change += 1
                        s.edit(0, "edit", [k], f"자막 {w} {speed} {change}", 500, 2500)
                    time.sleep(0.002)
                dt = time.monotonic() - start
                assert change and len(frames) > 1, (
                    codec,
                    w,
                    speed,
                    change,
                    len(frames),
                )
                vo, decoder = [a - b for a, b in zip(drops(p), counters)]
                print(
                    json.dumps(
                        dict(
                            size=w,
                            codec=codec,
                            speed=speed,
                            cpu=round(100 * (time.process_time() - c) / dt, 1),
                            rss_kib=rss(),
                            seen=len(frames),
                            pts_gaps=max(frames) - min(frames) + 1 - len(frames),
                            vo_drops=vo,
                            decoder_drops=decoder,
                            edits=change,
                        )
                    )
                )
        finally:
            p.close()
    bins = spectrum(path, 0, 0, 4)
    silent = np.max(bins, axis=1) < 0.1
    points = np.flatnonzero(silent)
    print("silent spectrum bounds ms", int(points.min()) * 5, int(points.max()) * 5)
    assert abs(points.min() * 5 - 500) < 40 and abs(points.max() * 5 - 2500) < 40
    samples = []
    for i in range(16):
        p = Player(root / "1280.mkv", True)
        try:
            p.stream(1280, 720)
            until(lambda: p.prop("duration") and p.stream(1280, 720))
        finally:
            p.close()
        p = None
        gc.collect()
        samples.append((rss(), len(list(Path("/proc/self/fd").iterdir()))))
    print("reopen KiB,FD", samples)
    assert samples[-1][1] <= samples[0][1]

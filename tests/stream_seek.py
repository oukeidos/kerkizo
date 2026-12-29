"""Seek through the GUI renderer, checking actual frame numbers and final positions."""

import subprocess
import sys
import time

import numpy as np
from io_meter import emit, sandbox, stats

from kerkizo.editor.player import Player
from kerkizo.formats import digest


def numbered(n):
    frame = np.zeros((90, 160, 3), dtype=np.uint8)
    for i in range(10):
        if n & (1 << i):
            frame[:, i * 16 : i * 16 + 16, :] = 255
    return frame.tobytes()


def number(raw):
    a = np.frombuffer(raw, np.uint8).reshape(90, 160, 4)
    return sum(1 << i for i in range(10) if a[45, i * 16 + 8, 0] > 127)


def seek(p, index):
    start = time.monotonic()
    p.cmd("seek", index / 25, "absolute+exact")
    while time.monotonic() - start < 4:
        raw = p.stream(160, 90)
        if raw and number(raw) == index and p.prop("seeking") == "no":
            return (time.monotonic() - start) * 1000
        time.sleep(0.002)
    raise AssertionError((index, p.prop("time-pos")))


with sandbox() as root:
    path = root / "numbers.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-s",
            "160x90",
            "-pix_fmt",
            "rgb24",
            "-r",
            "25",
            "-i",
            "-",
            "-f",
            "lavfi",
            "-i",
            "sine=d=20",
            "-c:v",
            "libx264",
            "-g",
            "75",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "flac",
            path,
        ],
        input=b"".join(numbered(i) for i in range(500)),
        check=True,
    )
    emit(sha=digest(path))
    p = Player(path, True)
    try:
        start = time.monotonic()
        while (
            not p.stream(160, 90) or not p.prop("duration") or p.prop("seeking") != "no"
        ):
            assert time.monotonic() - start < 5
            time.sleep(0.005)
        samples = [seek(p, 1 + (i * 37) % 498) for i in range(int(sys.argv[1]))]
        emit(seeks=stats(samples))
    finally:
        p.close()

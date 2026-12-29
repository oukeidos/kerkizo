"""Compare forced polling with actual frame updates on a fixed 50 Hz schedule."""

import subprocess
import time

from io_media import wait
from io_meter import emit, sandbox

from kerkizo.editor.player import Player
from kerkizo.formats import digest


def trial(path, w, h, forced, paused):
    p = Player(path, True)
    try:
        wait(p, 0)
        if not paused:
            p.cmd("set", "pause", "no")
        frames = 0
        cpu = time.process_time()
        t = time.monotonic()
        for i in range(100):
            if forced or p.needs_frame(w, h):
                p.frame(w, h)
                frames += 1
            time.sleep(max(0, t + (i + 1) / 50 - time.monotonic()))
        elapsed = time.monotonic() - t
        emit(
            pixels=w,
            forced=forced,
            paused=paused,
            frames=frames,
            cpu=round((time.process_time() - cpu) * 100 / elapsed, 2),
            vo_drops=p.prop("frame-drop-count"),
            decoder_drops=p.prop("decoder-frame-drop-count"),
        )
        if not forced:
            assert frames < 10 if paused else frames > 20
    finally:
        p.close()


with sandbox() as root:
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
                f"testsrc2=size={w}x{h}:r=25:d=4",
                "-f",
                "lavfi",
                "-i",
                "sine=d=4",
                "-c:v",
                "mpeg4",
                "-threads",
                "4",
                path,
            ],
            check=True,
        )
        emit(sha=digest(path))
        for paused in (True, False):
            for forced in (True, False):
                trial(path, w, h, forced, paused)

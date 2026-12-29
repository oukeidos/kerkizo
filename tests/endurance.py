"""Continuous software playback and periodic edits, without real device output."""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from io_meter import emit, sandbox
from longform import inputs

from kerkizo.editor.player import Player
from kerkizo.editor.session import Session
from kerkizo.formats import digest


def sample():
    return dict(
        rss_kib=int(Path("/proc/self/statm").read_text().split()[1])
        * os.sysconf("SC_PAGE_SIZE")
        // 1024,
        fd=len(list(Path("/proc/self/fd").iterdir())),
        threads=threading.active_count(),
    )


with sandbox() as root:
    duration = int(sys.argv[1])
    media = root / "loop.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=320x180:r=25:d=61",
            "-f",
            "lavfi",
            "-i",
            "sine=d=61",
            "-c:v",
            "mpeg4",
            "-c:a",
            "flac",
            media,
        ],
        check=True,
    )
    files = inputs(root, 20)
    s = Session(
        SimpleNamespace(
            unit=None, media=media, audio=0, lang="ko", srt=["ko=" + str(files[1])]
        )
    )
    emit(seconds=duration, sha=digest(media), srt=digest(files[1]), **sample())
    p = Player(media, True)
    try:
        p.stream(320, 180)
        p.cmd("set", "loop-file", "inf")
        p.cmd("set", "pause", "no")
        start = last = time.monotonic()
        log = edit = frames = 0
        while time.monotonic() - start < duration:
            if p.stream(320, 180):
                last = time.monotonic()
                frames += 1
            assert time.monotonic() - last < 8
            elapsed = time.monotonic() - start
            if elapsed >= edit * 5:
                j = edit % 20
                cue = s.state["tracks"][0]["cues"][j]
                s.edit(0, "edit", [cue["cue_id"]], str(edit), 3000 * j, 3000 * j + 2000)
                edit += 1
            if elapsed >= log * 60:
                emit(elapsed=elapsed, frames=frames, edits=edit, **sample())
                log += 1
            time.sleep(0.015)
        assert frames > duration * 10
    finally:
        p.close()
    emit(final=time.monotonic() - start, frames=frames, edits=edit, **sample())

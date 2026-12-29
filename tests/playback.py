import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

from kerkizo.editor.player import Player

ass_mode = sys.argv[1:] == ["--ass"]
fixture = None
if len(sys.argv) > 1 and not ass_mode:
    root = Path(sys.argv[1])
else:
    fixture = tempfile.TemporaryDirectory()
    root = Path(fixture.name)
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:s=320x180:r=25:d=6",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=24000:d=6",
            "-c:v",
            "mpeg4",
            "-g",
            "100",
            "-c:a",
            "pcm_s16le",
            root / "test.mkv",
        ],
        check=True,
    )
    (root / "a.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\n한글 A\n")
sub = root / "a.srt"
expected = "한글 A"
if ass_mode:
    from kerkizo.formats import import_srt
    from kerkizo.presentation import new
    from kerkizo.projection import project

    tr = import_srt(sub.read_bytes(), "body", "ko", "other")
    sc = dict(
        import_srt(sub.read_bytes().replace(b"A", b"B"), "signs", "ko", "other"),
        content="signs",
    )
    sub = root / "both.ass"
    sub.write_bytes(
        project(
            dict(presentation=new("body", "signs"), tracks=[tr, sc], links=[]), "ass"
        )[0]
    )
    expected += "\n한글 B"
samples = 0
p = Player(root / "test.mkv", True)


def sample():
    global samples
    frame = np.frombuffer(p.frame(640, 360), np.uint8).reshape(360, 640, 4)
    samples += 1
    if ass_mode:
        upper = (frame[:140, :, :3].min(axis=-1) > 180).sum() > 10
        lower = (frame[220:, :, :3].min(axis=-1) > 180).sum() > 10
        assert upper == lower
        return bool(lower)
    return (frame[220:, :, :3].min(axis=-1) > 180).sum() > 10


def wait(fn, *, visible=False):
    end = time.monotonic() + 4
    while time.monotonic() < end:
        if visible and fixture:
            assert sample(), "subtitle disappeared during repeat"
        else:
            p.frame(160, 90)
        if fn():
            return
        time.sleep(0.004)
    raise TimeoutError((p.prop("time-pos"), p.prop("sub-text")))


wait(lambda: p.prop("duration"))
p.cmd("sub-add", sub, "select")
times = []
for i in range(100):
    t = ((i * 37) % 100) * 0.04 + 0.4
    start = time.monotonic()
    p.cmd("seek", t, "absolute+exact")
    wait(
        lambda: (
            abs(float(p.prop("time-pos") or -1) - t) < 0.025
            and p.prop("seeking") == "no"
            and p.prop("sub-text") == (expected if 1 <= t < 2 else "")
        )
    )
    if ass_mode:
        assert sample() == (1 <= t < 2), t
    times.append(time.monotonic() - start)
print("100 seeks max ms", round(max(times) * 1000))
p.cmd("seek", 1.2, "absolute+exact")
wait(lambda: p.prop("sub-text") == expected and p.prop("seeking") == "no")
if fixture:
    wait(sample)
for k, v in [
    ("ab-loop-a", "1.2"),
    ("ab-loop-b", "1.52"),
    ("speed", "1.5"),
    ("pause", "no"),
]:
    p.cmd("set", k, v)
transient = 0
for i in range(30):
    wait(lambda: float(p.prop("time-pos")) >= 1.4, visible=True)
    wait(lambda: float(p.prop("time-pos")) < 1.35, visible=True)
    if not p.prop("sub-text"):
        transient += 1
    wait(
        lambda: (
            p.prop("seeking") == "no"
            and p.prop("sub-text") == expected
            and float(p.prop("time-pos")) < 1.4
        ),
        visible=True,
    )
print("30 loops OK, transient empty sub-text reads", transient)
p.close()
if fixture:
    print("Rendered subtitle pixels present in repeat samples", samples)
    fixture.cleanup()

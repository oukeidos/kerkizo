import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
import pytest

from kerkizo.raw_media import extract, fingerprint


def test_channels(tmp_path):
    src = tmp_path / "media.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=160x90:r=25:d=2",
            "-f",
            "lavfi",
            "-i",
            "aevalsrc=sin(440*2*PI*t)|0:s=48000:d=2",
            "-c:a",
            "pcm_s16le",
            "-output_ts_offset",
            "3",
            src,
        ],
        check=True,
    )
    for i, (ch, speed, at) in enumerate(
        [("c0", 0.5, 0), ("c1", 1, 1000), ("mono", 2, 1000)]
    ):
        out = tmp_path / str(i)
        r = extract(
            src, out, at, at + 900, pad=250, speed=speed, channel=ch, frames=[at + 51]
        )
        assert r["origin_ms"] == 3000 and r["source_ms"] == (
            [0, 1150] if not i else [750, 2000]
        )
        assert r["frames"][0]["actual_ms"] == at + 80
        assert r["files"]["audio.wav"] == fingerprint(out / "audio.wav")
        assert abs(r["clip_ms"] - r["wav_ms"]) <= 82
        with wave.open(str(out / "audio.wav")) as f:
            peak = int(
                np.abs(
                    np.frombuffer(f.readframes(f.getnframes()), "<i2").astype(float)
                ).max()
            )
            assert peak < 3 if i == 1 else peak > 5000
    with pytest.raises(ValueError):
        extract(src, tmp_path / "bad", 0, 10, channel="c2")
    srt = tmp_path / "cue.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:00,300\nTest\n")
    notes = tmp_path / "notes.txt"
    notes.write_text("<test>")
    subprocess.run(
        [
            sys.executable,
            Path(__file__).parents[1] / "examples/share.py",
            out,
            srt,
            notes,
            tmp_path / "html",
        ],
        check=True,
    )
    assert "&lt;test&gt;" in (tmp_path / "html/index.html").read_text()

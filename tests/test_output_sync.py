import csv
import subprocess

import numpy as np
import pytest
from output_sync import FIELDS, compare, generate, read


def test_clock(tmp_path):
    root = tmp_path / "probe"
    generate(root, 1)
    assert "00:00:11,000" in (root / "clock.srt").read_text()

    def decode(*args):
        return subprocess.check_output(
            ["ffmpeg", "-v", "error", "-i", root / "clock.mkv", *args, "-"]
        )

    frames = decode(
        "-vf", "crop=16:16:32:32,scale=1:1", "-pix_fmt", "gray", "-f", "rawvideo"
    )
    assert [i for i, v in enumerate(frames) if v > 127] == [
        *range(25, 50),
        *range(275, 300),
    ]
    audio = np.frombuffer(decode("-f", "s16le"), dtype="<i2")
    peaks = np.flatnonzero(np.abs(audio) > 500)
    assert 48000 <= peaks[0] < 48010 and 528950 < peaks[-1] <= 528960
    with pytest.raises(FileExistsError):
        generate(root, 1)
    p = root / "observed.csv"
    with p.open("w", newline="") as stream:
        w = csv.writer(stream)
        w.writerow(FIELDS)
        for i in range(361):
            t = 1000 + 10000 * i
            w.writerow([i + 1, t, t + 1000, t + 10, t + 20, t + 1020])
    a = read(p)
    b = read(p)
    for v in b:
        v[3] += 40
    assert list(compare(a, b))[0]["within_limit"]
    b[-1][3] += 41
    b[-1][2] += 15
    on, off, sound = compare(a, b)
    assert not on["within_limit"] and on["gt2"] == 1 and off["within_limit"]
    assert sound["drift_ms"] == 15 and sound["within_limit"] is None
    for rows in (
        p.read_text().splitlines()[:-1],
        p.read_text().replace("1010,", "nan,", 1).splitlines(),
    ):
        p.write_text("\n".join(rows))
        with pytest.raises(ValueError):
            read(p)

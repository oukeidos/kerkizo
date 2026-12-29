"""Measure synthetic peaks after gaps, across tile boundaries and at the end of an hour."""

import hashlib
import subprocess
import tempfile
from pathlib import Path

from kerkizo.editor.player import overview

with tempfile.TemporaryDirectory() as tmp:
    media = Path(tmp) / "hour.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=64x64:r=1:d=3600",
            "-f",
            "lavfi",
            "-i",
            "aevalsrc='if(lt(mod(t,10),0.01),sin(6283*t),0)':s=24000:d=3600",
            "-af",
            "aselect='not(between(t,3,7))'",
            "-c:a",
            "flac",
            "-c:v",
            "libx264",
            "-g",
            "120",
            media,
        ],
        check=True,
    )
    with media.open("rb") as f:
        print(hashlib.file_digest(f, "sha256").hexdigest())
    for start, width in [
        (0, 62000),
        (9000, 3000),
        (59000, 3000),
        (129000, 3000),
        (3589000, 3000),
    ]:
        arr = overview(media, 0, start, width, "mono", 1, lambda: False)
        for peak in (10005, 60005, 130005, 3590005):
            if not start <= peak < start + width:
                continue
            i = (peak - start) // 5
            offset = (arr[i - 12 : i + 13].max(1).argmax() - 12) * 5
            print(peak, offset)
            assert abs(offset) <= 10 and arr[i].max() > 1
    print("hour endpoint and discontinuity OK")

"""Short synthetic stream/PTS checks. No physical clock or speaker measurement."""

import hashlib
import subprocess
import tempfile
from pathlib import Path

from kerkizo.editor.player import spectrum

with tempfile.TemporaryDirectory() as d:
    for rate in ["24000/1001", "25", "30", "vfr"]:
        path = Path(d) / "clip.mkv"
        src = "testsrc2=s=160x96:r=" + ("30" if rate == "vfr" else rate) + ":d=6"
        if rate == "vfr":
            src += ",select='if(lt(t,3),1,not(mod(n,2)))'"
        cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", src]
        for t in [2, 3]:
            cmd += [
                "-f",
                "lavfi",
                "-i",
                f"aevalsrc='if(between(t,{t},{t}.010),sin(6283*t),0)':s=24000:d=6",
            ]
        cmd += [
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-map",
            "2:a",
            "-fps_mode",
            "vfr",
            "-c:a",
            "pcm_s16le",
            "-output_ts_offset",
            "2",
            path,
        ]
        subprocess.run(cmd, check=True)
        print(rate, hashlib.sha256(path.read_bytes()).hexdigest())
        for idx in [0, 1]:
            for start in [0, 1.5]:
                a = spectrum(path, idx, start, 4)
                err = round(start * 1000 + a.max(1).argmax() * 5 - 2005 - idx * 1000)
                print(idx, start, err)
                assert abs(err) <= 10
        for speed in [0.5, 1, 1.5]:
            subprocess.run(
                [
                    "mpv",
                    "--no-config",
                    "--vo=null",
                    "--ao=null",
                    "--frames=12",
                    "--aid=2",
                    f"--speed={speed}",
                    "--really-quiet",
                    path,
                ],
                check=True,
            )
    from kerkizo.editor.player import overview

    precise = overview(path, 0, 0, 5500, "mono", 1, lambda: False)
    coarse = overview(path, 0, 0, 5500, "mono", 13, lambda: False)
    import numpy as np

    assert np.allclose(
        coarse, np.maximum.reduceat(precise, np.arange(0, len(precise), 13), axis=0)
    )
    print("overview peak pooling OK")

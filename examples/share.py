"""Optional offline viewing package from supplied timed captions and a raw clip."""

import argparse
import html
import shutil
import subprocess
from pathlib import Path


def export(folder, srt, notes, out):
    # Supply captions already timed against the extracted, speed-adjusted clip.
    out.mkdir(parents=True)
    shutil.copyfile(srt, out / "captions.srt")
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-n",
            "-i",
            (folder / "clip.mp4").resolve(),
            "-vf",
            "subtitles=captions.srt,scale='min(1280,iw)':-2",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            "mobile.mp4",
        ],
        cwd=out,
        check=True,
    )
    (out / "index.html").write_text(
        '<!doctype html><meta charset=utf-8><meta name="viewport" content="width=device-width"><video controls width="100%" src="mobile.mp4"></video><pre style="white-space:pre-wrap">'
        + html.escape(notes.read_text())
        + "</pre>"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ("folder", "srt", "notes", "out"):
        p.add_argument(name, type=Path)
    export(**vars(p.parse_args()))

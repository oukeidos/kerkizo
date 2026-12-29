"""Local read-only SRT regression, no content printed and no real finalization."""

import math
import os
import subprocess
import sys
from pathlib import Path

from io_meter import sandbox
from longform import measure
from recovery import make

from kerkizo.api import core
from kerkizo.formats import bounds, encode, render, sha
from kerkizo.quality import DEFAULT, warnings


def compare(files):
    sources = [Path(path).read_bytes() for path in files]
    ts = [
        core("import", sources[0], "ja", "ja", "transcript"),
        core("import", sources[1], "ko", "ko", "translation", "ja"),
    ]
    for t, raw in zip(ts, sources, strict=True):
        assert render(t) == raw
        duration = [bounds(c)[1] - bounds(c)[0] for c in t["cues"]]
        print(
            t["track_id"],
            sha(raw),
            len(duration),
            "below 300",
            sum(v < 300 for v in duration),
            "below 500",
            sum(v < 500 for v in duration),
        )
    with sandbox() as root:
        u = make(root, initialize=False)
        seconds = math.ceil(max(bounds(c)[1] for t in ts for c in t["cues"]) / 1000) + 1
        media = root / "synthetic.mkv"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=8000:cl=mono",
                "-t",
                str(seconds),
                "-c:a",
                "flac",
                "-fflags",
                "+bitexact",
                media,
            ],
            check=True,
        )
        digest = sha(media.read_bytes())
        (u / "inputs/manifest.md").write_text(digest)
        (u / "inputs/media.toml").write_text(
            f'edition_id="sample"\nmedia_sha256="{digest}"\naudio_index=0\nduration_ms={1000 * seconds}\npath="{media}"\n'
        )
        core("start", u, *ts)
        brief, ms = measure(core, "handoff", u, "--brief")
        context, full = measure(core, "handoff", u, "--context", "--human-changes")
        print(
            "unlinked pending",
            len(context["status"]["pending"]),
            "brief",
            len(encode(brief)),
            ms,
            "context",
            len(encode(context)),
            full,
        )
        assert len(context["status"]["pending"]) == sum(len(t["cues"]) for t in ts)
        assert brief["handoff"] == context["handoff"]
        assert context["status"]["warnings"] == list(
            warnings(dict(tracks=ts), DEFAULT, [])
        )
        assert all(w["warning"] != "overlap" for w in context["status"]["warnings"])
        os.environ["KERKIZO_FULL_VERIFY"] = "1"
        assert brief == core("handoff", u, "--brief")
        assert context == core("handoff", u, "--context", "--human-changes")
        assert not list((u / "final").glob("*.srt"))
        print("Verified fast/full parity, no final or manual decisions")
    assert sources == [Path(path).read_bytes() for path in files]


if __name__ == "__main__":
    assert len(sys.argv) == 3
    compare(sys.argv[1:])

"""Create a new synthetic two-track example, then run the README commands."""

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from kerkizo import ass, document, presentation, projection
from kerkizo.formats import displayed, import_srt, stamp
from kerkizo.i18n import tr


def run(folder):
    folder.mkdir()
    body = import_srt(
        "\n\n".join(
            f"{i + 1}\n{stamp(i * 2000)} --> {stamp(i * 2000 + 1600)}\nLine {i + 1}"
            for i in range(5)
        ).encode()
        + b"\n",
        "body",
        "en",
        "other",
    )
    sign = import_srt(
        "1\n00:00:00,000 --> 00:00:10,000\nNorth Station\nGuide\n".encode(),
        "signs",
        "en",
        "other",
    )
    sign["content"] = "signs"
    s = dict(
        tracks=[body, sign], links=[], presentation=presentation.new("body", "signs")
    )
    raw = projection.project(s, "ass")[0]
    original = b"\xef\xbb\xbf" + raw.replace(b"\n", b"\r\n")
    (folder / "input.ass").write_bytes(original)
    s = ass.read(original)
    k = s["tracks"][1]["cues"][0]["cue_id"]
    target = s["tracks"][0]["cues"][3]["cue_id"]
    s["presentation"]["rules"][k] = dict(
        mode="join",
        body_cue_id=target,
        short_text="Guide",
        reason="Show the job title once with the fourth line",
    )
    path = folder / "work.subwork"
    path.write_bytes(
        document.serialize(
            SimpleNamespace(state=s, notes=[], ui={}, media=None, missing=None), path
        )
    )

    def cli(*args):
        cmd = Path(__file__).resolve().parents[1] / "kerkizo"
        return json.loads(subprocess.check_output([cmd, *args], cwd=folder))

    assert cli("inspect-ass", "input.ass")["status"] == "editable"
    matches = cli("inspect-ass", "input.ass", "work.subwork", "body")
    assert max(len(r["candidates"]) for r in matches["comparison"]) == 5
    for fmt, name in [
        ("ass", "preview.ass"),
        ("srt", "preview.srt"),
        ("original", "source-copy.ass"),
    ]:
        cli("export-profile", "work.subwork", "main", fmt, name)
    assert (folder / "source-copy.ass").read_bytes() == original
    assert (folder / "preview.ass").read_bytes() == raw
    merged = import_srt((folder / "preview.srt").read_bytes(), "merged", "en", "other")
    assert len(merged["cues"]) == 5 and displayed(merged["cues"][3]) == "Guide\nLine 4"
    print(tr("ASS 5+1 · SRT 5 · 1 introduction · Original fingerprint matches"))


if __name__ == "__main__":
    run(Path(sys.argv[1]))

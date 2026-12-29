"""A single editable annotation, with no project, video or external converter."""

import sys
from pathlib import Path
from types import SimpleNamespace

from kerkizo import ass, document, presentation, profile_io, projection
from kerkizo.formats import import_srt
from kerkizo.i18n import tr


def run(folder):
    folder.mkdir()
    original = (
        "1\n00:00:00,000 --> 00:00:05,000\nEast Bay\nOne flash per 15 s\n"
    ).encode()
    track = import_srt(original, "en", "en", "other")
    key = track["cues"][0]["cue_id"]
    p = presentation.new("en")
    p["events"][key] = dict(an=8, pos=[960, 100], line_sizes=[48, 36])
    state = dict(tracks=[track], links=[], presentation=p)
    session = SimpleNamespace(
        state=state, notes=[], ui={"sub_mode": 3}, media=None, missing=None
    )
    path = folder / "note.subwork"
    document.replace_file(path, document.serialize(session, path))
    for fmt in ("ass", "srt"):
        profile_io.from_input(path, "main", fmt, folder / ("note." + fmt))
    raw = (folder / "note.ass").read_bytes()
    assert raw.count(b"Dialogue:") == 1
    assert projection.project(ass.read(raw), "ass")[0] == raw
    assert (
        projection.project(ass.read(raw), "srt")[0]
        == original
        == (folder / "note.srt").read_bytes()
    )
    print(path, tr("· 1 track, 1 cue, 2 lines · ASS 48/36 · SRT text matches"))


if __name__ == "__main__":
    run(Path(sys.argv[1]))

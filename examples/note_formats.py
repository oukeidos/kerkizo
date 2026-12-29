"""Two notes with one shared line style and one SRT insertion each."""

import sys
from pathlib import Path
from types import SimpleNamespace

from kerkizo import ass, document, inline, presentation, profile_io, projection
from kerkizo.formats import import_srt
from kerkizo.i18n import tr


def sample():
    body, notes = [
        import_srt(
            (
                f"1\n00:00:00,000 --> 00:00:03,000\n{first}\n\n"
                f"2\n00:00:03,500 --> 00:00:06,500\n{second}\n"
            ).encode(),
            key,
            "en",
            "other",
        )
        for key, first, second in [
            ("en", "F15 ahead.", "G02 astern."),
            ("notes", "F15(East light)\nbeacon", "G02(West mark)\nbuoy"),
        ]
    ]
    notes["content"] = "signs"
    p = presentation.new("en", "notes")
    names = {}
    for cue, note, word, gloss in zip(
        body["cues"],
        notes["cues"],
        ["F15", "G02"],
        ["(beacon)", "(buoy)"],
        strict=True,
    ):
        key = note["cue_id"]
        p["rules"][key] = inline.make_rule(
            cue, note, 0, 0, word, gloss, "Expand each code once"
        )
        p["evidence"][key] = "observed/synthetic"
        names[key] = "Station key"
    presentation.change_styles(
        p, line_styles={"Station key": [48, 36]}, line_links=names
    )
    return dict(tracks=[body, notes], links=[], presentation=p)


def run(folder):
    folder.mkdir()
    state = sample()
    path = folder / "notes.subwork"
    session = SimpleNamespace(
        state=state, notes=[], ui={"sub_mode": 3}, media=None, missing=None
    )
    document.replace_file(path, document.serialize(session, path))
    for fmt in ("ass", "srt"):
        profile_io.from_input(path, "main", fmt, folder / ("notes." + fmt))
    raw = (folder / "notes.ass").read_bytes()
    assert raw.count(b"Dialogue:") == 4
    assert raw.count(rb"{\fs48}") == raw.count(rb"{\fs36}") == 2
    assert projection.project(ass.read(raw), "ass")[0] == raw
    merged = (folder / "notes.srt").read_text()
    assert merged.count("F15(beacon) ahead.") == merged.count("G02(buoy) astern.") == 1
    assert "East light" not in merged and "\\fs" not in merged
    print(path, tr("· 2 linked notes · 4 ASS cues · 2 SRT dialogue cues"))


if __name__ == "__main__":
    run(Path(sys.argv[1]))

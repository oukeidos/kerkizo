"""Standalone subtitle edits must survive going back through the file reader."""

import json
from types import SimpleNamespace

import pytest

from kerkizo.editor.session import Session
from kerkizo.formats import import_srt, render, sha, stored_render, text


def source(tmp_path, monkeypatch, body, newline=b"\n", bom=False):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    path = tmp_path / "work.srt"
    raw = newline.join([b"1", b"00:00:00,100 --> 00:00:02,000", body, b"", b""])
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + raw)
    args = SimpleNamespace(
        unit=None, media=None, audio=0, srt=[f"en={path}"], lang="en"
    )
    return args, path


@pytest.mark.parametrize("full", ["", "1"])
@pytest.mark.parametrize("body", [b"\0Alice", b"Alice\0 and Bob", b"Alice\0"])
def test_nul_blocked_before_edit(tmp_path, monkeypatch, body, full):
    monkeypatch.setenv("KERKIZO_FULL_VERIFY", full)
    args, path = source(tmp_path, monkeypatch, b"First\r\n" + body, b"\r\n", True)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="NUL") as exc:
        Session(args)
    assert "4" in str(exc.value) and str(body.index(b"\0") + 1) in str(exc.value)
    assert path.read_bytes() == before


@pytest.mark.parametrize("field", ["cue", "pending"])
def test_existing_draft_with_nul_is_preserved(tmp_path, monkeypatch, field):
    args, path = source(tmp_path, monkeypatch, b"First")
    session = Session(args)
    session.save()
    draft = json.loads(session.file.read_bytes())
    bad = "Alice\0 and Bob"
    if field == "pending":
        draft["ui"]["pending"] = ["100", "2000", bad, False]
    else:
        track = draft["state"]["tracks"][0]
        track["cues"][0]["lines"][0]["text"] = bad
        # Historical bytes must remain verifiable even when editing is unsafe.
        track["srt_sha256"] = sha(render(track))
        assert bad.encode() in stored_render(track)
    session.file.write_text(json.dumps(draft))
    before = session.file.read_bytes()
    with pytest.raises(ValueError, match="NUL"):
        Session(args)
    assert session.file.read_bytes() == before and path.read_bytes().endswith(
        b"First\n\n"
    )


@pytest.mark.parametrize("newline,bom", [(b"\n", False), (b"\r\n", True)])
@pytest.mark.parametrize("sep", ["\r\n", "\r", "\n"])
def test_pasted_lines_follow_source(tmp_path, monkeypatch, newline, bom, sep):
    args, path = source(tmp_path, monkeypatch, b"First", newline, bom)
    session = Session(args)
    key = session.state["tracks"][0]["cues"][0]["cue_id"]
    form = ["100", "2000", "One" + sep + "Two\r\nThree", False]
    session.apply_edit(*session.prepare_form(0, [key], form))
    expected = path.read_bytes().replace(
        b"First", newline.join([b"One", b"Two", b"Three"])
    )
    session.write(path, session.expected)
    assert path.read_bytes() == expected
    reopened = Session(args)
    cue = reopened.state["tracks"][0]["cues"][0]
    assert text(cue) == "One\nTwo\nThree"
    reopened.edit(0, "edit", [cue["cue_id"]], text(cue), 100, 2100)
    reopened.write(path, reopened.expected)
    assert path.read_bytes() == expected.replace(b"02,000", b"02,100")


def test_invalid_output_never_replaces_original(tmp_path, monkeypatch):
    args, path = source(tmp_path, monkeypatch, b"First")
    session = Session(args)
    before = path.read_bytes()
    track = session.state["tracks"][0]
    cue = track["cues"][0]
    for faulty in ["prefix\0suffix", "One\r\nTwo", "One\r"]:
        cue["lines"][0]["text"] = faulty
        with pytest.raises(ValueError):
            session.write(path, session.expected)
        assert path.read_bytes() == before and session.expected == sha(before)
    cue["lines"][0]["text"] = "Second"
    session.write(path, session.expected)
    assert (
        text(import_srt(path.read_bytes(), "t0", "en", "other")["cues"][0]) == "Second"
    )


def test_dialogue_display_and_blank_lines(tmp_path, monkeypatch):
    args, path = source(tmp_path, monkeypatch, b"First")
    session = Session(args)
    key = session.state["tracks"][0]["cues"][0]["cue_id"]
    for bad in ["A\r\rB", "A\r\n\rB", "A\0B"]:
        with pytest.raises(ValueError):
            session.edit(0, "edit", [key], bad, 100, 2000)
    session.edit(0, "edit", [key], "A\r\n- B", 100, 2000, dialogue=True)
    session.write(path, session.expected)
    assert path.read_bytes().endswith(b"- A\n- B\n\n")

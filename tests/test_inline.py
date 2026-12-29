"""A gloss is a checked SRT projection, never an edit to either track."""

from copy import deepcopy

import pytest

from kerkizo import inline, output_review, presentation, projection
from kerkizo.formats import displayed, import_srt, window

BODY = "F15 ahead."
NOTE = "F15(East light)\nbeacon"
SHOWN = "F15(beacon) ahead."


def sample(text=BODY):
    body = import_srt(
        f"1\n00:00:00,250 --> 00:00:01,250\n{text}\n".replace("\n", "\r\n").encode(
            "utf-8-sig"
        ),
        "en",
        "en",
        "other",
    )
    signs = import_srt(
        f"1\n00:00:00,000 --> 00:00:02,000\n{NOTE}\n".encode(), "labels", "en", "other"
    )
    signs["content"] = "signs"
    b, c = body["cues"][0], signs["cues"][0]
    b["cue_id"], c["cue_id"] = "body", "note"
    p = presentation.new("en", "labels")
    p["events"]["note"] = dict(line_sizes=[48, 36])
    return dict(tracks=[body, signs], links=[], presentation=p), b, c


def rule(b, c, line=0, start=0, quote="F15", text="(beacon)"):
    return inline.make_rule(b, c, line, start, quote, text, "Station code")


def test_srt_only():
    s, b, c = sample()
    s["presentation"]["rules"]["note"] = dict(mode="omit", reason="Existing")
    s["presentation_approvals"] = output_review.dependencies(s)
    before = deepcopy(s)
    raw = projection.project(s, "ass")[0]
    assert raw.count(b"Dialogue:") == 2
    assert (
        BODY in raw.decode()
        and r"{\fs48}F15(East light)\N{\fs36}beacon" in raw.decode()
    )
    s["presentation"]["rules"]["note"] = rule(b, c)
    output_review.transition(before, s, {})
    assert list(output_review.pending(s)) == ["srt/note"]
    assert projection.project(s, "ass")[0] == raw
    result, report = projection.project(s, "srt", dict(max_line_chars=10, speed_cps=10))
    assert result == f"\ufeff1\r\n00:00:00,250 --> 00:00:01,250\r\n{SHOWN}\r\n".encode()
    ids = ["note", "body"]
    assert report["rows"] == [dict(ids=ids, window_ms=[250, 1250])]
    assert {w["rule"] for w in report["warnings"]} == {"max_line_chars", "speed_cps"}
    for warning in report["warnings"]:
        assert warning["ids"] == ids and warning["detail"] == len(SHOWN)
    assert report["metrics"][0]["lines"] == 1
    assert s["tracks"] == before["tracks"]


def test_only_the_selected_cue_even_after_a_move():
    s, b, c = sample()
    b["display"] = window(0, 900)
    second = dict(b, cue_id="second", display=window(900, 1750))
    s["tracks"][0]["cues"].append(second)
    p = s["presentation"]
    p["rules"]["note"] = rule(second, c)
    presentation.change_styles(
        p, line_styles={"Definition": [48, 36]}, line_links={"note": "Definition"}
    )
    second["display"] = window(920, 1800)
    raw, meta = projection.project(s, "srt")
    cues = import_srt(raw, "again", "en", "other")["cues"]
    assert [displayed(item) for item in cues] == [BODY, SHOWN]
    assert cues[1]["display"] == second["display"]
    assert "line_sizes" in meta["loss"][-1]["dropped"]


def test_two_speakers_and_explicit_repeated_quote():
    s, b, c = sample("Where?\n- F15, F15 ahead.")
    b["layout"] = "dialogue"
    for line, name in zip(b["lines"], ["A", "B"], strict=True):
        line["speaker_id"] = name
    assert projection.candidates(s, "note") == dict(
        solo=[[0, 250], [1250, 2000]], join=[], inline=["body"]
    )
    r = rule(b, c, 1, 7)
    s["presentation"]["rules"]["note"] = r
    edited = inline.insert(b, c, r)
    assert edited["lines"][1] == dict(text="- F15, " + SHOWN, speaker_id="B")
    raw, meta = projection.project(s, "srt", dict(max_lines=1))
    assert raw.decode().endswith("- Where?\r\n- F15, " + SHOWN + "\r\n")
    assert meta["warnings"][0]["detail"] == 2
    for at, quote in [(None, "F15"), (3, "F15"), (0, "- ")]:
        with pytest.raises(ValueError):
            rule(b, c, 1, at, quote)


def test_stale_never_searches_for_a_new_match():
    s, b, c = sample()
    r = rule(b, c)
    s["presentation"]["rules"]["note"] = r
    for edited in [
        dict(lines=[dict(text=BODY + " F15")]),
        dict(lines=[dict(text="F15"), dict(text=" ahead.")]),
        dict(lines=[dict(text=BODY, speaker_id="B")]),
        dict(display=window(250, 2001)),
    ]:
        state = deepcopy(s)
        state["tracks"][0]["cues"][0].update(edited)
        presentation.validate(state)
        projection.project(state, "ass")
        with pytest.raises(ValueError, match="Recheck|Ensure the entire cue"):
            projection.project(state, "srt")
    with pytest.raises(ValueError, match="Recheck|Ensure the entire cue"):
        inline.insert(dict(b, layout="dialogue"), c, r)
    c["lines"][1]["text"] = "Other definition"
    with pytest.raises(ValueError, match="Recheck|Ensure the entire cue"):
        projection.project(s, "srt")
    s["presentation"]["rules"]["note"] = rule(b, c, text="(New definition)")
    assert "(New definition)" in projection.project(s, "srt")[0].decode()


def test_identity_remap_and_deletion():
    s, b, c = sample()
    s["presentation"]["rules"]["note"] = rule(b, c)
    b["cue_id"] = "remapped"
    s["presentation"] = presentation.rename(s["presentation"], {"body": "remapped"})
    assert SHOWN in projection.project(s, "srt")[0].decode()
    after = deepcopy(s)
    after["tracks"][0]["cues"] = [dict(b, cue_id="sameContent")]
    output_review.adjust(s, after)
    assert after["presentation"]["rules"] == {}
    with pytest.raises(ValueError, match="missing SRT rule"):
        projection.project(after, "srt")
    assert BODY in projection.project(after, "ass")[0].decode()


def test_no_duplicate():
    s, b, c = sample()
    r = rule(b, c)
    for a, z in [("inline", "join"), ("join", "inline"), ("inline", "inline")]:
        choices = dict(
            inline=r,
            join=dict(
                mode="join",
                reason="Other meaning",
                body_cue_id="body",
                short_text="New",
            ),
        )
        s["tracks"][1]["cues"] = [c, dict(c, cue_id="another")]
        s["presentation"]["rules"] = dict(note=choices[a], another=choices[z])
        with pytest.raises(ValueError, match="[Dd]uplicate"):
            projection.project(s, "srt")
    b["lines"][0]["text"] = SHOWN
    with pytest.raises(ValueError, match="already"):
        rule(b, c)


def test_unsafe_or_malformed():
    _, b, c = sample()
    for text in [
        "",
        " ",
        "\n",
        "\x00",
        "Meaning\u2028Definition",
        r"\N",
        r"{\fs60}",
        "<i>Meaning</i>",
    ]:
        with pytest.raises(ValueError):
            rule(b, c, text=text)
    r = rule(b, c)
    for change in [
        dict(line=True),
        dict(start=-1),
        dict(start=1.0),
        dict(quote=""),
        dict(body_sha256="x"),
    ]:
        with pytest.raises(ValueError):
            inline.validate_rule(dict(r, anchor=dict(r["anchor"], **change)))
    with pytest.raises(ValueError):
        inline.validate_rule(dict(r, window_ms=[0, 1500]))


def test_body_guard_checks_final_projection(monkeypatch):
    s, b, c = sample()
    s["presentation"]["rules"]["note"] = rule(b, c)
    edited = inline.insert(b, c, rule(b, c))
    assert displayed(edited) == SHOWN
    monkeypatch.setattr(inline, "insert", lambda *_: edited)
    for text in [BODY, SHOWN + "!", "(beacon)" + BODY, SHOWN + "(beacon)"]:
        edited["lines"][0]["text"] = text
        with pytest.raises(ValueError, match="Annotation position|body text changed"):
            projection.project(s, "srt")

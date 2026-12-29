"""GUI/CLI shared state including restart after a partially published save."""

import os
import subprocess
import sys
from types import SimpleNamespace

import pytest
from recovery import make

from kerkizo.api import core
from kerkizo.editor.session import Session
from kerkizo.editor.targets import capture
from kerkizo.formats import text


@pytest.fixture
def unit(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return make(tmp_path)


def session(u):
    return Session(SimpleNamespace(unit=u, media=None, audio=0))


def note(s):
    t = s.state["tracks"][1]
    n = capture("cue", t, t["cues"][:1], 0, s.base["revision_id"], s.limit)
    s.notes.append(dict(n, memo="Check wording"))
    s.save()


def request(u):
    return core(
        "ask",
        u,
        [
            dict(
                item_id=k,
                kind="translation",
                prompt=k,
                cue_ids=[],
                window=dict(start_ms=0, end_ms=800),
            )
            for k in ("a", "b")
        ],
    )["request_id"]


def record(s, qid, key="a"):
    row = next(x for x in s.reviews if x["request"]["request_id"] == qid)
    head = row["head"]
    prev = head["response"]["answers"] if head else []
    group = {a["item_id"]: a for a in prev}
    group[key] = dict(answer_id="answer-" + key, item_id=key, outcome="hold")
    s.ui["answers"] = {qid: group}
    s.ui["answer_heads"] = {qid: head["response"]["response_id"] if head else None}
    s.save()


def edit(s):
    first = s.state["tracks"][1]["cues"][0]
    s.edit(1, "edit", [first["cue_id"]], "새 아침", 0, 890)


def test_only_comments(unit):
    s = session(unit)
    s.ui["note"] = "Before registration"
    note(s)
    assert s.dirty() and not core("comments", unit)
    assert s.commit()
    assert not s.commit() and not s.dirty()
    assert not core("history", unit) and len(core("comments", unit)) == 1
    assert session(unit).ui["note"] == "Before registration"


def test_stale_target_and_answer(unit):
    qid = request(unit)
    s = session(unit)
    note(s)
    edit(s)
    with pytest.raises(ValueError, match="Target changed"):
        s.commit()
    assert not core("history", unit)
    s.notes.clear()
    record(s, qid)
    s.ui["answer_heads"][qid] = "different"
    with pytest.raises(ValueError, match="Reply base changed"):
        s.commit()
    assert not core("history", unit)


@pytest.mark.parametrize("point", ["patch", "pointer", "editor-write"])
def test_resume_batch(unit, point):
    qid = request(unit)
    s = session(unit)
    edit(s)
    note(s)
    record(s, qid)
    code = "from kerkizo.editor.session import Session;from pathlib import Path;from types import SimpleNamespace;import sys;Session(SimpleNamespace(unit=Path(sys.argv[1]),media=None,audio=0)).commit()"
    assert (
        subprocess.run(
            [sys.executable, "-B", "-c", code, str(unit)],
            env=dict(os.environ, KERKIZO_FAIL=point),
        ).returncode
        == 91
    )
    s = session(unit)
    assert not s.dirty() and not s.commit()
    data = core("open", unit)
    assert len(data["comments"]) == 1 and len(core("history", unit)) == 1
    assert text(data["comments"][0]["quotes"][0]) == "새 아침"
    status = core("status", unit)
    assert any(t.get("unanswered_ids") == ["b"] for t in status["unprocessed"])
    assert any(t.get("entry", {}).get("item_id") == "a" for t in status["unprocessed"])
    record(s, qid, "b")
    s.commit()
    assert not any("unanswered_ids" in t for t in core("status", unit)["unprocessed"])
    assert len(core("history", unit)) == 1


def test_repeated_comments_and_gap(unit):
    """Keep every pointer, even for identical memos and overlapping targets."""
    s = session(unit)
    track = s.state["tracks"][1]
    revision = s.base["revision_id"]
    for i in range(153):
        cue = track["cues"][i % len(track["cues"])]
        entry = capture("cue", track, [cue], 0, revision, s.limit)
        s.notes.append(dict(entry, memo="Check again"))
    gap = capture("gap", track, [], 5200, revision, s.limit)
    s.notes.append(dict(gap, memo="Check again"))
    expected = {n["note_id"]: (n["cue_ids"], n["at_ms"]) for n in s.notes}
    assert len(expected) == 154
    s.save()
    assert session(unit).commit()
    assert not session(unit).commit()
    rows = core("comments", unit)
    assert len(rows) == len(expected)
    assert {n["note_id"]: (n["cue_ids"], n["at_ms"]) for n in rows} == expected
    assert sum(not n["quotes"] for n in rows) == 1
    refs = core("handoff", unit)["comments"]
    assert len(refs) == len(expected)
    assert {r["entry_id"] for r in refs} == expected.keys()


def test_time_only_note_refresh(unit):
    from kerkizo.editor.targets import changed_targets

    s = session(unit)
    note(s)
    t = s.state["tracks"]
    cue = t[1]["cues"][0]
    cue["display"]["start_ms"] = 70
    old, new = changed_targets(s.notes, t)[0]
    assert old["at_ms"] == 0 and new["at_ms"] == 70
    cue["lines"][0]["text"] = "다른 대사"
    assert changed_targets(s.notes, t) == [(old, None)]
    t[1]["cues"].pop(0)
    assert changed_targets(s.notes, t) == [(old, None)]


def test_followup_draft_survives_reopen(unit):
    s = session(unit)
    draft = dict(
        text="Replay source audio",
        target={"item_id": "a"},
        result={"reason": "Previous decision"},
    )
    s.ui["followup"] = draft
    s.save()
    restored = session(unit)
    assert restored.ui["followup"] == draft and restored.unfinished()
    restored.discard(explicit=True)
    assert not session(unit).unfinished()

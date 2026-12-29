"""The opt-in summary is derived from the same review and pending records."""

from copy import deepcopy

import pytest
from recovery import current, run
from test_finalization import register
from test_project_save import note, session
from test_registration import transcript
from test_rounds import ask, reply

from kerkizo.api import core
from kerkizo.formats import tracks


@pytest.fixture
def unit(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = transcript(tmp_path)
    register(u, "ko")
    return u


def mark(u):
    h = core("handoff", u)
    core(
        "acknowledge",
        u,
        "--through",
        h["base"]["revision_id"],
        "--token",
        h["checkpoint"]["token"],
    )


def test_opinions_and_cursor(unit):
    q = ask(unit)
    reply(unit, q, "r1", {"a": "Comment"})
    s = session(unit)
    note(s)
    key = s.state["tracks"][1]["cues"][0]["cue_id"]
    s.set_lock(key, "timing", True)
    s.commit()
    h = core("handoff", unit, "--brief")
    assert h["handoff"]["locks"] == {key: ["timing"]}
    assert h["manual"]["patches"][0]["protection"] == [
        dict(cue_id=key, fields=["timing"])
    ]
    assert {x["entry"]["memo"] for x in h["opinions"]} == {"Comment", "Check wording"}
    assert run("handoff", unit, "--brief") == h
    assert not (unit / "state/agent-checkpoint.json").exists()
    mark(unit)
    assert not core("handoff", unit, "--brief")["opinions"]
    reply(unit, q, "r2", {"a": "Comment", "b": "Add later"}, "r1")
    brief = core("handoff", unit, "--brief")
    (item,) = brief["opinions"]
    assert item["entry"]["memo"] == "Add later" and item["question"]["item_id"] == "b"
    assert not brief["manual"]["patches"]
    assert len(brief["handoff"]["answers"]) == 2
    mark(unit)
    reply(unit, q, "r3", {"a": "Correction", "b": "Add later"}, "r2")
    (item,) = core("handoff", unit, "--brief")["opinions"]
    assert item["entry"]["memo"] == "Correction"
    assert "pending" not in brief["manual"]


def test_ranges_and_evidence(unit):
    register(unit, "en")
    snap = core("open", unit)["snapshot"]
    t = tracks(snap)
    first = t["ko"]["cues"][0]
    old = core("handoff", unit, "--context", "--human-changes")
    assert old["changes"]["pending"] == old["status"]["pending"]
    brief = core("handoff", unit, "--brief")
    assert brief["handoff"] == old["handoff"]
    assert brief["pending_summary"]["ko"]["flags"]["review_required"] == 3
    ref = brief["handoff"]["base"]["revision_id"]
    page = core(
        "pending",
        unit,
        "--track",
        "ko",
        "--from-ms",
        "0",
        "--to-ms",
        "1000",
        "--flag",
        "review_required",
        "--evidence",
    )
    assert page["total"] == 1 and page["next_offset"] is None
    (ev,) = page["evidence"]
    assert (
        ev["cue"] == first
        and ev["related"] == [t["ja"]["cues"][0]]
        and ev["links"] == [snap["links"][0]]
    )
    assert page["items"] == run("pending", unit, "--cue", first["cue_id"])["items"]
    assert "evidence" not in core("pending", unit)
    got = []
    for n in [0, 2, 4]:
        part = core("pending", unit, "--limit", "2", "--offset", str(n), "--base", ref)
        got.extend(part["items"])
    assert got == old["status"]["pending"]
    for args in [
        ("--track", "fake"),
        ("--flag", "fake"),
        ("--from-ms", "9000"),
        ("--offset", "-1"),
        ("--limit", "501"),
        ("--cue",),
        ("--limit", "0"),
        ("--evidence", "--evidence"),
    ]:
        with pytest.raises(ValueError):
            core("pending", unit, *args)
    target = deepcopy(snap)
    target["tracks"][1]["cues"].pop(0)
    target["links"].pop(0)
    core("apply", unit, core("diff", current(unit), target))
    with pytest.raises(ValueError, match="stale"):
        core("pending", unit, "--base", ref)
    retired = core(
        "pending",
        unit,
        "--flag",
        "retired",
        "--cue",
        first["cue_id"],
        "--to-ms",
        "1000",
        "--evidence",
    )
    assert (
        retired["evidence"][0]["cue"] == first
        and retired["evidence"][0]["base"]["revision_id"] == ref
    )

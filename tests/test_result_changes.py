"""An individual verdict may share both its issue and its save with others."""

from copy import deepcopy

import pytest
from recovery import current, make
from test_project_save import note, session
from test_rounds import judge

from kerkizo.api import core
from kerkizo.editor.targets import capture
from kerkizo.formats import names
from kerkizo.store import project


def refs(u):
    return [
        dict(
            kind="review",
            response_id=e["response_id"],
            response_sha256=e["sha256"],
            entry_id=e["entry"].get("note_id") or e["entry"]["answer_id"],
        )
        for e in core("status", u)["unprocessed"]
        if "entry" in e
    ]


def batch(u):
    initial = core("open", u)["snapshot"]
    key = initial["tracks"][1]["cues"][1]["cue_id"]
    qid = core(
        "ask",
        u,
        [
            dict(
                item_id="second",
                kind="translation",
                prompt="Second phrase",
                cue_ids=[key],
                window={"start_ms": 1000, "end_ms": 2000},
            )
        ],
    )["request_id"]
    s = session(u)
    note(s)
    t = s.state["tracks"][1]
    third = capture("cue", t, t["cues"][2:], 2000, s.base["revision_id"], s.limit)
    s.notes.append(dict(third, memo="Keep it"))
    s.ui["answers"] = {
        qid: dict(second=dict(answer_id="b", item_id="second", outcome="confirm"))
    }
    s.ui["answer_heads"] = {qid: None}
    assert s.commit()
    target = core("open", u)["snapshot"]
    ja, ko = (t["cues"] for t in target["tracks"])
    ja[0]["lines"][0]["text"] = "朝だ"
    ko[0]["lines"][0]["text"] = "First change"
    ko[0]["display"].update(start_ms=50, end_ms=900)
    ko[1]["lines"][0]["text"] = "Second change"
    p = core("diff", current(u), target)
    ev = refs(u)
    keep = [e for e in ev if e["entry_id"] == third["note_id"]]
    p["issues"][0].update(
        reason="Adjust tone", evidence=[e for e in ev if e not in keep]
    )
    p["issues"].append(
        dict(
            issue_id="keep", decision="keep", reason="Retain the wording", evidence=keep
        )
    )
    core("apply", u, p)


@pytest.fixture
def unit(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return make(tmp_path)


def report(u, r, target=None):
    return project("result-changes", u, (r, target or r))


def test_shared_issue_and_separate_keep(unit):
    batch(unit)
    first, keep = sorted(core("comments", unit), key=lambda n: n["at_ms"])
    data = report(unit, first)
    assert data["ambiguous"] and len(data["events"]) == 3
    assert [(e["after"]["text"], e["linked"]) for e in data["related"]] == [
        ("First change", False),
        ("朝だ", True),
    ]
    assert not report(unit, keep)["related"]
    row = next(r for r in core("open", unit)["reviews"] if r["request"]["items"])
    b = report(unit, row["decisions"]["b"], row["request"]["items"][0])
    assert [e["after"]["text"] for e in b["related"]] == ["Second change"]
    assert b["related"][0]["after"]["number"] == 2
    assert len(core("history", unit)) == 1


@pytest.mark.parametrize(
    "scope,count", [("range", 1), ("gap", 1), ("track", 2), ("unit", 3)]
)
def test_scopes(unit, scope, count):
    batch(unit)
    r = next(n for n in core("comments", unit) if n["decision"] == "change")
    t = core("open", unit)["snapshot"]["tracks"][1]
    target = capture(scope, t, [], 1000, "r0", 6000, (1000, 2000))
    data = report(unit, r, target)
    assert len(data["related"]) == count
    if count == 1:
        assert data["related"][0]["after"]["text"] == "Second change"


@pytest.mark.parametrize("op", ["merge", "split", "delete"])
def test_family(unit, op):
    s = session(unit)
    note(s)
    s.commit()
    s = session(unit)
    keys = names(s.state["tracks"][1]["cues"])
    if op == "merge":
        s.edit(1, op, keys[:2], "아침과 낮")
    elif op == "split":
        s.edit(1, op, keys[:1], "아침", 500, cut=1)
    else:
        s.edit(1, op, keys[:1])
    s.edit(1, "edit", [keys[2]], "Other change", 2000, 3000)
    p = core("diff", current(unit), s.state)
    p["issues"][0].update(evidence=refs(unit))
    core("apply", unit, p)
    data = report(unit, core("comments", unit)[0])
    assert len(data["events"]) == len(data["related"]) + 1
    assert len(data["related"]) == (1 if op == "delete" else 3)
    assert data["related_links"] == data["links"]
    assert not any(
        e["after"] and e["after"]["text"] == "Other change" for e in data["related"]
    )


def test_unrelated_never_guessed(unit):
    s = session(unit)
    note(s)
    s.commit()
    snap = core("open", unit)["snapshot"]
    snap["tracks"][1]["cues"][2]["lines"][0]["text"] = "Other change"
    p = core("diff", current(unit), snap)
    p["issues"][0].update(evidence=refs(unit))
    core("apply", unit, p)
    data = report(unit, core("comments", unit)[0])
    assert not data["related"] and len(data["events"]) == 1


def test_closed_and_later_edit(unit):
    s = session(unit)
    note(s)
    s.commit()
    judge(unit, "defer")
    held = core("comments", unit)[0]
    assert not report(unit, held)["related"]
    snap = core("open", unit)
    issue = dict(
        issue_id="done",
        decision="keep",
        reason="Checked",
        certainty="confirmed",
        evidence=[dict(kind="agent", locator="synthetic/night")],
    )
    spec = dict(
        base=snap["base"],
        issues=[issue],
        close=[dict(origin=snap["snapshot"]["deferred"][0], issue_id="done")],
    )
    p = core("decide", current(unit), spec)
    core("apply", unit, p)
    resolved = core("comments", unit)[0]
    assert resolved["closed_by"] == p["patch_id"]
    later = core("open", unit)["snapshot"]
    later["tracks"][1]["cues"][0]["lines"][0]["text"] = "Current"
    core("apply", unit, core("diff", current(unit), later))
    r = core("comments", unit)[0]
    assert r["affected_by"]
    data = report(unit, r)
    assert data["decision"]["reason"] == "Checked"
    assert not data["events"]


def test_later_edit_keeps_historical_comparison(unit):
    batch(unit)
    later = core("open", unit)["snapshot"]
    later["tracks"][1]["cues"][0]["lines"][0]["text"] = "Current"
    core("apply", unit, core("diff", current(unit), later))
    r = next(n for n in core("comments", unit) if n.get("affected_by"))
    assert report(unit, r)["related"][0]["after"]["text"] == "First change"


def test_linked_changes_require_issue_and_explicit_relation(unit):
    batch(unit)
    before = core("open", unit)["snapshot"]
    r = next(n for n in core("comments", unit) if n["decision"] == "change")
    from kerkizo.result_changes import compare
    from kerkizo.store import load

    p = core("history", unit)[0]
    old = deepcopy(load(unit, p["base"]["revision_id"])[0])

    def related():
        return compare([p], lambda rid: old if rid == "r0" else before, r, r)["related"]

    old["links"] = before["links"] = []
    assert len(related()) == 1
    before["links"] = core("open", unit)["snapshot"]["links"]
    assert len(related()) == 2
    p["edits"][0]["issue_ids"] = ["separate"]
    assert len(related()) == 1


def test_comment_before_split_follows_children_at_decision(unit):
    s = session(unit)
    note(s)
    s.commit()
    s = session(unit)
    first = names(s.state["tracks"][1]["cues"])[0]
    s.edit(1, "split", [first], "아침", 500, cut=1)
    core("apply", unit, core("diff", current(unit), s.state))
    latest = core("open", unit)["snapshot"]
    ko = latest["tracks"][1]["cues"]
    ko[1]["lines"][0]["text"] = "Second part"
    ko[2]["lines"][0]["text"] = "Other cue"
    p = core("diff", current(unit), latest)
    (old,) = refs(unit)
    p["issues"][0].update(
        certainty="confirmed",
        evidence=[
            dict(
                kind="agent",
                locator=f"reassess/{old['response_id']}/{old['entry_id']}",
                sha256=old["response_sha256"],
            )
        ],
    )
    core("apply", unit, p)
    data = report(unit, core("comments", unit)[0])
    assert len(data["events"]) == 2
    assert [e["after"]["text"] for e in data["related"]] == ["Second part"]


def test_worklog_grouping_and_full_patch(unit):
    from test_rounds import human

    batch(unit)
    snap = core("open", unit)["snapshot"]
    snap["tracks"][1]["cues"][2]["lines"][0]["text"] = "Further edit"
    core("apply", unit, core("diff", current(unit), snap))
    report = project("review-log", unit)
    (group,) = report["groups"]
    assert len(group["saves"]) == 2
    save = group["saves"][0]
    details = project("result-changes", unit, (save, None))
    assert details["events"][0]["after"]["text"] == "Further edit"
    human(unit, "Another edit")
    snap = core("open", unit)["snapshot"]
    snap["tracks"][1]["cues"][2]["lines"][0]["text"] = "Follow-up task"
    core("apply", unit, core("diff", current(unit), snap))
    report = project("review-log", unit)
    assert len(report["groups"]) == 2 and report["groups"][0]["human_before"] == 1

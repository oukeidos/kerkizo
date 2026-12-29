import pytest
from recovery import current, edit, make
from test_production import finish, turn
from test_project_save import note, session
from test_result_changes import refs, report

from kerkizo.api import core
from kerkizo.effects import attach, resolve, select, signature


def mapped(u, mp, op="text"):
    s = session(u)
    note(s)
    s.commit()
    s = session(u)
    cues = s.state["tracks"][1]["cues"]
    keys = [c["cue_id"] for c in cues]
    if op == "text":
        for i in range(2):
            cues[i]["lines"][0]["text"] += "!"
    elif op == "split":
        s.edit(1, op, keys[:1], "아침", 500, cut=1)
    else:
        s.edit(1, op, keys[:2], "아침과 낮")
    p = core("diff", current(u), s.state)
    (ref,) = refs(u)
    issue = p["issues"][0]
    issue.update(evidence=[ref])
    changes = (
        [["ko", keys[1], keys[1]]]
        if op == "text"
        else [
            [
                "ko",
                k if k in keys else None,
                k if k in [c["cue_id"] for c in s.state["tracks"][1]["cues"]] else None,
            ]
            # Patch removals are UUID-sorted. Compare the screen in original timeline order.
            for k in [key for key in keys if key in p["edits"][0]["remove"]]
            + [c["cue_id"] for c in p["edits"][0]["put"]]
        ]
    )
    turn(u, mp)
    row = dict(
        issue=issue["issue_id"],
        entry=ref,
        changes=changes,
        reviewed="Surrounding lines",
        **{k: p["link_changes"][k] for k in ("add", "remove")},
    )
    p = attach(u, "mapping", p, [row])
    core("apply", u, p)
    finish(u, mp)
    return p, row


@pytest.mark.parametrize("op", ["text", "split", "merge"])
def test_effect(tmp_path, monkeypatch, op):
    u = make(tmp_path)
    p, row = mapped(u, monkeypatch, op)
    (n,) = core("comments", u)
    result = report(u, n)
    assert [signature(e) for e in result["confirmed"]] == row["changes"]
    assert result["confirmed_links"] == [len(row[k]) for k in ("add", "remove")]
    if op == "text":
        assert result["confirmed"] != result["related"]
        core("apply", u, edit(u, "Follow-up edit"))
        assert report(u, n)["review_signal"]
        assert core("comments", u)[0]["decision"] == "change"
    f = u / "runs/mapping/effects.json"
    for bad in ("runs/../effects.json", "/tmp/effects.json", "runs/mapping/other.json"):
        issue = p["issues"][0]
        issue["evidence"][-1]["locator"] = bad
        assert not resolve(u, p, issue, n, result["events"], [])
    f.write_text("{}")
    assert "confirmed" not in report(u, n)
    f.unlink()
    assert "confirmed" not in report(u, n)


def test_shared_targets():
    events = [
        dict(track_id="t", before=dict(cue_id=k), after=dict(cue_id=k))
        for k in "ABCDEF"
    ]
    entries = [
        dict(kind="review", entry_id=str(i), response_id="r", response_sha256="s")
        for i in range(7)
    ]
    p = dict(
        edits=[dict(track_id="t", issue_ids=["a"])],
        link_changes=dict(add=[], remove=[], issue_ids=[]),
    )
    issue = dict(issue_id="a", decision="change", evidence=entries)
    for ref, ids in zip(entries, ("A", "B", "E", "F", "AD", "C", "BD")):
        r = dict(issue="a", entry=ref, changes=[["t", k, k] for k in ids])
        assert (
            "".join(e["after"]["cue_id"] for e in select(p, issue, r, events)[0]) == ids
        )
        for change in (dict(issue="b"), dict(changes=[["t", "X", "X"]])):
            with pytest.raises(ValueError):
                select(p, issue, dict(r, **change), events)

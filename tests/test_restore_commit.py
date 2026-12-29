from copy import deepcopy

import pytest
from recovery import current, edit, make
from test_commits import commit
from test_rounds import ask, reply

from kerkizo import document
from kerkizo.api import core
from kerkizo.formats import encode, render, sha


@pytest.fixture
def unit(tmp_path):
    return make(tmp_path)


def plan(u, **kwargs):
    return core(
        "restore-plan",
        u,
        dict(token=core("log", u)["token"], title="Restore", **kwargs),
    )


def apply(u, p):
    return core("restore-apply", u, p["spec"], "--approve", p["approval"])


def test_selected(unit):
    u = unit
    origin = core("open", u)
    patch = edit(u, "First correction")
    cue = patch["edits"][0]["put"][0]
    cue["display"]["start_ms"] += 200
    core("apply", u, patch)
    commit(u)
    f = {cue["cue_id"]: ["text"]}
    p = plan(u, source="ROOT", fields=f)
    with pytest.raises(ValueError):
        apply(u, dict(p, approval="stale"))
    assert len(core("history", u)) == 1
    rec = apply(u, p)
    assert rec["commit"]["end"] == core("log", u)["head"]
    result = core("open", u)
    assert result["snapshot"]["tracks"][1]["cues"][1]["display"] == cue["display"]
    assert (
        result["snapshot"]["tracks"][1]["cues"][1]["lines"]
        == origin["snapshot"]["tracks"][1]["cues"][1]["lines"]
    )
    with pytest.raises(ValueError):
        apply(u, p)


def test_revert(unit):
    u = unit
    orig = core("open", u)["snapshot"]
    for v in ["first", "second"]:
        core("apply", u, edit(u, v))
    c = commit(u)
    changed = deepcopy(core("open", u)["snapshot"])
    changed["tracks"][0]["cues"][1]["display"]["start_ms"] += 50
    core("apply", u, core("diff", current(u), changed))
    apply(u, plan(u, revert=c["id"]))
    after = core("open", u)["snapshot"]["tracks"]
    assert (
        after[1] == orig["tracks"][1]
        and after[0]["cues"] == changed["tracks"][0]["cues"]
    )
    core("apply", u, edit(u, "third"))
    with pytest.raises(ValueError, match="[Cc]onflict"):
        plan(u, revert=c["id"])


def change(path, word):
    d, h = document.read(path)
    t = d["tracks"][1]
    t["cues"][1]["lines"][0]["text"] = word
    t["srt_sha256"] = sha(render(t))
    d["content_sha256"] = document.content_hash(d)
    document.replace_file(path, encode(d), h)


def test_branch(unit, tmp_path):
    u = unit
    f = tmp_path / "review.subwork"
    core("branch", u, "HEAD", f)
    with pytest.raises(ValueError):
        core("branch", u, "HEAD", f)
    change(f, "수정")
    p = plan(u, branch=str(f))
    change(f, "Correction")
    with pytest.raises(ValueError):
        apply(u, p)
    assert not core("history", u)
    apply(u, plan(u, branch=str(f)))
    assert core("open", u)["snapshot"]["tracks"] == document.read(f)[0]["tracks"]
    with pytest.raises(ValueError):
        plan(u, branch=str(f))


def test_review_change(unit, tmp_path):
    f = tmp_path / "test.subwork"
    core("branch", unit, "HEAD", f)
    change(f, "new")
    reply(unit, ask(unit), "r1", dict(a="Comment"))
    with pytest.raises(ValueError):
        plan(unit, branch=str(f))


def test_revert_track(unit):
    core("add-track", unit, "--id", "new", "--role", "other", "--language", "ko")
    c = commit(unit)
    apply(unit, plan(unit, revert=c["id"]))
    assert len(core("open", unit)["snapshot"]["tracks"]) == 2


def test_split_lineage_and_lock(unit):
    from test_project_save import session

    u = unit
    s = session(u)
    tid = s.state["tracks"][1]
    k = tid["cues"][0]["cue_id"]
    keys = s.edit(1, "split", [k], "아침", 500, cut=1)
    assert s.commit()
    c = commit(u)
    assert (
        len(core("compare-commits", u, "PARENT", c["id"], dict(kind="split"))["events"])
        == 1
    )
    p = plan(
        u, revert=c["id"], reason="Verified restoration", evidence="reviewed-split"
    )
    assert {e["parent_id"] for e in p["patch"]["edits"][0]["lineage"]} == set(keys)
    apply(u, p)
    result = core("open", u)["snapshot"]
    assert len(result["links"]) == 3
    assert result["tracks"][1]["cues"][0]["cue_id"] != k
    s = session(u)
    current_id = s.state["tracks"][1]["cues"][0]["cue_id"]
    s.edit(1, "edit", [current_id], "다름", 0, 900)
    s.set_lock(current_id, "text", True)
    s.commit()
    with pytest.raises(ValueError):
        plan(u, source=c["id"], reason="Review", evidence="reviewed-split")


def test_change_after_plan(unit):
    u = unit
    core("apply", u, edit(u, "one"))
    c = commit(u)
    p = plan(u, revert=c["id"])
    core("apply", u, edit(u, "two"))
    with pytest.raises(ValueError):
        apply(u, p)
    with pytest.raises(ValueError):
        plan(u, revert=c["id"])
    assert len(core("history", u)) == 2

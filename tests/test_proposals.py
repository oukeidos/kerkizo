"""Proposal exchange on immutable synthetic bases."""

import pytest
from recovery import current, run
from test_registration import transcript

from kerkizo.api import core


@pytest.fixture
def u(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return transcript(tmp_path)


def propose(u, value="早朝", i=0, author="校正", when=None):
    snapshot = current(u)
    x = core("open", u)["snapshot"]
    row = x["tracks"][0]["cues"][i]
    if value:
        row["lines"] = [dict(text=value)]
    if when:
        row["display"]["end_ms"] = when
    patch = core("diff", snapshot, x)
    return core("propose", snapshot, patch, author)


def test_envelope(u):
    obj = propose(u)
    p = obj["patch"]
    assert obj == run("propose", current(u), p, "校正")
    assert obj["base"] == p["base"] and obj["scope"] == ["ja"]
    assert obj["identity"] == p["identity"] and obj["offer_id"] == p["patch_id"]
    for bad in [
        dict(p, actor={"type": "human", "source": "editor"}),
        dict(p, base=dict(p["base"], snapshot_sha256="0" * 64)),
    ]:
        with pytest.raises(ValueError):
            core("propose", current(u), bad, "校正")
    assert not core("history", u)


def plan(u, obj, action="accept", **kw):
    key = obj["offer_id"]
    token = core("proposals", u, key)["token"]
    return core(
        "proposal-plan",
        u,
        dict(offer_id=key, token=token, action=action, reason="Checked", **kw),
    )


def test_receive(u, tmp_path):
    obj = propose(u)
    before = core("handoff", u)
    assert core("offer", u, obj) == run("offer", u, obj)
    assert before == core("handoff", u)
    assert core("proposals", u)[0]["state"] == "new"
    changed = core("propose", current(u), obj["patch"], "Other author")
    with pytest.raises(ValueError):
        core("offer", u, changed)
    with pytest.raises(ValueError):
        core("proposals", u, "../other")
    from recovery import make

    other = make(tmp_path, "different")
    with pytest.raises(ValueError):
        core("offer", other, obj)
    for action in ["hold", "reject"]:
        patch = plan(u, obj, action)
        assert not patch["edits"]
        assert core("preview", u, patch)["snapshot"]["pending"] == []
        core("apply", u, patch)
        assert core("proposals", u)[0]["state"] == action
    with pytest.raises(ValueError):
        plan(u, obj, "hold")
    assert len(core("history", u)) == 2


def inspect_offer(u, obj):
    core("offer", u, obj)
    return core("proposals", u, obj["offer_id"])["events"]


def test_three_way(u):
    from test_project_save import session

    first = propose(u)
    second = propose(u, "遠い", 1)
    timing = propose(u, None, when=940)
    same = propose(u, "今朝")
    assert inspect_offer(u, first)[0]["status"] == "clean"
    s = session(u)
    a, b, _ = s.state["tracks"][0]["cues"]
    s.edit(0, "edit", [a["cue_id"]], "今朝", 0, 1000)
    s.edit(0, "delete", [b["cue_id"]])
    s.commit()
    assert inspect_offer(u, second)[0]["status"] == "missing"
    assert inspect_offer(u, same)[0]["status"] == "same"
    assert inspect_offer(u, timing)[0]["status"] == "clean"
    event = inspect_offer(u, first)[0]
    assert event["status"] == "human" and event["diverged"]
    assert [event[k]["lines"][0]["text"] for k in ("before", "current", "after")] == [
        "朝",
        "今朝",
        "早朝",
    ]
    assert inspect_offer(u, propose(u))[0]["status"] == "human"


@pytest.mark.parametrize("reverse", [False, True])
def test_disjoint(u, reverse):
    items = [propose(u), propose(u, None, when=960)]
    duplicate = propose(u)
    if reverse:
        items.reverse()
    for obj in items + [duplicate]:
        core("offer", u, obj)
    stale = plan(u, items[1])
    for i, obj in enumerate(items + [duplicate]):
        if i == 1:
            with pytest.raises(ValueError):
                core("apply", u, stale)
        patch = plan(u, obj)
        assert bool(patch["edits"]) == (i != 2)
        assert core("apply", u, patch) == core("apply", u, patch)
    s = core("open", u)["snapshot"]
    row = s["tracks"][0]["cues"][0]
    assert row["lines"] == [dict(text="早朝")] and row["display"]["end_ms"] == 960
    assert len(core("history", u)) == 3 and not s["pending"]


def test_partial(u):
    obj = propose(u, when=950)
    events = inspect_offer(u, obj)
    patch = plan(u, obj, "partial", keys=[events[0]["key"]])
    core("apply", u, patch)
    assert core("proposals", u)[0]["state"] == "partial"
    with pytest.raises(ValueError):
        plan(u, obj, "partial", keys=[events[0]["key"]])
    assert [x["status"] for x in inspect_offer(u, obj)] == ["same", "clean"]
    core("apply", u, plan(u, obj))
    assert core("proposals", u)[0]["state"] == "accept"


def test_new_overlap(u):
    obj = propose(u, None, when=1150)
    core("offer", u, obj)
    with pytest.raises(ValueError, match="overlap"):
        plan(u, obj)


def split_proposal(u):
    from kerkizo.formats import window

    x = core("open", u)["snapshot"]
    rows = x["tracks"][0]["cues"]
    old = rows.pop(0)
    a, b = [
        dict(old, cue_id=k, display=window(l, r), lines=[dict(text=k)])
        for k, l, r in [("a", 0, 500), ("b", 500, 1000)]
    ]
    rows[:0] = [a, b]
    x["lineage"] = {
        "ja": [dict(parent_id=old["cue_id"], child_id=k) for k in ("a", "b")]
    }
    return core("propose", current(u), core("diff", current(u), x), "Structure")


def test_structure_conflict(u):
    obj = split_proposal(u)
    assert inspect_offer(u, obj)[0]["status"] == "structure"
    with pytest.raises(ValueError):
        plan(u, obj)
    p = plan(u, obj, "structure")
    assert len(core("preview", u, p)["snapshot"]["tracks"][0]["cues"]) == 4
    other = propose(u)
    core("offer", u, other)
    core("apply", u, plan(u, other))
    assert inspect_offer(u, obj)[0]["status"] == "lineage_conflict"
    with pytest.raises(ValueError):
        plan(u, obj, "structure")
    with pytest.raises(ValueError):
        core("apply", u, p)


def test_correct(u):
    a, b = propose(u), propose(u, "夕方")
    inspect_offer(u, a)
    core("apply", u, plan(u, a))
    event = inspect_offer(u, b)[0]
    assert event["status"] == "conflict"
    with pytest.raises(ValueError):
        plan(u, b)
    patch = plan(u, b, "correct", keys=[event["key"]], text="明け方")
    core("apply", u, patch)
    assert (
        core("open", u)["snapshot"]["tracks"][0]["cues"][0]["lines"][0]["text"]
        == "明け方"
    )


def test_protected(u):
    from test_project_save import session

    from kerkizo.store import project

    obj = propose(u)
    s = session(u)
    key = s.state["tracks"][0]["cues"][0]["cue_id"]
    s.edit(0, "edit", [key], "明日", 0, 1000)
    s.set_lock(key, "text", True)
    s.commit()
    event = inspect_offer(u, obj)[0]
    assert event["status"] == "locked"

    def spec():
        return dict(
            offer_id=obj["offer_id"],
            token=core("proposals", u, obj["offer_id"])["token"],
            action="correct",
            keys=[event["key"]],
            text="明け方",
            reason="Listen again",
        )

    with pytest.raises(ValueError):
        project("editor-plan", u, spec())
    s = session(u)
    s.set_lock(key, "text", False)
    s.commit()
    with pytest.raises(ValueError):
        core("proposal-plan", u, spec())
    assert project("editor-plan", u, spec())["actor"]["type"] == "human"


def test_links(tmp_path):
    from recovery import make

    u = make(tmp_path)
    x = core("open", u)["snapshot"]
    offers = []
    for i in range(2):
        removed = x["links"].pop(i)
        obj = core("propose", current(u), core("diff", current(u), x), "Link")
        x["links"].insert(i, removed)
        inspect_offer(u, obj)
        offers.append(obj)
    core("apply", u, plan(u, offers[0], "structure"))
    assert inspect_offer(u, offers[1])[0]["status"] == "link_conflict"
    with pytest.raises(ValueError):
        plan(u, offers[1], "structure")


def test_brief_and_stale_token(u):
    from test_project_save import request

    old = core("handoff", u, "--brief")
    obj = propose(u)
    core("offer", u, obj)
    before = core("handoff", u, "--brief")
    assert before.pop("proposals")[0]["state"] == "new"
    assert before == old
    patch = plan(u, obj)
    core("preview", u, patch)
    request(u)
    with pytest.raises(ValueError, match="stale proposal"):
        core("apply", u, patch)
    patch = plan(u, obj)
    from copy import deepcopy

    bad = deepcopy(patch)
    bad["edits"][0]["put"][0]["lines"][0]["text"] = "Substitute"
    with pytest.raises(ValueError, match="plan changed"):
        core("apply", u, bad)
    core("apply", u, patch)
    item = core("handoff", u, "--brief")["proposals"][0]
    assert item["state"] == "accept" and item["latest"]["patch_id"] == patch["patch_id"]
    assert core("proposals", u, item["offer_id"])["history"][0]["reason"] == "Checked"
    assert not core("pending", u)["items"]
    original = u / "state/proposals" / (obj["offer_id"] + ".json")
    original.write_bytes(
        original.read_bytes().replace("早朝".encode(), "夕方".encode())
    )
    with pytest.raises(ValueError, match="proposal hash"):
        core("open", u)


@pytest.mark.parametrize(
    "phase", ["patch", "snapshot", "tracks", "qa", "receipt", "pointer"]
)
def test_interruption(u, phase, monkeypatch):
    obj = propose(u)
    core("offer", u, obj)
    patch = plan(u, obj)
    run("apply", u, patch, stop=phase, fail=91)
    assert len(core("history", u)) == int(phase == "pointer")
    receipt = run("apply", u, patch)
    monkeypatch.setenv("KERKIZO_FULL_VERIFY", "1")
    # Project retries require the original bytes. Reformatting is a collision.
    with pytest.raises(ValueError, match="patch collision"):
        core("apply", u, patch)
    assert run("apply", u, patch) == receipt
    assert len(core("history", u)) == 1
    assert len(core("proposals", u, obj["offer_id"])["history"]) == 1


def test_two_processes(u, tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from test_project_save import session

    def isolate(n):
        snap = tmp_path / str(n)
        snap.write_bytes(current(u).read_bytes())
        target = run("open", u)["snapshot"]
        row = target["tracks"][0]["cues"][0]
        if n:
            row["display"]["end_ms"] = 920
        else:
            row["lines"][0]["text"] = "朝だ"
        return run("propose", snap, run("diff", snap, target), str(n))

    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(isolate, [0, 1])
        assert a["base"] == b["base"]

        def receive(obj):
            try:
                return run("offer", u, obj)
            except AssertionError as err:
                assert "Another operation is running" in str(err)
                return None

        inputs = [a, b, a, b]
        attempted = list(pool.map(receive, inputs))
        results = [r or run("offer", u, obj) for r, obj in zip(attempted, inputs)]
        assert len(results) == 4 and len(core("proposals", u)) == 2
    stale = plan(u, a)
    s = session(u)
    key = s.state["tracks"][0]["cues"][0]["cue_id"]
    s.edit(0, "edit", [key], "まだ朝", 0, 1000)
    s.set_lock(key, "text", True)
    s.commit()
    with pytest.raises(ValueError):
        core("apply", u, stale)
    with pytest.raises(ValueError):
        plan(u, a)
    core("apply", u, plan(u, a, "hold"))
    core("apply", u, plan(u, b))
    s = session(u)
    cue = s.state["tracks"][0]["cues"][0]
    assert cue["lines"][0]["text"] == "まだ朝" and cue["display"]["end_ms"] == 920
    assert s.active_locks()[key] == ["text"]
    assert {x["state"] for x in core("proposals", u)} == {"hold", "accept"}


def test_closed_keys_and_legacy_locators(u):
    o = propose(u, when=930)
    a, b = inspect_offer(u, o)
    core("apply", u, plan(u, o, "partial", keys=[a["key"]]))
    core("apply", u, plan(u, o, "accept"))
    assert [e["done"] for e in inspect_offer(u, o)] == [True, True]
    # Existing arbitrary evidence locators are not extension documents.
    for label in ("proposal/v1/audio", "adopt/v1/transcript"):
        target = core("open", u)["snapshot"]
        target["tracks"][0]["cues"][0]["lines"][0]["text"] = label
        p = core("diff", current(u), target)
        p["issues"][0]["evidence"] = [dict(kind="agent", locator=label)]
        core("apply", u, p)
        assert core("open", u)["base"]["revision_id"] == p["next_revision_id"]


def test_review_head_during_preview(u):
    from test_project_save import record, request, session

    q = request(u)
    o = propose(u)
    core("offer", u, o)
    stale = plan(u, o)
    core("preview", u, stale)
    s = session(u)
    record(s, q)
    s.commit()
    assert core("open", u)["base"] == stale["base"]
    with pytest.raises(ValueError, match="stale proposal"):
        core("apply", u, stale)
    assert core("proposals", u)[0]["state"] == "new"
    assert core("handoff", u, "--brief")["opinions"]


def test_evidence_kind(u):
    # Structured provenance still binds when the evidence tag alone is modified.
    obj = propose(u)
    core("offer", u, obj)
    patch = plan(u, obj)
    patch["issues"][0]["evidence"][0]["kind"] = "source"
    with pytest.raises(ValueError, match="plan changed"):
        core("preview", u, patch)
    assert not core("history", u)

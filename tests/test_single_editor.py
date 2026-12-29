"""Lock and span cases that do not require a second writer."""

import pytest
from test_finalization import approve
from test_project_save import session
from test_registration import transcript
from turn_fixtures import change, keys, pair

from kerkizo.api import core
from kerkizo.formats import bounds, index, text


@pytest.fixture
def u(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return transcript(tmp_path)


def external(u, k):
    change(u, lambda x: index(x)[k]["lines"][0].update(text="外部"))


@pytest.mark.parametrize("field", ["text", "timing"])
@pytest.mark.parametrize("initial_lock", [False, True])
def test_human_can_edit_and_protect_in_one_save(u, field, initial_lock):
    s = session(u)
    a, b, c = keys(s)
    if initial_lock:
        s.set_lock(a, field, True)
        assert s.commit()
        s = session(u)
        s.set_lock(a, field, False)
    value, stop = ("春", 1000) if field == "text" else ("朝", 900)
    s.edit(0, "edit", [a], value, 0, stop)
    s.set_lock(a, field, True)
    s.edit(0, "edit", [c], "星", 2000, 3000)
    assert s.commit()
    fresh = session(u)
    assert fresh.locks[a] == [field]
    assert (
        text(index(fresh.base)[a]) == value and bounds(index(fresh.base)[a])[1] == stop
    )
    assert text(index(fresh.base)[c]) == "星"
    with pytest.raises(ValueError, match="[Ll]ocked"):
        if field == "text":
            external(u, a)
        else:
            change(u, lambda x: index(x)[a]["display"].update(end_ms=910))
    assert len(core("history", u)) == (2 if initial_lock else 1)


@pytest.mark.parametrize("value,valid", [("朝日", True), ("今朝", False), ("朝", True)])
def test_quote_final_offsets(u, value, valid, monkeypatch):
    pair(u)
    s = session(u)
    a = keys(s)[0]
    span = dict(cue_id=a, start=0, end=1, quote="朝")

    def link(x):
        return next(row for row in x["links"] if a in row["source_ids"])

    change(u, lambda x: link(x).update(spans=[span]))
    approve(u, "ko")
    s = session(u)
    s.edit(0, "edit", [a], "今", 0, 1000)
    assert "spans" not in link(s.state)
    s = session(u)
    predicted, ids = s.prepare_form(0, [a], ["0", "1000", value, False])
    assert link(predicted).get("spans", []) == ([span] if valid else [])
    s.apply_edit(predicted, ids)
    s.commit()
    monkeypatch.setenv("KERKIZO_FULL_VERIFY", "1")
    assert link(session(u).base) == link(predicted)
    pending = core("status", u, "--track", "ko")["pending"]
    flags = {r["cue_id"]: set(r["flags"]) for r in pending}
    target = link(predicted)["target_ids"][0]
    expected = {} if value == "朝" else {target: {"source_changed"}}
    if not valid:
        expected[a] = {"coverage_changed"}
        expected[target].add("mapping_changed")
    assert flags == expected


def test_unlock_is_field_specific(u):
    s = session(u)
    a = keys(s)[0]
    for field in ("text", "timing"):
        s.set_lock(a, field, True)
    assert s.commit()
    s.set_lock(a, "text", False)
    s.edit(0, "edit", [a], "春", 0, 1000)
    s.set_lock(a, "text", True)
    with pytest.raises(ValueError, match="[Ll]ocked"):
        s.edit(0, "edit", [a], "春", 0, 900)
    s = session(u)
    assert s.commit()
    assert set(core("open", u)["locks"][a]) == {"text", "timing"}


def test_agent_cannot_claim_human_relock(u):
    from recovery import current

    s = session(u)
    a = keys(s)[0]
    s.set_lock(a, "text", True)
    s.commit()
    snap = core("open", u)["snapshot"]
    index(snap)[a]["lines"][0]["text"] = "春"
    patch = core("diff", current(u), snap)
    patch["issues"][0]["evidence"].append(
        dict(kind="user", locator=f"editor/relock/text/{a}")
    )
    for op in ("preview", "apply"):
        with pytest.raises(ValueError, match="[Ll]ocked"):
            core(op, u, patch)
    patch.update(
        actor=dict(type="human", source="editor"),
        protection=[dict(cue_id=a, fields=["text"])],
    )
    with pytest.raises(ValueError, match="use editor"):
        core("apply", u, patch)
    assert text(index(core("open", u)["snapshot"])[a]) == "朝"

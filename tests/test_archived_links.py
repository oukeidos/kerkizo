import pytest
from recovery import current, make
from test_finalization import approve, register
from test_project_save import session

from kerkizo.api import core
from kerkizo.formats import names, render, tracks


@pytest.fixture
def unit(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    approve(u, "ko")
    register(u, "en")
    approve(u, "en")
    core("track-state", u, "ko", "archive")
    return u


@pytest.mark.parametrize("kind", ["delete", "split", "merge"])
def test_source(unit, kind):
    s = session(unit)
    archived = tracks(s.base)["ko"]
    original = render(archived)
    prev = current(unit)
    raw = prev.read_bytes()
    keys = names(tracks(s.base)["ja"]["cues"])
    if kind == "merge":
        s.edit(0, kind, keys[:2], "朝と昼")
    if kind == "delete":
        s.edit(0, kind, keys[:1])
    if kind == "split":
        s.edit(0, kind, keys[:1], "朝だ", 500, cut=1)
    assert s.commit()
    assert tracks(s.base)["ko"] == archived and prev.read_bytes() == raw
    if kind == "split":
        ids = names(tracks(s.base)["ja"]["cues"])[:2]
        assert any(link["source_ids"] == ids for link in s.base["links"])
        s.edit(0, "merge", ids, "朝だ")
        assert s.commit()
    core("track-state", unit, "ko", "restore")
    assert render(tracks(core("open", unit)["snapshot"])["ko"]) == original
    for tid in ("ko", "en"):
        rows = core("status", unit, "--track", tid)["pending"]
        ids = names(tracks(s.base)[tid]["cues"])
        assert {row["cue_id"] for row in rows} & set(ids) == set(
            ids[: 2 if kind == "merge" else 1]
        )


def test_arbitrary_removal(unit):
    target = core("open", unit)["snapshot"]
    target["links"].pop(0)
    with pytest.raises(ValueError, match="archived link"):
        core("apply", unit, core("diff", current(unit), target))


@pytest.mark.parametrize("kind", ["delete", "merge", "split"])
def test_verified_inverse(unit, kind, monkeypatch):
    from copy import deepcopy

    from kerkizo.formats import index, text

    s = session(unit)
    before = s.base
    keys = names(tracks(before)["ja"]["cues"])
    if kind == "delete":
        s.edit(0, kind, keys[:1])
    elif kind == "merge":
        s.edit(0, kind, keys[:2], "朝昼")
    else:
        s.edit(0, kind, keys[:1], "朝だ", 500, cut=1)
    assert s.commit()
    inv = core("reverse", unit)
    if kind != "delete":
        with pytest.raises(ValueError, match="manual edit"):
            core("preview", unit, inv)
    inv["issues"][0].update(
        certainty="confirmed",
        reason="Synthetic regression",
        evidence=[dict(kind="agent", locator="synthetic/inverse")],
    )
    for what in ("links", "content", "revert"):
        bad = deepcopy(inv)
        if what == "links":
            bad["link_changes"]["add"].pop()
        elif what == "content":
            bad["edits"][0]["put"][0]["lines"][0]["text"] = "Do not edit"
        else:
            bad["reverts_patch_id"] = core("history", unit)[1]["patch_id"]
        with pytest.raises(ValueError):
            core("preview", unit, bad)
    result = core("preview", unit, inv)["snapshot"]
    core("apply", unit, inv)
    assert session(unit).base == result
    monkeypatch.setenv("KERKIZO_FULL_VERIFY", "1")
    assert core("open", unit)["snapshot"] == result
    assert tracks(result)["ko"] == tracks(before)["ko"]
    assert render(tracks(result)["ja"]) == render(tracks(before)["ja"])
    assert not set(keys[: 2 if kind == "merge" else 1]).intersection(index(result))

    def pairs(s):
        cues = index(s)
        return sorted(
            tuple(
                tuple(text(cues[k]) for k in r[side])
                for side in ("source_ids", "target_ids")
            )
            for r in s["links"]
        )

    assert pairs(result) == pairs(before)


def test_reverse_still_checks_lock(unit):
    s = session(unit)
    ids = names(tracks(s.base)["ja"]["cues"])
    s.edit(0, "merge", ids[:2], "朝昼")
    merged = tracks(s.state)["ja"]["cues"][0]["cue_id"]
    s.set_lock(merged, "text", True)
    assert s.commit()
    inv = core("reverse", unit)
    inv["issues"][0].update(
        certainty="confirmed",
        reason="Synthetic regression",
        evidence=[dict(kind="agent", locator="synthetic/inverse")],
    )
    with pytest.raises(ValueError, match="Locked cue"):
        core("apply", unit, inv)
    assert core("open", unit)["locks"][merged] == ["text"]

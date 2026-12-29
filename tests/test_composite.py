"""Replay bounded, seeded scenarios against the project store and local drafts."""

from random import Random

import pytest
from test_project_save import session
from test_registration import transcript
from test_turn import window
from turn_fixtures import change, pair

from kerkizo.api import core
from kerkizo.formats import bounds, display_count, index, names, render, text, tracks
from kerkizo.offers import overlaps

OPS = ("add", "split", "delete", "merge", "down", "slot", "move", "edit")


def operate(s, pos, kind, keys, rng):
    where = rng.randrange(2)
    cursor = keys[where : where + 1]
    print("edit", pos, kind, where, flush=True)
    if kind == "add":
        s.edit(pos, kind, [], "新", 3200, 4000)
    elif kind == "split":
        s.edit(pos, kind, cursor, "分割", where * 1000 + rng.randrange(300, 701), cut=1)
    elif kind == "merge":
        s.edit(pos, kind, keys[:2], "朝昼")
    elif kind == "slot":
        s.edit(pos, kind, cursor, l=1 - where)
    elif kind == "move":
        s.edit(pos, kind, keys[2:], l=rng.randrange(1, 180))
    elif kind == "edit":
        s.edit(
            pos,
            kind,
            cursor,
            "いいよ\nいいえ",
            where * 1000,
            where * 1000 + 500,
            dialogue=True,
        )
    else:
        s.edit(pos, kind, cursor)


@pytest.mark.parametrize("seed", range(3010, 3026))
def test_turn_sequence(tmp_path, monkeypatch, seed):
    rng = Random(seed)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "local"))
    u = transcript(tmp_path)
    pair(u)
    chosen = (seed - 3010) // len(OPS)
    other = 1 - chosen
    kind = OPS[(seed - 3010) % len(OPS)]
    skipped = rng.choice(("add", "delete", "split", "merge", "down", "slot"))
    print("seed", seed, "accepted", chosen, kind, "skipped", other, skipped)
    old = core("open", u)["snapshot"]
    keys = [names(t["cues"]) for t in old["tracks"]]
    at = rng.randrange(3)
    quote_id = keys[chosen][at]

    def annotate(s):
        s["links"][at]["spans"] = [
            dict(cue_id=quote_id, start=0, end=1, quote=text(index(s)[quote_id])[0])
        ]

    change(u, annotate)
    s = window(u)
    operate(s, chosen, kind, keys[chosen], rng)
    before = s.state
    operate(s, other, skipped, keys[other], rng)
    s.restore(False)
    assert s.state == before
    survivor = keys[other][0]
    if survivor:
        s.edit(
            other,
            "edit",
            [survivor],
            "Local document",
            *bounds(index(s.state)[survivor]),
        )
    s.save()
    remote = keys[other][-1]
    with pytest.raises(ValueError, match="lock"):
        change(u, lambda x: index(x)[remote]["lines"][0].update(text="External update"))
    assert s.commit()
    s.release()
    peer = window(u)
    peer.edit(other, "edit", [remote], "External update", 2000, 3000)
    peer.set_lock(remote, "timing", True)
    assert peer.commit()
    peer.release()
    saved = core("open", u)
    snap = saved["snapshot"]
    rows = index(snap)
    assert (
        saved["locks"][remote] == ["timing"] and text(rows[remote]) == "External update"
    )
    assert names(snap["tracks"][other]["cues"]) == keys[other]
    assert snap["tracks"][chosen]["cues"] == s.state["tracks"][chosen]["cues"]
    if survivor:
        assert text(rows[survivor]) == "Local document"
    assert not overlaps(snap)
    # Independent oracle for the one-to-one fixture. The split uses
    # replacement text, so an old quote cannot transfer to either half.
    new_ids = [
        k for k in names(snap["tracks"][chosen]["cues"]) if k not in keys[chosen]
    ]
    expected = set()
    for a, b in zip(keys[chosen], keys[other]):
        replacements = [a] if a in rows else ([] if kind == "delete" else new_ids)
        expected.update((b, k) if chosen else (k, b) for k in replacements)
    assert {
        (a, b)
        for row in snap["links"]
        for a in row["source_ids"]
        for b in row["target_ids"]
    } == expected
    spans = [v for row in snap["links"] for v in row.get("spans", [])]
    quote = text(index(old)[quote_id])[0]
    if quote_id in rows and text(rows[quote_id])[0] == quote:
        assert spans == [dict(cue_id=quote_id, start=0, end=1, quote=quote)]
    elif kind == "merge" and chosen == 0 and at < 2:
        assert spans == [dict(cue_id=new_ids[0], start=at, end=at + 1, quote=quote)]
    else:
        assert spans == []
    for edit in core("history", u)[1]["edits"]:
        tid = edit["track_id"]
        if tid == old["tracks"][other]["track_id"]:
            assert not edit["lineage"] and not edit["remove"] and "order" not in edit
        else:
            assert edit["lineage"] == before["lineage"].get(tid, [])
    if kind == "edit":
        cue = next(
            c for c in snap["tracks"][chosen]["cues"] if c["layout"] == "dialogue"
        )
        assert display_count(cue) == 10
        assert not any(
            w["cue_id"] == cue["cue_id"] for w in core("status", u)["warnings"]
        )


@pytest.mark.parametrize("seed", range(3100, 3106))
def test_archive_sequence(tmp_path, monkeypatch, seed):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    rng = Random(seed)
    u = transcript(tmp_path)
    pair(u)
    core("track-state", u, "ko", "archive")
    s = session(u)
    before = s.base
    kind = ("merge", "split", "delete")[seed % 3]
    print("seed", seed, "archive ko", kind, "verify inverse, restore ko")
    ids = names(tracks(before)["ja"]["cues"])
    operate(s, 0, kind, ids, rng)
    assert s.commit()
    p = core("reverse", u)
    p["issues"][0].update(
        certainty="confirmed",
        reason="Verify sample reverse patch",
        evidence=[dict(kind="agent", locator="fixture/" + str(seed))],
    )
    predicted = core("preview", u, p)["snapshot"]
    core("apply", u, p)
    assert core("open", u)["snapshot"] == predicted
    assert tracks(predicted)["ko"] == tracks(before)["ko"]
    core("track-state", u, "ko", "restore")
    reopened = core("open", u)["snapshot"]
    for tid in ("ja", "ko"):
        assert render(tracks(reopened)[tid]) == render(tracks(before)[tid])
    assert len(reopened["links"]) == 3
    monkeypatch.setenv("KERKIZO_FULL_VERIFY", "1")
    assert core("open", u)["snapshot"] == reopened

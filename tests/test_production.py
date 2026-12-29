import pytest
from recovery import edit, make
from test_project_save import note, session

from kerkizo.agent import compare
from kerkizo.api import core
from kerkizo.formats import import_srt, render
from kerkizo.production import (
    context,
    intake,
    pending_details,
    prepare,
    publish,
    reason,
)


def turn(u, mp):
    mp.setenv("KERKIZO_TURN", core("begin", u)["token"])


def finish(u, mp):
    core("finish", u)
    mp.delenv("KERKIZO_TURN")


def test_approval(tmp_path, monkeypatch):
    u = make(tmp_path)
    s = session(u)
    note(s)
    s.commit()
    turn(u, monkeypatch)
    b = intake(u)
    assert len(b["brief"]["opinions"]) == 1
    base = b["brief"]["handoff"]["base"]
    p = edit(u, "둘")
    path = "inputs/ko.srt"
    h = prepare(u, "first", p, [path])
    finish(u, monkeypatch)
    turn(u, monkeypatch)
    with pytest.raises(ValueError):
        publish(u, "first", approved_sha256="bad")
    target = u / path
    orig = target.read_bytes()
    target.write_bytes(b"changed")
    with pytest.raises(ValueError):
        publish(u, "first", approved_sha256=h)
    target.write_bytes(orig)
    for _ in range(2):
        publish(u, "first", approved_sha256=h)
    assert len(core("history", u)) == 1
    cur = core("open", u)
    for t in cur["snapshot"]["tracks"]:
        for c in t["cues"]:
            r = context(u, base, dict(cue_ids=[c["cue_id"]]))
            assert ("targets" in r["changed"]) == (c["lines"][0]["text"] == "둘")
    for t in ("ja", "ko"):
        r = context(
            u, base, dict(window=dict(start_ms=500, end_ms=1000), check_tracks=[t])
        )
        assert bool(r["changed"]) == (t == "ko")
        assert r["linked_changed"] == (t == "ja")
    page = pending_details(u, cur["base"])
    for item in page["evidence"]:
        assert "ms" in reason(item, "Check")
    finish(u, monkeypatch)


def test_reject_after_new_opinion(tmp_path, monkeypatch):
    u = make(tmp_path)
    turn(u, monkeypatch)
    h = prepare(u, "first", edit(u, "둘"))
    finish(u, monkeypatch)
    s = session(u)
    note(s)
    s.commit()
    turn(u, monkeypatch)
    with pytest.raises(ValueError, match="stale"):
        publish(u, "first", approved_sha256=h)
    assert not core("history", u)
    finish(u, monkeypatch)


def test_srt():
    raw = "1\n00:00:00,100 --> 00:00:00,800\n네\n\n2\n00:00:01,000 --> 00:00:01,800\n네\n\n3\n00:00:03,000 --> 00:00:04,000\n- 왜?\n- 글쎄\n".encode()
    t = import_srt(raw, "ko", "ko", "other")
    c = t["cues"][-1]
    c["layout"] = "dialogue"
    for line in c["lines"]:
        line["text"] = line["text"][2:]
    assert render(t) == raw

    def check(data):
        return compare(dict(duration_ms=5000, tracks=[t]), "ko", data)

    assert check(raw)["unresolved"] == []
    change = check(raw.replace("네".encode(), "예".encode(), 1))
    assert len(change["unresolved"]) == len(change["format_only"]) == 1
    for a, b, n in [
        (b"01,000", b"00,500", 2),
        (b"01,000", b"01,050", 1),
        (b"01,000", b"00,100", 2),
    ]:
        assert len(check(raw.replace(a, b))["unresolved"]) == n


def test_same_scope_later_revision(tmp_path):
    from longform import inputs, setup

    u = setup(tmp_path, 16, inputs(tmp_path, 16))
    initial = core("open", u)
    s = initial["snapshot"]
    s["tracks"][1]["cues"][-1]["lines"][0]["text"] = "Independent edit"
    from recovery import current

    core("apply", u, core("diff", current(u), s))
    items = [dict(cue_ids=[c["cue_id"]]) for c in s["tracks"][1]["cues"][:12]]
    items.extend(dict(window=dict(start_ms=i, end_ms=i + 500)) for i in [1000, 7200])
    for target in items:
        assert not context(u, initial["base"], target)["changed"]


def test_long_external_split_merge(tmp_path):
    from copy import deepcopy

    from longform import inputs

    t = import_srt(inputs(tmp_path, 1703)[1].read_bytes(), "ko", "ko", "other")
    for c in t["cues"][-22:]:
        c.update(layout="dialogue", lines=[dict(text="응"), dict(text="왜")])

    def check(external):
        return compare(
            dict(duration_ms=1703 * 3000, tracks=[t]), "ko", render(external)
        )

    assert check(t)["identical_bytes"] and not check(t)["unresolved"]
    copy = deepcopy(t)
    copy["cues"][0]["lines"][0]["text"] = "다른 문장"
    r = check(copy)
    assert (
        len(r["unresolved"]) == 1
        and len(r["format_only"]) == 22
        and r["unchanged"] == 1702
    )
    copy = deepcopy(t)
    copy["cues"][0]["display"]["end_ms"] = 5000
    del copy["cues"][1]
    r = check(copy)
    assert len(r["unresolved"]) == 1 and len(r["inspect_old"]) == 2
    copy = deepcopy(t)
    first = copy["cues"][0]
    first["display"]["end_ms"] = 1000
    copy["cues"].insert(1, dict(first, display=dict(start_ms=1000, end_ms=2000)))
    r = check(copy)
    assert len(r["unresolved"]) == 2 and len(r["inspect_old"]) == 1

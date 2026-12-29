"""Repeat the old edge and structural counterexamples with sequential ownership."""

import os
from hashlib import sha256
from itertools import product
from unittest.mock import patch

from io_meter import sandbox
from recovery import current, run
from test_registration import transcript
from test_turn import window
from turn_fixtures import change, keys, pair

from kerkizo.api import core
from kerkizo.formats import bounds, index, text, tracks


def fingerprint(unit):
    return {
        p.relative_to(unit): sha256(p.read_bytes()).digest()
        for p in unit.rglob("*")
        if p.is_file()
    }


def exchange(s, cue):
    u = s.unit

    def proposal():
        target = core("open", u)["snapshot"]
        index(target)[cue]["lines"][0]["text"] = "Next correction"
        return core("diff", current(u), target)

    stale = proposal()
    before = fingerprint(u)
    run("apply", u, stale, fail=2)
    assert before == fingerprint(u)
    if form := s.ui.get("pending"):
        s.apply_edit(
            *s.prepare_form(
                0, s.ui["selection"], form, shared=s.ui.get("shared", False)
            )
        )
        s.ui.pop("pending")
    assert s.commit()
    run("begin", u, fail=2)
    s.release()
    with patch.dict(os.environ, KERKIZO_TURN=run("begin", u)["token"]):
        assert run("handoff", u, "--brief")
        run("apply", u, stale, fail=2)
        run("apply", u, proposal())
        run("finish", u)
    t = window(u)
    assert text(index(t.base)[cue]) == "Next correction"
    t.release()
    return t


for left, entry, locked in product(
    (True, False), ("applied", "pending", "body"), (False, True)
):
    with sandbox() as root:
        u = transcript(root)
        change(u, lambda x: tracks(x)["ja"]["cues"][0]["display"].update(end_ms=800))
        s = window(u)
        a, b, c = keys(s)
        protected = b if left else a
        if locked:
            s.set_lock(protected, "timing", True)
            assert s.commit()
        if left:
            s.edit(0, "edit", [a], "朝", 0, 1000)
            target = 800
        else:
            s.edit(0, "edit", [b], "昼", 800, 2000)
            target = 1000
        if locked:
            s.set_lock(protected, "timing", False)
        value = "春" if entry == "body" else "朝"
        form = ["0", str(target), value, False]
        if entry == "applied":
            s.apply_edit(*s.prepare_form(0, [a], form, shared=True))
        else:
            s.ui.update(selection=[a], pending=form, shared=True)
            s.save()
        t = exchange(s, c)
        live = index(t.base)
        assert text(live[a]) == value and not t.locks
        assert bounds(live[a])[1] == bounds(live[b])[0] == target
        assert core("final", u, "ja")
        print("boundary", target, entry, "unlock", locked, "OK")

for mode in ("preexisting", "typed", "applied", "clean"):
    with sandbox() as root:
        u = transcript(root)
        pair(u)
        if mode == "preexisting":
            change(
                u, lambda x: tracks(x)["ja"]["cues"][1]["display"].update(start_ms=950)
            )
        s = window(u)
        a, b, c = keys(s)
        ko = tracks(s.base)["ko"]["cues"]
        s.edit(0, "split", [a], "朝日", 500, cut=1)
        s.edit(1, "edit", [ko[0]["cue_id"]], "아침이야", 0, 1000)
        if mode == "typed":
            s.ui.update(selection=[c], pending=["1900", "3000", "星", False])
            s.save()
        else:
            s.edit(0, "edit", [c], "星", 1900 if mode == "applied" else 2000, 3000)
        t = exchange(s, ko[2]["cue_id"])
        assert len(tracks(t.base)["ja"]["cues"]) == 4
        assert [text(row) for row in tracks(t.base)["ko"]["cues"]] == [
            "아침이야",
            "낮",
            "Next correction",
        ]
        if mode != "clean":
            run("final", u, "ja", fail=2)
        print("split", mode, "OK")

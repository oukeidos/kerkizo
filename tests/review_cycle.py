"""A synthetic long episode with multiple batches, no inbound messages and two handoffs."""

import os
from unittest.mock import patch

from io_gtk import pump
from io_meter import sandbox
from longform import inputs, setup
from recovery import current, run
from test_result_changes import refs

from kerkizo.api import core
from kerkizo.editor.app import Gtk, options, put
from kerkizo.editor.desktop import Desktop
from kerkizo.editor.player import Player
from kerkizo.editor.targets import capture


def children(w):
    yield w
    c = w.get_first_child()
    while c:
        yield from children(c)
        c = c.get_next_sibling()


def click(box, name):
    (b,) = (
        w for w in children(box) if isinstance(w, Gtk.Button) and w.get_label() == name
    )
    assert b.get_sensitive()
    b.emit("clicked")


def launch():
    with patch("kerkizo.editor.app.Player", lambda path, silent: Player(path, True)):
        ed = app.launch(options(["--unit", str(u)]))
    pump(lambda: ed.ready, 45)
    print("Ready with null output")
    return ed


def save():
    e.win.lookup_action("save").activate(None)
    pump(lambda: not e.committing, 45)
    assert not e.s.dirty(), e.status.get_text()


def close():
    e.win.lookup_action("close").activate(None)
    pump(lambda: e.closed)
    assert run("turn", u)["owner"] == "free"


with sandbox() as root:
    app = Desktop(options([]))
    assert app.register()
    app.activate()
    u = setup(root, 1700, inputs(root, 1700))
    e = launch()
    e.track.set_active(1)
    for i, cue in enumerate(e.current()["cues"][:4]):
        e.apply_cues(
            e.s.prepare_edit(
                1, "edit", [cue["cue_id"]], f"직접 교정 {i}", i * 3000, i * 3000 + 2000
            )
        )
    save()
    scopes = ["cue"] * 33 + ["range"] * 10 + ["gap"] * 3 + ["track", "unit"]
    # Deliberately submit in a different order from playback.
    for group in range(9):
        for j in range(group, 48, 9):
            i = 10 + j * 34
            start = i * 3000
            note = capture(
                scopes[j],
                e.current(),
                [e.current()["cues"][i]],
                start,
                e.s.base["revision_id"],
                e.s.limit,
                (start, start + 1900),
            )
            e.s.notes.append(dict(note, memo=f"의견 {j:02}"))
        e.changed = True
        save()
    assert len(e.s.submitted_notes) == 48
    close()
    print("1700 x 2, four edits and nine saved batches OK")
    with patch.dict(os.environ, KERKIZO_TURN=run("begin", u)["token"]):
        assert len(run("handoff", u)["comments"]) == 48
        snap = core("open", u)["snapshot"]
        for j in range(39):
            snap["tracks"][1]["cues"][10 + j * 34]["lines"][0]["text"] = f"반영 {j:02}"
        change = core("diff", current(u), snap)
        ordered = sorted(core("comments", u), key=lambda n: n["memo"])
        keep = {n["note_id"] for n in ordered[39:]}
        links = refs(u)
        change["issues"][0].update(
            reason="대사 교정", evidence=[v for v in links if v["entry_id"] not in keep]
        )
        change["issues"].append(
            dict(
                issue_id="keep",
                decision="keep",
                reason="표현 유지",
                evidence=[v for v in links if v["entry_id"] in keep],
            )
        )
        run("apply", u, change)
        report = run("handoff", u)
        run(
            "acknowledge",
            u,
            "--through",
            report["base"]["revision_id"],
            "--token",
            report["checkpoint"]["token"],
            "--name",
            "1차 교정",
        )
        run("finish", u)
    e = launch()
    assert not e.entries
    e.show_tab("agent")
    pump(lambda: bool(getattr(e, "worklog", None)), 30)
    assert (
        e.worklog["checkpoint"] == "1차 교정"
        and e.worklog["groups"][0]["human_before"] == 1
    )
    click(e.mail_box, "처리 결과 검수")
    assert [n["memo"] for n in e.shown_notes] == [f"의견 {j:02}" for j in range(48)]
    assert sum(n["decision"] == "change" for n in e.shown_notes) == 39
    first = e.shown_notes[0]
    for j in range(48):
        n, card, _ = e.note_cards[0]
        assert n["memo"] == f"의견 {j:02}"
        click(card, "확인 후 다음")
        if j < 47:
            assert e.focused_note is e.shown_notes[0]
    assert not e.shown_notes
    e.undo_seen.emit("clicked")
    assert len(e.shown_notes) == 1
    click(e.note_cards[0][1], "확인 후 다음")
    e.quick["all"].emit("clicked")
    assert len(e.shown_notes) == 48
    print(
        "No questions or notices, 39 changed, 9 kept, 48 successive confirmations and undo OK"
    )
    win = e.follow_up(first, first)
    (field,) = (w for w in children(win) if isinstance(w, Gtk.TextView))
    put(field, "추가 검토")
    click(win, "초안 닫기")
    other = e.shown_notes[1]
    assert e.follow_up(other, other) is None
    assert "다른 항목" in e.status.get_text()
    assert e.ui["followup"]["target"] == first
    win = e.resume_request()
    (field,) = (w for w in children(win) if isinstance(w, Gtk.TextView))
    assert field.get_buffer().get_property("text") == "추가 검토"
    click(win, "재검토 요청 등록")
    save()
    close()
    with patch.dict(os.environ, KERKIZO_TURN=run("begin", u)["token"]):
        report = run("handoff", u)
        (note,) = report["comments"]
        assert note["entry_id"] != first["note_id"]
        snap = core("open", u)["snapshot"]
        snap["tracks"][1]["cues"][10]["lines"][0]["text"] = "재교정"
        change = core("diff", current(u), snap)
        change["issues"][0].update(reason="추가 교정", evidence=refs(u))
        run("apply", u, change)
        run("finish", u)
    e = launch()
    e.quick["unseen_results"].emit("clicked")
    assert len(e.s.submitted_notes) == 49
    assert any(
        n["note_id"] == note["entry_id"] and n["decision"] == "change"
        for n in e.shown_notes
    )
    assert any(
        n["note_id"] == first["note_id"] and n["decision"] == "recheck"
        for n in e.shown_notes
    )
    assert len(e.shown_notes) == 4
    print("Follow-up plus affected cue, track and unit only OK")
    close()

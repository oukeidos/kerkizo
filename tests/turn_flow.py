"""A live GTK editor, independent installed CLI processes and an abrupt exit."""

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from io_gtk import pump
from io_meter import sandbox
from recovery import current, make, run
from test_project_save import request

from kerkizo.api import core
from kerkizo.editor.app import options, put, string
from kerkizo.editor.desktop import Desktop
from kerkizo.formats import bounds, text


def launch(u):
    e = app.launch(options(["--unit", str(u)]))
    assert e
    pump(lambda: e.ready)
    return e


def save(e):
    e.win.lookup_action("save").activate(None)
    pump(lambda: not e.committing)
    assert not e.s.dirty(), e.status.get_text()


def close(e):
    e.win.lookup_action("close").activate(None)
    pump(lambda: e.closed)
    assert app.home


app = Desktop(options([]))
assert app.register()
app.activate()
if len(sys.argv) == 2:
    e = launch(Path(sys.argv[1]))
    e.open_item(e.entries[0])
    put(e.reply, "작성 중 답변")
    put(e.note, "미등록 메모")
    e.flush()
    assert not e.changed
    os._exit(71)

with sandbox() as root:
    u = make(root)
    other = make(root, unit="next")
    request(u)
    child = subprocess.run([sys.executable, "-B", __file__, str(u)], timeout=30)
    assert child.returncode == 71
    assert run("turn", u)["owner"] == "recovery"
    run("begin", u, fail=2)
    with patch.dict(os.environ, XDG_CACHE_HOME=str(root / "another")):
        assert app.launch(options(["--unit", str(u)])) is None
    e = launch(u)
    assert string(e.note) == "미등록 메모"
    e.open_item(e.entries[0])
    assert string(e.reply) == "작성 중 답변"
    assert not core("comments", u) and not core("open", u)["reviews"][0]["head"]
    e.preedit = True
    assert e.close() and run("turn", u)["owner"] == "editor"
    e.preedit = False
    e.record(True)
    e.show_tab("notes")
    e.scope.set_active(2)
    e.addnote()
    save(e)
    assert core("comments", u) and "작성 중 답변" in str(core("open", u)["reviews"])
    print(
        "GTK hard exit, recovery across caches, preedit, registered reply and note OK"
    )
    for i in range(3):
        assert run("turn", u)["owner"] == "editor"
        assert run("handoff", u, "--brief")
        run("begin", u, fail=2)
        run("ask", u, [], fail=2)
        assert run("notice", other, dict(title="다른 편", body=str(i)))
        e.track.set_active(0)
        e.list.select_row(e.list.get_row_at_index(0))
        if i == 0:
            e.lock_checks["text"].set_active(True)
            save(e)
        e.lock_checks["text"].set_active(False)
        put(e.body, f"朝{i}")
        e.action("edit")
        e.lock_checks["text"].set_active(True)
        save(e)
        live = run("open", u)
        first = live["snapshot"]["tracks"][0]["cues"][0]
        assert text(first) == f"朝{i}" and live["locks"][first["cue_id"]] == ["text"]
        if i == 0:
            put(e.note, "사본에만 보존")
            e.capture_ui()
            copy = e.s.preserve()
            raw = copy.read_bytes()
            put(e.note, "")
        run("notice", u, dict(title="대기", body="아직"), fail=2)
        close(e)
        assert run("turn", u)["owner"] == "free"
        token = run("begin", u)["token"]
        assert app.launch(options(["--unit", str(u)])) is None
        with patch.dict(os.environ, KERKIZO_TURN=token):
            assert run("handoff", u, "--brief")
            first["lines"][0]["text"] = "금지"
            run("apply", u, run("diff", current(u), live["snapshot"]), fail=2)
            run("notice", u, dict(title="인계", body=f"확인 {i}"))
            run("finish", u)
        e = launch(u)
        assert len(e.s.notices) == i + 1
        assert text(e.s.base["tracks"][0]["cues"][0]) == f"朝{i}"
        dialog, view = e.conflicts()
        assert "사본에만 보존" in string(view) and not view.get_editable()
        dialog.close()
        assert copy.read_bytes() == raw
    close(e)
    print("GTK three owner exchanges, protected text, CLI handoff, preserved copy OK")

with sandbox() as root:
    u = make(root)
    e = launch(u)
    e.list.select_row(e.list.get_row_at_index(0))
    e.shared.set_active(True)
    e.right.set_text("00:00.800")
    assert e.pending, e.form()
    save(e)
    close(e)
    a, b, _ = run("open", u)["snapshot"]["tracks"][0]["cues"]
    assert bounds(a)[1] == bounds(b)[0] == 800
    print("Shared 800ms boundary after close and reopen OK")

with sandbox() as root:
    from kerkizo.editor.app import Gtk

    u = make(root)
    e = launch(u)
    put(e.note, "전달 전")
    e.win.lookup_action("close").activate(None)
    assert e.question_close and run("turn", u)["owner"] == "editor"
    e.question_close.emit("response", Gtk.ResponseType.YES)
    pump(lambda: e.closed)
    assert run("turn", u)["owner"] == "recovery" and not run("comments", u)
    e = launch(u)
    assert string(e.note) == "전달 전"
    e.win.lookup_action("close").activate(None)
    e.question_close.emit("response", Gtk.ResponseType.NO)
    pump(lambda: e.closed)
    assert run("turn", u)["owner"] == "free" and not run("comments", u)
    e = launch(u)
    assert not string(e.note)
    close(e)
    print("Unsent note kept or explicitly discarded in close dialog OK")

with sandbox() as root:
    from test_finalization import approve
    from test_registration import transcript
    from turn_fixtures import change, pair

    u = transcript(root)
    pair(u)
    key = run("open", u)["snapshot"]["tracks"][0]["cues"][0]["cue_id"]
    span = dict(cue_id=key, start=0, end=1, quote="朝")

    def link(snap):
        return next(row for row in snap["links"] if key in row["source_ids"])

    change(u, lambda snap: link(snap).update(spans=[span]))
    approve(u, "ko")
    e = launch(u)
    e.list.select_row(e.list.get_row_at_index(0))
    put(e.body, "今")
    e.action("edit")
    assert not link(e.s.state).get("spans")
    put(e.body, "朝日")
    save(e)
    close(e)
    result = run("open", u)["snapshot"]
    assert link(result)["spans"] == [span]
    assert len(run("status", u, "--track", "ko")["pending"]) == 1
    print("Applied then typed text preserves the original quote and review scope OK")

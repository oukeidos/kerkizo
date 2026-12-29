"""Drive the actual GTK save, interrupted recovery and handoff UI in isolation."""

import os
import subprocess
import sys
import threading
from pathlib import Path
from unittest.mock import patch

from io_gtk import pump
from io_meter import sandbox
from recovery import make, run
from test_project_save import request
from test_rescue import check_batch

from kerkizo import store
from kerkizo.api import core
from kerkizo.editor import local, rescue
from kerkizo.editor.app import Gtk, options, put, string
from kerkizo.editor.desktop import Desktop
from kerkizo.editor.session import Session
from kerkizo.formats import text

app = Desktop(options([]), background_open=True)
assert app.register()
app.activate()
R = Gtk.ResponseType


def start(u):
    ready = []
    app.launch(options(["--unit", str(u)]), after=ready.append)
    return ready


def opened(ready):
    pump(lambda: ready)
    e = ready.pop()
    pump(lambda: e.ready)
    return e


def act(e, name):
    e.win.lookup_action(name).activate(None)
    pump(lambda: not e.committing)


def close(e, reply=None):
    act(e, "close")
    if reply:
        pump(lambda: e.question_close)
        e.question_close.emit("response", reply)
    pump(lambda: e.closed)


def cancel(u):
    before = core("turn", u)
    reached, go = threading.Event(), threading.Event()
    original = Session._open

    def pause(s, args):
        reached.set()
        assert go.wait(15)
        return original(s, args)

    with patch.object(Session, "_open", pause):
        win = app.launch(options(["--unit", str(u)]))
        try:
            pump(reached.is_set)
            button = win.get_child().get_last_child()
            assert button.get_label() == "취소" and button.get_sensitive()
            button.emit("clicked")
        finally:
            go.set()
        pump(lambda: not win.get_visible())
    assert core("turn", u) == before


def item(e, key):
    e.open_item(next((q, i) for q, i in e.entries if q and i["item_id"] == key))


def changes(e):
    item(e, "a")
    put(e.reply, "근거")
    e.record(True)
    e.show_tab("notes")
    e.scope.set_active(2)
    put(e.note, "이 부분 확인")
    e.addnote()
    e.track.set_active(0)
    e.list.select_row(e.list.get_row_at_index(0))
    put(e.body, "朝の編集")
    e.action("edit")


def handoff(u):
    assert run("turn", u)["owner"] == "free"
    with patch.dict(os.environ, KERKIZO_TURN=run("begin", u)["token"]):
        assert (
            run("handoff", u, "--brief")["handoff"]["base"] == core("open", u)["base"]
        )
        assert run("finish", u)["owner"] == "free"


def confirm(u, reply):
    ready = start(u)
    pump(lambda: getattr(app, "recovery_dialog", None))
    dialog = app.recovery_dialog
    assert "누락" in dialog.get_property("secondary-text")
    assert "답변 총 0건" in dialog.get_property("secondary-text")
    assert core("turn", u)["owner"] == "recovery"
    dialog.emit("response", reply)
    if reply == R.CANCEL:
        assert not ready and not app.recovery_dialog
        return
    return opened(ready)


if len(sys.argv) > 1:
    e = opened(start(Path(sys.argv[1])))
    changes(e)
    os.environ["KERKIZO_FAIL"] = "pointer"
    act(e, "save")
    raise AssertionError("child must exit during publication")

with sandbox() as root:
    u = make(root)
    request(u)
    cancel(u)
    e = opened(start(u))
    item(e, "a")
    put(e.reply, "취소")
    put(e.reply, " ")
    assert not e.s.unfinished()
    close(e)
    assert core("turn", u)["owner"] == "free"
    cancel(u)
    e = opened(start(u))
    item(e, "a")
    e.radios["confirm", None].set_active(True)
    put(e.reply, "원래")
    e.record()
    act(e, "save")
    item(e, "b")
    e.radios["confirm", None].set_active(True)
    key = e.form_key()
    item(e, "a")
    put(e.note, "미등록")
    put(e.reply, "다른 값")
    assert len(e.ui["reply_input"]) == 2
    put(e.reply, " 원래 ")
    e.radios["none", None].set_active(True)
    e.radios["confirm", None].set_active(True)
    e.flush()
    assert list(e.ui["reply_input"]) == [key] and e.ui["note"] == "미등록"
    assert not list(local.drafts())
    close(e, R.YES)
    assert core("turn", u)["owner"] == "recovery" and len(list(local.drafts())) == 1
    cancel(u)
    e = opened(start(u))
    item(e, "b")
    assert e.reply_value() == (["confirm", None], "") and string(e.note) == "미등록"
    close(e, R.NO)
    handoff(u)
    print(
        "GTK cancel first/clean/unfinished, record, restore one answer, keep other selection and memo OK"
    )

for how in ("save", "close", "later"):
    with sandbox() as root:
        u = make(root)
        request(u)
        e = opened(start(u))
        changes(e)
        original = store.persist
        failures = []

        def fault(path, *args, **kwargs):
            if "responses" in path.parts and not failures:
                failures.append(path)
                raise OSError("one response failed")
            return original(path, *args, **kwargs)

        with patch.object(store, "persist", fault):
            act(e, "save")
        assert (
            len(failures) == 1
            and "Ctrl+S" in e.status.get_text()
            and not e.s.outdated()
        )
        assert len(core("history", u)) == 1 and not core("comments", u)
        assert all(not r["head"] for r in core("open", u)["reviews"])
        run("begin", u, fail=2)
        if how == "save":
            act(e, "save")
            assert not e.s.saving and not e.s.dirty()
            close(e)
        else:
            act(e, "close")
            assert "중단" in e.question_close.get_property("text")
            e.question_close.emit("response", R.YES if how == "close" else R.NO)
            pump(lambda: not e.committing)
            pump(lambda: e.closed)
            if how == "later":
                assert core("turn", u)["owner"] == "recovery"
                run("begin", u, fail=2)
        e = opened(start(u))
        assert text(e.s.base["tracks"][0]["cues"][0]) == "朝の編集"
        check_batch(u)
        assert failures[0].is_file()
        close(e)
        handoff(u)
        print("GTK first response error, single batch and handoff OK", how)

for how in ("missing", "corrupt", "both"):
    with sandbox() as root:
        u = make(root)
        request(u)
        child = subprocess.run([sys.executable, "-B", __file__, str(u)], timeout=45)
        assert child.returncode == 91
        ((file, _),) = local.drafts()
        if how == "missing":
            file.rename(root / "isolated")
            e = opened(start(u))
        else:
            file.write_bytes(b'{"base":')
            if how == "both":
                (backup,) = rescue.state_dir().glob("*.draft")
                backup.unlink()
            before = core("turn", u)
            confirm(u, R.CANCEL)
            assert core("turn", u) == before
            run("begin", u, fail=2)
            run("reclaim", u, "--confirm", before["id"], fail=2)
            e = confirm(u, R.YES if how == "corrupt" else R.ACCEPT)
            assert any(
                p.read_bytes() == b'{"base":' for p in e.s.cache.glob("conflict-*")
            )
        if how == "both":
            assert "채택" in e.status.get_text()
            assert len(core("history", u)) == 1 and not core("comments", u)
            assert not core("open", u)["reviews"][0]["head"]
        else:
            assert "재개" in e.status.get_text(), e.status.get_text()
            check_batch(u)
        close(e)
        handoff(u)
        print(
            "GTK abrupt exit at pointer, cancel, custody, explicit recovery and handoff OK",
            how,
        )

with sandbox() as root:
    from test_followup import crash

    u = make(root)
    crash(u, "pointer")
    ((draft, _),) = local.drafts()
    draft.rename(root / "saved-away")
    e = opened(start(u))
    check_batch(u)
    assert e.s.dirty() and e.s.unfinished()
    assert "재개" in e.status.get_text()
    assert string(e.body) == "Unapplied text" and string(e.note) == "Another comment"
    assert e.ui["reply_input"] and e.ui["answers"]
    assert text(e.s.state["tracks"][1]["cues"][0]) == "두 번째"
    run("begin", u, fail=2)
    close(e, R.NO)
    check_batch(u)
    handoff(u)
    print("Recovered subsequent GTK form, note and answer before explicit discard OK")

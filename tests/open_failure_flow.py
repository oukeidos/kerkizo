"""Fail a real desktop inspection before accessing any draft, then reopen."""

from contextlib import ExitStack
from unittest.mock import patch

from io_gtk import pump
from io_meter import sandbox
from recovery import make, run

from kerkizo import store, turns
from kerkizo.api import core
from kerkizo.editor import session
from kerkizo.editor.app import Gtk, options, put, string
from kerkizo.editor.desktop import Desktop


def start():
    editors = []
    app.launch(options(["--unit", str(u)]), after=editors.append)
    pump(lambda: editors and editors[0].ready)
    return editors[0]


def close(editor, response=None):
    editor.win.lookup_action("close").activate(None)
    if response:
        pump(lambda: editor.question_close)
        editor.question_close.emit("response", response)
    pump(lambda: editor.closed)


def failed_read(contended):
    before = run("turn", u)
    app.welcome()
    with ExitStack() as stack:

        def fail(op, *args, **kwargs):
            assert op == "open" and turns.marker(u).is_file()
            if not contended:
                raise BlockingIOError("편 읽기 실패")
            stack.enter_context(store.unit_lock(u))
            return core(op, *args, **kwargs)

        with patch.object(session, "core", fail):
            progress = app.open_unit(u)
            pump(lambda: not progress.get_visible())
        expected = "다른 작업 진행 중" if contended else "편 읽기 실패"
        assert app.home.get_visible() and expected in app.message.get_text()
        assert not getattr(app, "recovery_dialog", None)
        if contended:
            assert turns.marker(u).is_file()
    assert run("turn", u) == before


with sandbox() as root:
    app = Desktop(options([]), background_open=True)
    assert app.register()
    app.activate()
    u = make(root)
    draft = raw = None
    for case in ("first", "clean", "unfinished"):
        for contended in (False, True):
            failed_read(contended)
        if case != "first":
            assert draft.read_bytes() == raw
        e = start()
        assert run("turn", u)["owner"] == "editor"
        if case == "unfinished":
            assert string(e.note) == "미등록 의견"
            close(e, Gtk.ResponseType.NO)
        elif case == "clean":
            put(e.note, "미등록 의견")
            close(e, Gtk.ResponseType.YES)
        else:
            close(e)
        owner = "recovery" if case == "clean" else "free"
        assert run("turn", u)["owner"] == owner
        if case != "unfinished":
            draft = e.s.file
            raw = draft.read_bytes()
        print("GTK read failure and contention, retry", case, "OK")

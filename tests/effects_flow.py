"""An agent edited the next subtitle rather than the one in the comment."""

import pytest
from io_gtk import pump
from io_meter import sandbox
from recovery import make
from test_effects import mapped

from kerkizo.api import core
from kerkizo.editor.app import Gtk, options, string
from kerkizo.editor.desktop import Desktop


def find(w):
    yield w
    c = w.get_first_child()
    while c:
        yield from find(c)
        c = c.get_next_sibling()


with sandbox() as root, pytest.MonkeyPatch.context() as mp:
    u = make(root)
    mapped(u, mp)
    app = Desktop(options([]))
    assert app.register()
    ed = app.launch(options(["--unit", str(u)]))
    pump(lambda: ed.ready)
    (n,) = core("comments", u)
    win, view = ed.compare_result(n)
    assert "기록된 반영 위치" in string(view) and "낮!" in string(view)
    assert any(
        isinstance(w, Gtk.Button) and w.get_label().startswith("▶ 현재 위치")
        for w in find(win)
    )
    win.close()
    choice = ed.follow_up(n, n)
    (b,) = [
        w
        for w in find(choice)
        if isinstance(w, Gtk.Button) and w.get_label().startswith("반영 위치")
    ]
    b.emit("clicked")
    (dialog,) = [
        w
        for w in Gtk.Window.list_toplevels()
        if w.get_visible() and w.get_title() == "다시 검토 요청"
    ]
    assert any(isinstance(w, Gtk.Label) and "낮!" in w.get_text() for w in find(dialog))
    dialog.close()
    ed.win.close()
    pump(lambda: ed.closed)
    print("Confirmed tab, original and mapped follow-up choice OK")

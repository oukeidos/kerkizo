"""Check real startup, per-window Gio actions and accelerator registrations."""

import gc
import os
import time
import weakref
from pathlib import Path
from tempfile import TemporaryDirectory

from recovery import make

from kerkizo.editor.app import GLib, Gtk, options, put, string
from kerkizo.editor.comment_lane import CUE_TOP
from kerkizo.editor.desktop import Desktop
from kerkizo.editor.session import Session
from kerkizo.formats import bounds

COMMON = {
    "ass-import",
    "presentation",
    "layout",
    "export-ass",
    "export-srt",
    "new",
    "import",
    "track",
    "open",
    "save",
    "export",
    "export-notes",
    "all",
    "project",
    "project-commits",
    "settings",
    "close",
    "quit",
}
PROJECT = {"refresh", "compare-tracks", "proposals", "commits"}
LOCAL = {
    "convert-pair",
    "save-as",
    "bookmark",
    "next-mark",
    "media",
    "replace",
    "create",
    "promote",
}
KEYS = {
    "refresh": "F5",
    "new": "<Control>n",
    "open": "<Control>o",
    "save": "<Control>s",
    "save-as": "<Control><Shift>s",
    "bookmark": "<Control>b",
    "next-mark": "F2",
    "media": "<Control><Shift>o",
    "import": "<Control>i",
    "export": "<Control>e",
    "settings": "<Control>comma",
    "close": "<Control>w",
    "quit": "<Control>q",
}


def inspect(app, window, expected):
    actions = set(window.list_actions())
    assert actions == expected, (expected - actions, actions - expected)
    for name in expected:
        assert window.lookup_action(name).get_enabled()
        keys = app.get_accels_for_action("win." + name)
        assert len(keys) == int(name in KEYS), (name, keys)
        if keys:
            assert Gtk.accelerator_parse(keys[0]) == Gtk.accelerator_parse(KEYS[name])
    print("Verified window actions:", sorted(expected))


with TemporaryDirectory() as temp:
    os.environ["XDG_CACHE_HOME"] = temp
    os.environ["XDG_CONFIG_HOME"] = temp
    app = Desktop(options([]))
    assert app.get_application_id() == "org.kerkizo.Editor"
    assert app.register()
    app.activate()
    assert app.home.get_visible()
    assert app.home.get_title() == "Kerkizo"
    app.new.emit("clicked")
    win = app.get_windows()[0]
    assert "Kerkizo" in win.get_title() and win.has_css_class("kerkizo")
    inspect(app, win, COMMON | LOCAL)
    opt = options(["--unit", str(make(Path(temp)))])
    # Older versions saved an unfilled time range as a blocking draft.
    saved = Session(opt)
    saved.ui.update(selection=[], pending=["3700", "4000", "", False])
    saved.save()
    ed = app.launch(opt)
    assert ed.form()[:3] == ["3700", "4000", ""]
    assert ed.pending is None
    ed.flush()
    assert not ed.s.dirty()
    assert ed and ed.win != win
    inspect(app, ed.win, COMMON | PROJECT)
    inspect(app, win, COMMON | LOCAL)
    ed.win.set_default_size(1280, 720)
    ed.scope.set_active(1)
    ed.note_start.set_text("00:01.000")
    ed.note_end.set_text("00:02.000")
    put(ed.note, "한글\n받침\n검수\n메모\n마지막")

    def pump(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            GLib.MainContext.default().iteration(False)
            time.sleep(0.002)

    adjustment = ed.note.get_parent().get_vadjustment()
    bar = ed.note.get_parent().get_next_sibling()
    assert isinstance(bar, Gtk.Scrollbar)
    deadline = time.monotonic() + 6
    while not (
        bar.get_visible() and bar.get_adjustment().get_upper() == adjustment.get_upper()
    ):
        assert time.monotonic() < deadline
        pump(0.1)
    assert ed.win.measure(Gtk.Orientation.VERTICAL, 1280).minimum <= 720
    assert adjustment.get_upper() > adjustment.get_page_size()
    target = min(12, adjustment.get_upper() - adjustment.get_page_size())
    bar.get_adjustment().set_value(target)
    assert adjustment.get_value() == target
    ed.reset_note()
    ed.cue_tab.emit("clicked")
    pump(0.35)
    ed.fit(0)
    pump(0.25)
    ed.list.select_row(ed.list.get_row_at_index(0))
    ed.list.select_row(ed.list.get_row_at_index(2))
    ed.list.get_row_at_index(2).grab_focus()
    pump(0.15)
    original = ed.selection.copy()
    assert len(original) == 2
    assert (
        not ed.split_cue.get_sensitive() and "하나만" in ed.split_cue.get_tooltip_text()
    )
    assert "체크" in ed.merge_cue.get_tooltip_text()
    assert "등록한 코멘트" in ed.save_button.get_tooltip_text()
    assert "종료" in ed.pointer_hint(ed.x(1000), 65)
    ed.status.set_text("저장 실패")
    ed.begin(None, ed.x(1000), 65)
    ed.drag_preview(None, ed.x(800) - ed.x(1000), 0)
    assert "-200ms" in ed.hint.get_text() and ed.status.get_text() == "저장 실패"
    ed.cancel_drag()
    print("Disabled help, timed hover target, drag hint and independent error OK")
    ed.begin(None, ed.x(500), 150)
    pump(0.15)
    assert ed.selection == original
    ed.finish(ed.x(700) - ed.x(500))
    pump(0.15)
    assert ed.selection == original
    assert list(map(bounds, ed.current()["cues"])) == [
        (200, 1200),
        (1000, 2000),
        (2200, 3200),
    ]
    ed.undo(False)
    assert ed.selection == original
    print("Non-contiguous timeline drag and undo OK")

    # A time range with no new cue text must not lock the subtitle list.
    def gap(ed):
        ed.list.get_row_at_index(1).grab_focus()
        pump(0.1)
        ed.begin(None, ed.x(4200), CUE_TOP + 10)
        ed.finish(ed.x(3600) - ed.x(4200))
        pump(0.15)
        assert not ed.list.get_selected_rows()
        assert ed.form() == ["3600", "4200", "", False]
        assert not ed.selection and not ed.pending

    gap(ed)
    ed.flush()
    assert not ed.s.dirty()
    ed.list.select_row(ed.list.get_row_at_index(1))
    assert len(ed.selected()) == 1 and ed.at == 1000
    ed.left.set_text("1050")
    ed.list.select_row(ed.list.get_row_at_index(2))
    assert ed.pending and ed.form()[0] == "1050"
    assert [r.get_index() for r in ed.list.get_selected_rows()] == [1]
    ed.undo(False)
    put(ed.body, "")
    ed.list.unselect_all()
    assert ed.pending and string(ed.body) == "" and len(ed.selected()) == 1
    ed.undo(False)
    gap(ed)
    put(ed.body, "추가할 글")
    ed.list.select_row(ed.list.get_row_at_index(0))
    assert not ed.selection and ed.pending and string(ed.body) == "추가할 글"
    put(ed.body, "")
    assert not ed.pending
    ed.neighbor(1)
    assert len(ed.selected()) == 1
    print("Empty range, reopened draft, timestamp and text protection OK")
    ed.win.close()
    win.close()
    ref = weakref.ref(ed)
    del ed
    deadline = time.monotonic() + 6
    while ref() is not None:
        assert time.monotonic() < deadline, "closed editor retained by GTK callbacks"
        pump(0.2)
        gc.collect()
    print("Compact window, scroll binding and editor release OK")

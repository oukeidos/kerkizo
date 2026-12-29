"""Keyboard interaction during playback and review, isolated GTK only."""

import os
import subprocess
import time
from pathlib import Path

from io_gtk import pump
from io_meter import sandbox
from recovery import make

from kerkizo.api import core
from kerkizo.editor.app import Gdk, Gtk, options, put, string
from kerkizo.editor.desktop import Desktop
from kerkizo.formats import bounds


def settle(seconds=0.14):
    until = time.monotonic() + seconds
    pump(lambda: time.monotonic() > until)


def key(name):
    subprocess.run(["xdotool", "key", name], check=True)
    settle()


home = Path.home().resolve()
if (
    os.environ.get("KERKIZO_TEST_KEYS") != "1"
    or not home.is_relative_to("/tmp")
    or os.getenv("XAUTHORITY") != str(home / "auth")
    or os.getenv("DISPLAY", "").split(".")[0] in ("", ":0")
):
    raise SystemExit("Run only in a disposable X11 session with KERKIZO_TEST_KEYS=1")
with sandbox() as root:
    app = Desktop(options([]))
    assert app.register()
    unit = make(root)
    ed = app.launch(options(["--unit", str(unit)]))
    pump(lambda: ed.ready and ed.spec)
    pop = ed.sub_menu.get_popover()
    for mode in (1, 1, 2, 0):
        ed.sub_menu.popup()
        pump(pop.get_mapped)
        ed.sub_choices[mode][0].emit("clicked")
        pump(lambda: not pop.get_mapped())
        assert ed.sub_mode == mode
    ed.track.set_active(1)
    ed.list.select_row(ed.list.get_row_at_index(0))
    ed.show_tab("notes")
    ed.scope.set_active(0)
    ed.note.grab_focus()
    subprocess.run(
        ["xdotool", "windowfocus", str(ed.win.get_surface().get_xid())], check=True
    )
    settle()
    put(ed.note, "첫 의견")
    key("ctrl+Return")
    assert len(ed.s.notes) == 1 and not ed.anchor and ed.win.get_focus() == ed.canvas
    assert (
        ed.repeated.get_visible()
        and "첫 의견" in ed.repeated.get_text()
        and "뒤 #2" in ed.repeated.get_text()
    )
    ed.set_mask(True)
    assert not ed.repeated.get_text() and not ed.output_preview.get_text()
    ed.set_mask(False)
    key("space")
    assert not string(ed.note) and ed.anchor is None and ed.player.prop("pause") == "no"
    key("space")
    key("c")
    put(ed.note, "  \n")
    assert ed.anchor is None
    put(ed.note, "내용")
    assert ed.anchor
    put(ed.note, "")
    settle()
    assert ed.scope.get_sensitive() and not ed.anchor
    ed.pin_button.emit("clicked")
    manual = ed.anchor
    put(ed.note, "직접 고정")
    put(ed.note, "")
    settle()
    assert manual and ed.anchor is manual
    key("Escape")
    assert not ed.anchor and ed.win.get_focus() == ed.canvas
    print("Register, resume, auto/manual target and cancel OK")
    ed.show_tab("cues")
    ed.right.grab_focus()
    ed.right.set_text("00:00.875")
    key("ctrl+Return")
    assert not ed.pending and bounds(ed.selected()[0]) == (0, 875)
    ed.left.grab_focus()
    ed.left.set_text("00:00.020")
    key("ctrl+s")

    def prompt():
        return next(
            w
            for w in Gtk.Window.list_toplevels()
            if w.get_visible() and w.get_title() == "변경 확인"
        )

    prompt().close()
    assert not core("history", unit) and ed.s.notes[0]["at_ms"] == 0
    ed.commit()
    prompt().get_child().get_last_child().get_last_child().emit("clicked")
    pump(lambda: not ed.committing)
    saved = core("comments", unit)[0]
    assert saved["at_ms"] == 20 and bounds(saved["quotes"][0]) == (20, 875)
    ed.right.grab_focus()
    ed.right.set_text("00:00.810")
    subprocess.run(
        ["xdotool", "windowfocus", str(ed.win.get_surface().get_xid())], check=True
    )
    pump(lambda: ed.win.is_active())
    key("ctrl+s")
    pump(lambda: not ed.committing)
    pump(lambda: not ed.pending and not ed.committing)
    assert bounds(core("open", unit)["snapshot"]["tracks"][1]["cues"][0]) == (20, 810)
    print("Time entry apply, save, cancel and confirm quote refresh OK")
    ed.win.close()
    sample = root / "paste.srt"
    original = b"1\n00:00:00,000 --> 00:00:01,000\nOriginal\n"
    sample.write_bytes(original)
    ed = app.open_file(sample)
    ed.list.select_row(ed.list.get_row_at_index(0))
    ed.body.grab_focus()
    subprocess.run(
        ["xdotool", "windowfocus", str(ed.win.get_surface().get_xid())], check=True
    )
    settle()
    ed.body.get_clipboard().set("One\r\nTwo")
    key("ctrl+a")
    key("ctrl+v")
    assert ed.form()[2] == "One\nTwo" and ed.pending
    ed.flush()
    ed.canvas.grab_focus()
    key("ctrl+y")
    assert ed.form()[2] == "One\nTwo" and ed.pending
    ed.action("edit")
    ed.files.save()
    confirm = next(
        w
        for w in Gtk.Window.list_toplevels()
        if w.get_transient_for() == ed.win and w.get_visible()
    )
    confirm.get_child().get_last_child().emit("clicked")
    assert sample.read_bytes() == original.replace(b"Original", b"One\nTwo")
    ed.win.close()
    ed = app.open_file(sample)
    ed.list.select_row(ed.list.get_row_at_index(0))
    assert ed.form()[2] == "One\nTwo"
    ed.win.close()
    print("Clipboard CRLF, redo shortcut, overwrite and reopen OK")
    f = root / "long.srt"
    f.write_text(
        "".join(
            f"{i + 1}\n00:{i // 60:02}:{i % 60:02},000 --> 00:{i // 60:02}:{i % 60:02},900\nline{i}\n\n"
            for i in range(600)
        )
    )
    ed = app.open_file(f)
    settle(0.4)
    ed.move_view(450000)
    settle()
    i, c, l, r, top = next(v for v in ed.hits if bounds(v[1])[0] == 451000)
    ed.begin(None, (l + r) / 2, top + 15)
    ed.finish(0)
    settle(0.6)
    assert ed.selection == [c["cue_id"]] and ed.win.get_focus() == ed.canvas

    def visible(widget, scroller):
        ok, rect = widget.compute_bounds(scroller)
        return ok and 0 <= rect.get_y() < scroller.get_height()

    assert visible(ed.list.bound[451], ed.cue_scroll)
    assert ed.list.bound[451].has_css_class("located")

    class Mouse:
        def __init__(self, mods):
            self.mods = mods

        def get_button(self):
            return 1

        def get_current_event_state(self):
            return self.mods

    def block(i, mods=0, dx=0):
        k = ed.current()["cues"][i]["cue_id"]
        _, _, l, r, top = next(v for v in ed.hits if v[1]["cue_id"] == k)
        ed.begin(Mouse(mods), (l + r) / 2, top + 15)
        ed.finish(dx)
        settle()
        return [w.get_index() for w in ed.list.get_selected_rows()]

    at = ed.at
    ctrl = Gdk.ModifierType.CONTROL_MASK
    shift = Gdk.ModifierType.SHIFT_MASK
    assert block(453, ctrl) == [451, 453] and ed.merge_cue.get_sensitive()
    assert block(453, ctrl) == [451] and not ed.merge_cue.get_sensitive()
    assert block(453, shift) == [451, 452, 453] and ed.at == at
    assert block(452) == [452]
    ed.find.set_text("line452")
    settle(0.35)
    assert block(451, ctrl) == [451, 452] and not ed.find.get_text()
    ed.snap.set_active(False)
    starts = [bounds(c)[0] for c in ed.selected()]
    assert block(451, dx=20) == [451, 452]
    assert [bounds(c)[0] for c in ed.selected()] == [
        t + round(20000 / ed.zoom) for t in starts
    ]
    ed.undo(False)
    settle()
    assert block(451) == [451]
    put(ed.body, "draft")
    assert block(452, ctrl) == [451] and string(ed.body) == "draft"
    ed.undo(False)
    settle()
    # GTK can keep an off-screen row bound without having allocated it yet.
    for i in (250, 125, 451):
        ed.move_view((i - 1) * 1000)
        settle()
        assert block(i) == [i]
        settle()
        ok, rect = ed.list.bound[i].compute_bounds(ed.cue_scroll)
        assert (
            ok
            and abs(
                rect.get_y() + rect.get_height() / 2 - ed.cue_scroll.get_height() / 2
            )
            < 4
        )
    print(
        "Timeline centering, group drag, hidden rows, pending draft and subtitle menu OK"
    )
    from kerkizo.editor.targets import capture

    ed.s.notes = [
        dict(
            capture(
                "gap", ed.current(), [], j * 500, ed.s.base["revision_id"], ed.s.limit
            ),
            memo=str(j),
        )
        for j in range(48)
    ]
    ed.render_notes()
    ed.focus_comment(ed.s.notes[42])
    settle(0.6)
    assert visible(ed.note_cards[42][1], ed.note_scroll)
    assert ed.win.get_focus() == ed.canvas
    print(
        "First selection centers virtual cue 452 and delayed card 43 without focus change OK"
    )
    ed.s.notes = []
    ed.win.close()

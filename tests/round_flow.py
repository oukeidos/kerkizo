"""GUI projection of the same reviewed items across multiple editing turns."""

import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from recovery import current, make

from kerkizo.api import core
from kerkizo.editor.app import Editor, GLib, Gtk, put, string


def pump(fn):
    end = time.monotonic() + 8
    while not fn():
        GLib.MainContext.default().iteration(False)
        time.sleep(0.002)
        assert time.monotonic() < end


def click(box, name):
    def buttons(w):
        if isinstance(w, Gtk.Button) and w.get_label() == name:
            yield w
        c = w.get_first_child()
        while c:
            yield from buttons(c)
            c = c.get_next_sibling()

    (button,) = buttons(box)
    button.emit("clicked")


class Trial(Editor):
    def smoke(self):
        return False


with TemporaryDirectory() as d:
    os.environ["XDG_CACHE_HOME"] = d
    u = make(Path(d))
    opt = SimpleNamespace(unit=u, media=None, audio=0, smoke=True)
    core(
        "ask",
        u,
        [
            dict(
                item_id="tone",
                kind="translation",
                prompt="말투 확인",
                cue_ids=[],
                window=dict(start_ms=0, end_ms=900),
            )
        ],
    )
    ed = Trial(opt)
    pump(lambda: ed.ready and ed.spec)
    ed.open_item(ed.entries[0])
    ed.radios["suggest", None].set_active(True)
    put(ed.reply, "아침이야")
    ed.record()
    ed.show_tab("notes")
    ed.scope.set_active(2)
    put(ed.note, "확인 부탁")
    ed.addnote()
    ed.commit()
    assert ed.item_status(*ed.entries[0]) == "answered"
    ed.win.close()
    entries = core("status", u)["unprocessed"]
    refs = [
        dict(
            kind="review",
            response_id=x["response_id"],
            response_sha256=x["sha256"],
            entry_id=x["entry"].get("note_id") or x["entry"]["answer_id"],
        )
        for x in entries
    ]
    target = core("open", u)["snapshot"]
    target["tracks"][1]["cues"][0]["lines"][0]["text"] = "아침이야"
    patch = core("diff", current(u), target)
    patch["issues"][0].update(reason="친구 사이의 말투", evidence=refs)
    core("apply", u, patch)
    ed = Trial(opt)
    pump(lambda: ed.ready and ed.spec)
    try:
        assert not ed.s.conflict and ed.status.get_text() != "초안 복원"
        ed.list.select_row(ed.list.get_row_at_index(0))
        ed.lock_checks["text"].set_active(True)
        assert ed.s.dirty()
        ed.commit()
        assert "text" in core("handoff", u)["locks"][ed.selection[0]]
        ed.lock_checks["text"].set_active(False)
        ed.commit()
        assert not core("handoff", u)["locks"]
        ed.notelist()
        assert ed.note_state(ed.shown_notes[0])["new"]
        note = ed.shown_notes[0]
        win, view = ed.compare_result(note)
        assert (
            "아침이야" in string(view)
            and "변경 전" in string(view)
            and "친구 사이" in string(view)
        )
        win.close()
        click(ed.note_rows, "다시 검토 요청")
        dialog = next(
            w for w in Gtk.Window.list_toplevels() if w.get_title() == "다시 검토 요청"
        )
        assert not ed.s.notes and not ed.anchor and not string(ed.note)
        click(dialog, "취소")
        print("Decision preview and separate follow-up draft OK")
        assert ed.timeline_notes and ed.markers
        ed.marker_switches["results"].set_active(False)
        assert not ed.timeline_notes and not ed.markers and ed.shown_notes
        ed.marker_switches["results"].set_active(True)
        click(ed.note_rows, "결과 확인")
        assert not ed.timeline_notes and ed.markers
        ed.marker_switches["done"].set_active(True)
        assert ed.timeline_notes
        ed.marker_switches["done"].set_active(False)
        assert not ed.shown_notes
        ed.state_filter.set_active(2)
        click(ed.note_rows, "고정")
        ed.state_filter.set_active(0)
        assert ed.note_state(ed.shown_notes[0])["pinned"]
        assert ed.timeline_notes
        click(ed.note_rows, "보관")
        assert not ed.timeline_notes
        assert not ed.shown_notes
        assert ed.item_status(*ed.entries[0]) == "done"
        ed.open_item(ed.entries[0])
        click(ed.mail_box, "결과 확인")
        assert not ed.markers and not ed.matching_mail()
        ed.mail_filter.set_active(2)
        assert ed.matching_mail()
        ed.mail_search.set_text("다른 제목")
        assert not ed.matching_mail()
        ed.mail_search.set_text("")
        ed.flush()
        ed.win.close()
        ed = Trial(opt)
        assert ed.mail_filter.get_active() == 2 and ed.ui["archived"]
        assert not ed.shown_notes
        assert not core("status", u)["unprocessed"]
        print("Seen results, pin, archive, search and per-unit preferences OK")
    finally:
        ed.win.close()

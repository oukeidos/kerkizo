"""Read a note and a question sharing one save in the actual GTK editor."""

from types import SimpleNamespace
from unittest.mock import patch

from io_gtk import pump
from io_meter import sandbox
from recovery import make
from test_result_changes import batch

from kerkizo.editor.app import Editor, Gtk, put, string
from kerkizo.i18n import tr


class Trial(Editor):
    def smoke(self):
        return False


def find(box, kind, name=None):
    if isinstance(box, kind) and (name is None or box.get_label() == name):
        yield box
    child = box.get_first_child()
    while child:
        yield from find(child, kind, name)
        child = child.get_next_sibling()


def click(box, name):
    (button,) = find(box, Gtk.Button, name)
    assert button.get_sensitive()
    button.emit("clicked")


def compare(box):
    click(box, tr("Compare changes"))
    (win,) = (
        w
        for w in Gtk.Window.list_toplevels()
        if w.get_visible() and w.get_title() == tr("Decision and changes")
    )
    (view,) = find(win, Gtk.TextView)
    pump(lambda: view.get_width() > 0)
    return win, view


with sandbox() as root:
    unit = make(root)
    batch(unit)
    ed = Trial(SimpleNamespace(unit=unit, media=None, audio=0, smoke=True))
    pump(lambda: ed.ready and ed.spec)
    ed.show_tab("agent")
    pump(lambda: bool(getattr(ed, "worklog", None)))
    assert len(ed.worklog["groups"]) == 1
    next(
        w
        for w in find(ed.mail_box, Gtk.Expander)
        if w.get_label() == tr("Changes by save")
    ).set_expanded(True)
    click(ed.mail_box, tr("View changes"))
    saved = next(
        w
        for w in Gtk.Window.list_toplevels()
        if w.get_visible() and w.get_title() == tr("Decision and changes")
    )
    (view,) = find(saved, Gtk.TextView)
    assert "First change" in string(view) and "Second change" in string(view)
    click(saved, tr("Close"))
    click(ed.mail_box, tr("Review results"))
    assert (
        ed.review_batch
        and len(ed.shown_notes) == 2
        and ed.pages.get_visible_child_name() == "notes"
    )
    ed.exit_batch.emit("clicked")
    assert not ed.review_batch
    print("Agent overview, full save and scoped results OK")
    ed.notelist()
    pump(lambda: len(ed.note_cards) == 2)
    cards = {n["decision"]: (n, card) for n, card, _ in ed.note_cards}
    note, card = cards["change"]
    assert ed.shown_notes[0] is note
    ed.note_sort.set_active(1)
    assert ed.shown_notes[-1] is note
    ed.note_sort.set_active(2)
    assert ed.shown_notes[0] is note
    ed.state_filter.set_active(1)
    assert not ed.shown_notes
    ed.focus_comment(note)
    assert (
        ed.peek_note is note
        and ed.state_filter.get_active() == 1
        and not ed.shown_notes
    )
    click(ed.note_rows, tr("Back to list"))
    assert not ed.peek_note and not ed.shown_notes
    ed.note_sort.set_active(0)
    ed.state_filter.set_active(0)
    cards = {n["decision"]: (n, card) for n, card, _ in ed.note_cards}
    note, card = cards["change"]
    print("Time order, reverse, recent and peek without changing filter OK")
    ed.quick["unseen_results"].emit("clicked")
    assert len(ed.shown_notes) == 2
    click(ed.note_cards[0][1], tr("Check and next"))
    assert ed.focused_note is ed.shown_notes[0] and len(ed.shown_notes) == 1
    ed.undo_seen.emit("clicked")
    assert len(ed.shown_notes) == 2
    ed.quick["all"].emit("clicked")
    click(ed.note_cards[0][1], tr("Check result"))
    assert len(ed.shown_notes) == 2 and not ed.note_state(note)["new"]
    ed.undo_seen.emit("clicked")
    cards = {n["decision"]: (n, card) for n, card, _ in ed.note_cards}
    note, card = cards["change"]
    print("Next unread, undo and keeping checked items in all records OK")
    put(ed.note, "작성 중인 메모")
    with patch("kerkizo.editor.results.PAGE", 2):
        win, view = compare(card)
        body = string(view)
        for phrase in (
            "Check wording",
            "Adjust tone",
            tr("Start") + " +50ms",
            tr("End") + " -100ms",
            tr("   · Linked cues"),
            "First change",
            "朝だ",
            tr(
                "Items were handled together. Only related changes are shown. Individual reasons cannot be separated."
            ),
        ):
            assert phrase in body, body
        assert "Second change" not in body
        click(win, tr("All changes saved together · {count}").format(count=3))
        click(win, tr("Next"))
        assert "Second change" in string(view) and "First change" not in string(view)
        click(win, tr("Previous"))
        click(win, tr("Related changes · {count}").format(count=2))
        assert string(view) == body
        assert len(list(find(view, Gtk.Button, tr("▶ At decision time")))) == 2
        click(win, tr("Close"))
    assert string(ed.note) == "작성 중인 메모"
    ed.reset_note()
    win, view = compare(cards["keep"][1])
    assert "Retain the wording" in string(view) and tr("Before change") not in string(
        view
    )
    click(win, tr("All changes saved together · {count}").format(count=3))
    assert "Second change" in string(view)
    click(win, tr("Request another review"))

    def request():
        return next(
            w
            for w in Gtk.Window.list_toplevels()
            if w.get_visible() and w.get_title() == tr("Request another review")
        )

    dialog = request()
    assert any("Keep it" in w.get_text() for w in find(dialog, Gtk.Label))
    (field,) = find(dialog, Gtk.TextView)
    put(field, "재청취 부탁")
    click(dialog, tr("Close draft"))
    assert ed.s.unfinished() and not ed.s.notes
    ed.resume_followup.emit("clicked")
    dialog = request()
    (field,) = find(dialog, Gtk.TextView)
    assert string(field) == "재청취 부탁"
    click(dialog, tr("Cancel"))
    assert not ed.s.unfinished()
    ed.open_item(
        next(pair for pair in ed.entries if pair[1].get("item_id") == "second")
    )
    win, view = compare(ed.mail_box)
    assert "Second phrase" in string(view) and "Second change" in string(view)
    assert "First change" not in string(view) and "朝だ" not in string(view)
    click(win, tr("▶ At decision time"))
    assert ed.region == (1000, 2000, False) and not win.get_visible()
    pump(lambda: ed.region is None)
    ed.set_mask(True)
    try:
        ed.compare_result(note)
    except ValueError as ex:
        assert tr("Reveal candidates first.") in str(ex)
    else:
        raise AssertionError("blind comparison")
    ed.set_mask(False)
    assert not ed.s.dirty()
    ed.notelist()
    put(ed.note, "기존 초안")
    origin = next(n for n in ed.shown_notes if n["decision"] == "change")
    dialog = ed.follow_up(origin, origin)
    (field,) = find(dialog, Gtk.TextView)
    put(field, "원음 재확인")
    click(dialog, tr("Register follow-up"))
    assert string(ed.note) == "기존 초안"
    ed.reset_note()
    ed.commit()
    from kerkizo.api import core

    (follow,) = [n for n in core("comments", unit) if n["decision"] == "pending"]
    assert (
        follow["memo"].startswith(
            tr("Follow-up · {text}").format(text="원음 재확인")
            + "\n\n"
            + tr("[Previous decision]")
            + "\n"
        )
        and origin["note_id"] in follow["memo"]
        and origin["patch_id"] in follow["memo"]
    )
    assert (
        follow["cue_ids"] == origin["cue_ids"]
        and follow["note_id"] != origin["note_id"]
    )
    assert core("handoff", unit)["comments"][0]["entry_id"] == follow["note_id"]
    ed.win.close()
    print(
        "Scoped notes, all pages, keep, follow-up, answer, playback and blind guard OK"
    )

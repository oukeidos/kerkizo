"""Drive review input and read-only copy inspection in GTK on a disposable unit."""

from copy import deepcopy

from io_gtk import pump
from io_meter import sandbox
from recovery import make, run
from test_project_save import request

from kerkizo.api import core
from kerkizo.editor.app import GLib, options, put, string
from kerkizo.editor.desktop import Desktop


def open_item(key):
    e.open_item(next((q, i) for q, i in e.entries if i["item_id"] == key))


def cancel():
    assert e.cancel_input.get_sensitive() and e.cancel_input.get_label() == "입력 취소"
    e.cancel_input.emit("clicked")
    assert not e.cancel_input.get_sensitive()


with sandbox() as root:
    app = Desktop(options([]), background_open=True)
    assert app.register()
    app.activate()
    u = make(root)
    qid = request(u)
    cue = core("open", u)["snapshot"]["tracks"][0]["cues"][0]
    common = dict(window=cue["display"], cue_ids=[cue["cue_id"]])
    core(
        "ask",
        u,
        [
            dict(
                common,
                item_id="hear",
                kind="listening",
                prompt="가림",
                options=[dict(option_id="one", text="あさ")],
            ),
            dict(common, item_id="speaker", kind="speaker", prompt="화자"),
        ],
    )
    opened = []
    app.launch(options(["--unit", str(u)]), after=opened.append)
    pump(lambda: opened)
    e = opened.pop()
    pump(lambda: e.ready)
    open_item("a")
    e.radios["confirm", None].set_active(True)
    assert e.s.unfinished() and e.item_status(*e.active_mail) == "draft"
    open_item("b")
    put(e.reply, "다른 문항의 입력")
    put(e.note, "  보존할\n메모  ")
    open_item("a")
    cancel()
    assert e.reply_value() == ([None, None], "")
    assert not e.ui.get("answers") and list(e.ui["reply_input"]) == [qid + "/b"]
    assert string(e.note) == e.ui["note"] == "  보존할\n메모  "
    e.radios["confirm", None].set_active(True)
    put(e.reply, "확인")
    e.record()
    before = deepcopy(e.ui["answers"])
    e.radios["none", None].set_active(True)
    put(e.reply, "오입력")
    cancel()
    assert before == e.ui["answers"] and e.reply_value() == (["confirm", None], "확인")
    open_item("b")
    e.record(True)
    e.win.lookup_action("save").activate(None)
    pump(lambda: not e.committing)
    assert not e.s.dirty()
    published = core("open", u)
    open_item("b")
    e.radios["none", None].set_active(True)
    put(e.reply, "변경")
    cancel()
    assert e.reply_value() == ([None, None], "다른 문항의 입력")
    assert e.group_for(e.review)["b"]["outcome"] == "hold"
    assert not e.s.dirty() and core("open", u) == published
    print("GTK unanswered, local record, saved hold, unrelated memo and question OK")

    e.radios["confirm", None].set_active(True)
    open_item("speaker")
    e.radios["speaker", "previous"].set_active(True)
    put(e.reply, "앞줄")
    e.record()
    e.radios["speaker", "next"].set_active(True)
    put(e.reply, "뒷줄")
    open_item("hear")
    assert e.blind and not e.conflict_button.get_sensitive()
    try:
        e.conflicts()
    except ValueError as exc:
        assert "공개" in str(exc)
    else:
        raise AssertionError("blind copy exposed")
    e.reveal()
    e.radios["select", "one"].set_active(True)
    put(e.reply, "음절")
    e.record()
    put(e.reply, "새 의견")
    e.flush()
    copy = e.s.preserve()
    raw = copy.read_bytes()
    dialog, view = e.conflicts()
    shown = string(view)
    assert not view.get_editable()
    assert "작성 중인 답변 · " + qid + "/b · 현재 내용 확인" in shown, shown
    for msg in (
        "화자 · 앞 대사와 같음 · 앞줄",
        "화자 · 뒤 대사와 같음 · 뒷줄",
        "후보 one · あさ · 음절",
        "후보 one · あさ · 새 의견",
    ):
        assert msg in shown, shown
    dialog.close()
    assert raw == copy.read_bytes() and core("open", u) == published
    print(
        "GTK copy read only, blinded access denied, choice without memo, speaker, candidate and memo OK"
    )
    cancel()
    open_item("speaker")
    cancel()
    open_item("b")
    cancel()
    put(e.note, " \t\n ")
    e.win.lookup_action("save").activate(None)
    pump(lambda: not e.committing)
    assert not e.s.unfinished() and not e.s.dirty()
    e.win.lookup_action("close").activate(None)
    pump(lambda: e.closed)
    assert run("turn", u)["owner"] == "free"
    print("GTK whitespace-only comment, close and handoff OK")

    def reopen():
        app.launch(options(["--unit", str(u)]), after=opened.append)
        pump(lambda: opened and opened[0].ready)
        return opened.pop()

    def select_cue(index):
        e.track.set_active(0)
        e.list.unselect_all()
        e.list.select_row(e.list.get_row_at_index(index))
        e.scope.set_active(0)
        cue_id = e.s.state["tracks"][0]["cues"][index]["cue_id"]
        assert e.selection == [cue_id]
        return cue_id

    e = reopen()
    for blank in ("", " \t\n "):
        first = select_cue(0)
        if blank:
            e.note.emit("preedit-changed", "ㅎ")
            assert e.preedit and e.anchor["cue_ids"] == [first]
            e.note.emit("preedit-changed", "")
        put(e.note, "확인")
        put(e.note, "")
        select_cue(2)
        put(e.note, "다시 쓰는 중")
        assert e.anchor["cue_ids"] == [first]
        put(e.note, blank)
        e.win.lookup_action("close").activate(None)
        pump(lambda: e.closed)
        assert run("turn", u)["owner"] == "free"
        e = reopen()
        assert not e.anchor and not string(e.note) and not e.s.conflict

    def empty_composition():
        e.note.emit("preedit-changed", "ㅎ")
        e.note.emit("preedit-changed", "")

    def drain():
        done = []
        GLib.idle_add(lambda: done.append(True))
        pump(lambda: done)

    first = select_cue(0)
    empty_composition()
    drain()
    assert e.anchor is None
    empty_composition()
    temporary = e.anchor
    e.pin_button.emit("clicked")
    third = select_cue(2)
    e.pin_button.emit("clicked")
    confirmed = e.anchor
    assert confirmed["note_id"] == temporary["note_id"]
    assert confirmed["cue_ids"] == [third]
    drain()
    assert e.anchor is confirmed
    select_cue(0)
    empty_composition()
    drain()
    assert e.anchor is confirmed
    e.cancel_note.emit("clicked")
    assert e.anchor is None
    put(e.note, "기존 입력")
    put(e.note, "")
    prior = e.anchor
    empty_composition()
    drain()
    assert prior and e.anchor is None  # empty automatic target released at idle
    e.cancel_note.emit("clicked")
    select_cue(2)
    empty_composition()
    put(e.note, "새 코멘트")
    drain()
    assert string(e.note) == "새 코멘트" and e.anchor["cue_ids"] == [third]
    e.add_note.emit("clicked")
    e.win.lookup_action("save").activate(None)
    pump(lambda: not e.committing)
    assert [n["cue_ids"] for n in core("comments", u)] == [[third]]
    assert third != first and copy.read_bytes() == raw
    e.win.lookup_action("close").activate(None)
    pump(lambda: e.closed)
    assert run("turn", u)["owner"] == "free"
    print("GTK rewrite, blank and erased automatic targets, reopen and stored cue OK")

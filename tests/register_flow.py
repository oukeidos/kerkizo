"""Real GTK controls for project registration, cancellation and stale input."""

from io_gtk import pump
from io_meter import sandbox
from test_registration import transcript

from kerkizo.api import core
from kerkizo.editor.app import options, put, string
from kerkizo.editor.desktop import Desktop

with sandbox() as root:
    u = transcript(root)
    app = Desktop(options([]), background_open=True)
    assert app.register()
    app.activate()
    opened = []
    app.launch(options(["--unit", str(u), "--smoke"]), after=opened.append)
    pump(lambda: opened)
    e = opened.pop()
    e.smoke = lambda: False
    pump(lambda: e.ready)
    assert e.win.lookup_action("track") and e.win.lookup_action("import")

    def preview(dialog):
        dialog.accept.emit("clicked")
        pump(lambda: dialog.patch or "실패" in dialog.message.get_text())
        assert "자동 대응 없음" in dialog.message.get_text()

    def commit(dialog):
        dialog.accept.emit("clicked")
        pump(lambda: not dialog.win.get_visible())
        assert "등록 완료" in e.status.get_text(), e.status.get_text()

    put(e.note, "등록하지 않은 메모")
    dialog = e.files.register_track()
    assert dialog.tid.get_text() == dialog.lang.get_text() == "en"
    dialog.tid.set_text("ko")
    dialog.lang.set_text("ko")
    preview(dialog)
    dialog.cancel.emit("clicked")
    assert not core("history", u) and string(e.note) == "등록하지 않은 메모"
    dialog = e.files.register_track()
    assert dialog.tid.get_text() == dialog.lang.get_text() == "en"
    dialog.tid.set_text("ko")
    dialog.lang.set_text("ko")
    preview(dialog)
    commit(dialog)
    assert not e.s.state["tracks"][1]["cues"] and e.track.get_active() == 0
    assert string(e.note) == "등록하지 않은 메모" and not core("comments", u)
    put(e.note, "")
    src = root / "english.srt"
    src.write_text("1\n00:00:00,000 --> 00:00:01,000\nMorning\n")
    dialog = e.files.register_track(src)
    preview(dialog)
    src.write_text(src.read_text().replace("Morning", "Hello"))
    dialog.accept.emit("clicked")
    assert "변경" in dialog.message.get_text() and len(core("history", u)) == 1
    dialog.back.emit("clicked")
    preview(dialog)
    commit(dialog)
    assert e.current()["track_id"] == "en"
    assert e.current()["cues"][0]["lines"][0]["text"] == "Hello"
    e.choose_subtitles(1)
    e.list.select_row(e.list.get_row_at_index(0))
    put(e.body, "Hello again")
    try:
        e.files.register_track()
    except ValueError as exc:
        assert "Ctrl+S" in str(exc)
    else:
        raise AssertionError("unsaved cue was not protected")
    assert string(e.body) == "Hello again"
    e.files.save()
    pump(lambda: not e.committing)
    assert not e.s.dirty(), e.status.get_text()
    ctx = core("handoff", u, "--context", "--human-changes")
    assert ctx["changes"]["counts"]["add_track"] == 2
    assert ctx["changes"]["counts"]["text"] == 1
    assert [t["track_id"] for t in ctx["handoff"]["tracks"]] == ["ja", "ko", "en"]
    e.track.set_active(1)
    assert e.current()["track_id"] == "ko" and not e.current()["cues"]
    e.new_cue.emit("clicked")
    v = e.cue_dialog
    v.left.set_text("0.000")
    v.right.set_text("1.000")
    put(v.body, "아침")
    assert v.accept.is_sensitive()
    v.accept.emit("clicked")
    e.files.save()
    pump(lambda: not e.committing)
    saved = core("open", u)["snapshot"]
    (cue,) = saved["tracks"][1]["cues"]
    assert cue["lines"][0]["text"] == "아침" and not saved["links"]
    assert any(
        r["cue_id"] == cue["cue_id"] and "unmapped" in r["flags"]
        for r in saved["pending"]
        if r["track_id"] == "ko"
    )
    assert saved["tracks"][2]["cues"][0]["lines"][0]["text"] == "Hello again"
    d = e.files.register_track()
    d.mode.set_active(1)
    d.role.set_active(2)
    d.tid.set_text("ko_b")
    d.title.set_text("대조본")
    preview(d)
    commit(d)
    assert e.current()["label"] == "대조본"
    for mode, n in [(2, 3), (3, 4)]:
        d = e.files.register_track()
        d.mode.set_active(mode)
        d.accept.emit("clicked")
        pump(lambda: d.patch)
        commit(d)
        assert len(e.track.get_model()) == n
    assert not e.current().get("archived")
    e.win.close()
    print(
        "GTK blank registration, cancel, draft preservation, changed SRT, re-preview, edit and first cue OK"
    )

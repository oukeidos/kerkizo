"""GTK comparison on two disposable tracks."""

from io_gtk import pump
from io_meter import sandbox
from test_registration import transcript

from kerkizo.api import core
from kerkizo.editor.app import options
from kerkizo.editor.desktop import Desktop

with sandbox() as root:
    u = transcript(root)
    core(
        "add-track",
        u,
        "--id",
        "sample",
        "--role",
        "candidate",
        "--language",
        "ja",
        "--srt",
        u / "inputs/ko.srt",
    )
    app = Desktop(options([]), background_open=True)
    assert app.register()
    app.activate()
    opened = []
    app.launch(options(["--unit", str(u), "--smoke"]), after=opened.append)
    pump(lambda: opened)
    e = opened.pop()
    e.smoke = lambda: False
    pump(lambda: e.ready)
    assert e.win.lookup_action("compare-tracks")
    d = e.files.compare_tracks()
    d.go.emit("clicked")
    pump(lambda: d.rows)
    assert len(d.rows) == 3 and "아침" in d.after.get_text()
    d.next.emit("clicked")
    assert "昼" in d.before.get_text() and e.at == 1000
    d.repeat.emit("clicked")
    assert e.region == (1000, 2000, True)
    d.prev.emit("clicked")
    d.stop()
    d.win.close()
    assert len(core("history", u)) == 1
    d = e.files.compare_tracks()
    d.go.emit("clicked")
    pump(lambda: d.rows)
    d.review.emit("clicked")
    pump(lambda: d.confirm)
    d.confirm.cancel.emit("clicked")
    assert len(core("history", u)) == 1
    d.confirm = None
    d.review.emit("clicked")
    pump(lambda: d.confirm)
    d.confirm.accept.emit("clicked")
    pump(lambda: not d.win.get_visible())
    assert e.current()["cues"][0]["lines"][0]["text"] == "아침"
    assert core("open", u)["snapshot"] == e.s.base
    assert core("history", u)[0]["actor"]["type"] == "human"
    e.win.close()
    print("GTK aligned columns, navigation, repeat and cancel OK")

with sandbox() as root:
    from pathlib import Path

    from test_project_save import session

    u = transcript(root)
    s = session(u)
    key = s.state["tracks"][0]["cues"][0]["cue_id"]
    s.edit(0, "edit", [key], "はい\nいいえ", 0, 1000, dialogue=True)
    assert s.commit()
    before = Path(core("final", u, "ja")["file"])
    core(
        "add-track",
        u,
        "--id",
        "ref",
        "--role",
        "reference",
        "--language",
        "ja",
        "--srt",
        before,
    )
    app.launch(options(["--unit", str(u), "--smoke"]), after=opened.append)
    pump(lambda: opened)
    e = opened.pop()
    e.smoke = lambda: False
    pump(lambda: e.ready)
    d = e.files.compare_tracks()
    d.go.emit("clicked")
    pump(lambda: d.rows)
    d.review.emit("clicked")
    pump(lambda: d.confirm)
    assert "대사 서식 (표시 동일)" in d.status.get_text()
    shown = d.confirm.after.get_text().split("\n", 1)[1]
    assert shown == "- はい\n- いいえ"
    d.confirm.accept.emit("clicked")
    pump(lambda: not d.win.get_visible())
    e.win.close()
    after = Path(core("final", u, "ja")["file"])
    assert shown in after.read_text() and after.read_bytes() == before.read_bytes()
    print("GTK dialogue display and SRT bytes match")
    app.launch(options(["--unit", str(u), "--smoke"]), after=opened.append)
    pump(lambda: opened)
    e = opened.pop()
    e.smoke = lambda: False
    pump(lambda: e.ready)
    d = e.files.compare_tracks()
    d.visit.emit("clicked")
    assert e.current()["track_id"] == "ref"
    e.selection = [e.current()["cues"][0]["cue_id"]]
    e.fill()
    assert "- はい" in e.output_preview.get_text()
    e.format_cues.emit("clicked")
    assert e.selected()[0]["layout"] == "dialogue"
    assert "- はい" in e.output_preview.get_text()
    e.s.restore(False)
    e.refresh()
    e.win.close()
    pump(lambda: e.closed)
    print("Reference navigation, selected dash conversion and undo OK")

with sandbox() as root:
    from test_quality import policy

    from kerkizo.editor.widgets import put, string

    u = transcript(root)
    s = session(u)
    first, second, _ = [c["cue_id"] for c in s.base["tracks"][0]["cues"]]
    s.edit(0, "edit", [first], "いいよ\nいいえ", 0, 500, dialogue=True)
    s.edit(0, "edit", [second], "昼", 1000, 1350)
    assert s.commit()
    policy(u, "min_ms=300\nshort_ms=300")
    app.launch(options(["--unit", str(u), "--smoke"]), after=opened.append)
    pump(lambda: opened)
    e = opened.pop()
    e.smoke = lambda: False
    pump(lambda: e.ready)
    e.smoking = False
    e.selection = [second]
    e.fill()
    print("350ms under 300ms policy", e.details.get_text())
    assert "짧음" not in e.details.get_text()
    e.selection = [first]
    e.fill()
    assert "20.0자/초" in e.details.get_text()
    put(e.body, "작성 중")
    policy(u, "short_ms=600\nspeed_cps=19")
    e.win.lookup_action("refresh").activate(None)
    pump(lambda: e.s.qa_policy["short_ms"] == 600)
    assert "짧음" in e.details.get_text() and "속도" in e.details.get_text()
    assert string(e.body) == "작성 중" and e.pending
    e.win.close()
    from kerkizo.editor.app import Gtk

    if getattr(e, "question_close", None):
        e.question_close.emit("response", Gtk.ResponseType.NO)
    pump(lambda: e.closed)
    print("F5 policy, displayed length, pending input OK")

with sandbox() as root:
    from recovery import make

    from kerkizo.formats import render, sha

    u = make(root, initialize=False)
    a = core("import", u / "inputs/ja.srt", "ja", "ja", "transcript")
    b = core("import", u / "inputs/ko.srt", "b", "ja", "candidate")
    a["cues"][0]["speech"] = dict(start_ms=30, end_ms=870)
    b["cues"][0]["display"]["start_ms"] = 120
    b["srt_sha256"] = sha(render(b))
    core("start", u, a, b)
    app.launch(options(["--unit", str(u), "--smoke"]), after=opened.append)
    pump(lambda: opened)
    e = opened.pop()
    e.smoke = lambda: False
    pump(lambda: e.ready)
    d = e.files.compare_tracks()
    d.go.emit("clicked")
    pump(lambda: d.rows)
    d.fields["text"].set_active(False)
    d.fields["timing"].set_active(True)
    assert d.drop.get_visible()
    d.preview()
    assert not d.confirm and "발화" in d.status.get_text()
    d.drop.set_active(True)
    d.next.emit("clicked")
    d.prev.emit("clicked")
    assert not d.drop.get_active()
    d.fields["display"].set_active(True)
    assert not d.drop.get_visible() and not d.fields["timing"].get_active()
    d.preview()
    pump(lambda: d.confirm)
    assert "발화" in d.confirm.after.get_text()
    d.confirm.accept.emit("clicked")
    pump(lambda: not d.win.get_visible())
    cue = e.current()["cues"][0]
    assert cue["speech"] == a["cues"][0]["speech"]
    assert cue["display"]["start_ms"] == 120
    e.win.close()
    print("GTK display-only adoption retains speech and resets consent")

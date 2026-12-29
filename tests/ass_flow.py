"""Isolated GTK staging, actual temporary tracks, and project reopen."""

from unittest.mock import patch

from io_gtk import pump
from io_meter import sandbox
from recovery import make

from kerkizo import presentation as pr
from kerkizo import projection
from kerkizo.api import core
from kerkizo.editor import output
from kerkizo.editor.app import options
from kerkizo.editor.desktop import Desktop


def comparison_layout(e):
    def geometry(ms, expected):
        e.seek(ms)
        pump(lambda: expected in e.compare_label.get_text())
        # Wait for the changed label to go through GTK size allocation.
        clock = e.win.get_frame_clock()
        frame = clock.get_frame_counter()
        e.win.add_tick_callback(lambda w, c: c.get_frame_counter() < frame + 2)
        pump(lambda: clock.get_frame_counter() >= frame + 2)
        bounds = []
        for widget in (e.tab_bar, e.cue_scroll, e.video):
            ok, rect = widget.compute_bounds(e.win)
            assert ok
            bounds.append(
                (rect.get_x(), rect.get_y(), rect.get_width(), rect.get_height())
            )
        return bounds

    active = geometry(1600, "연결 원문")
    gap = geometry(4000, "동시 원문")
    with patch.object(output, "displayed", return_value="긴 자막" * 50 + "\n둘째 줄"):
        multiline = geometry(1600, "둘째 줄")
        adjustment = e.compare_scroll.get_vadjustment()
        assert adjustment.get_upper() > adjustment.get_page_size()
        adjustment.set_value(adjustment.get_upper())
    restored = geometry(1600, "昼")
    assert adjustment.get_value() == 0
    assert active == gap == multiline == restored, (active, gap, multiline, restored)


def pair_conversion(e, root):
    from types import SimpleNamespace

    from gi.repository import Gtk

    from kerkizo.formats import import_srt

    b = import_srt(
        b"1\n00:00:00,000 --> 00:00:01,000\nEast\n\n2\n00:00:01,000 --> 00:00:02,000\nWest\n",
        "ko",
        "ko",
        "other",
    )
    t = dict(
        import_srt(
            b"1\n00:00:00,000 --> 00:00:02,000\nName\n", "titles", "ko", "other"
        ),
        content="signs",
    )
    s = dict(tracks=[b, t], links=[])
    p = pr.new("ko", "titles")
    p["rules"][t["cues"][0]["cue_id"]] = dict(
        mode="join", body_cue_id=b["cues"][0]["cue_id"], reason="test", short_text="N"
    )
    target = dict(s, presentation=p)
    merged, raw = root / "pair.srt", root / "pair.ass"
    merged.write_bytes(projection.project(target, "srt")[0])
    raw.write_bytes(projection.project(target, "ass")[0].replace(b"East", b"West"))
    paths = iter((merged, raw))
    owner = SimpleNamespace(
        win=e.win, s=SimpleNamespace(unit=None, state=s), guard=lambda fn: fn()
    )
    with patch(
        "kerkizo.editor.desktop.choose", lambda parent, title, fn: fn(next(paths))
    ):
        output.convert_pair(owner)

    def dialog(prefix):
        return next(
            w
            for w in Gtk.Window.list_toplevels()
            if w.get_visible() and (w.get_title() or "").startswith(prefix)
        )

    choice = dialog("ass/")
    box = choice.get_child()
    box.get_first_child().set_active(0)
    box.get_last_child().emit("clicked")
    check = dialog("ASS 행별 차이 확인").get_child()
    viewport = check.get_first_child().get_child()
    viewport.get_child().get_first_child().set_active(True)
    check.get_last_child().get_prev_sibling().emit("clicked")
    preview = dialog("본문 2")
    view = preview.get_child().get_first_child().get_child()
    assert "축약 N" in view.get_buffer().props.text
    preview.destroy()
    assert "presentation" not in s
    print("Pair migration, manual choice, confirmation and preview cancellation OK")


with sandbox() as root:
    u = make(root)
    core(
        "add-track",
        u,
        "--id",
        "signs",
        "--role",
        "other",
        "--language",
        "ko",
        "--content",
        "signs",
    )
    app = Desktop(options([]), background_open=True)
    assert app.register()
    app.activate()
    opened = []

    def launch():
        app.launch(options(["--unit", str(u), "--smoke"]), after=opened.append)
        pump(lambda: opened)
        e = opened.pop()
        e.smoke = lambda: False
        pump(lambda: e.ready)
        return e

    e = launch()
    pair_conversion(e, root)
    e.track.set_active(2)
    e.apply_cues(e.s.prepare_edit(2, "add", [], "하늘\n별자리 안내", 0, 3000))
    k = e.selected()[0]["cue_id"]
    p = pr.new("ko", "signs")
    output.apply(e, dict(e.s.state, presentation=p))
    dlg = output.Inspector(e)
    dlg.mode.set_active(2)
    dlg.target.set_active(2)
    dlg.reason.set_text("두 번째 대사")
    dlg.short.set_text("하늘")
    dlg.proof.set_text("observed/합성")
    dlg.fields["MarginV"].set_text("84")
    dlg.submit(True)
    assert not dlg.win.get_visible(), dlg.error.get_text()
    plain = projection.project(e.s.state, "srt")[0]
    dlg = output.Inspector(e)
    dlg.line_sizes[0].set_text("48")
    dlg.line_sizes[1].set_text("36")
    dlg.submit(True)
    assert e.s.state["presentation"]["events"][k]["line_sizes"] == [48, 36]
    assert projection.project(e.s.state, "srt")[0] == plain
    dlg = output.Inspector(e)
    dlg.reset_sizes.emit("clicked")
    dlg.submit(True)
    assert "line_sizes" not in e.s.state["presentation"]["events"][k]
    e.undo(False)
    for mode, fmt in [(3, "ass"), (4, "srt"), (3, "ass")]:
        e.choose_subtitles(mode)
        pump(lambda: e._sub_job is None and e.subfiles)
        assert e.subfiles[0].read_bytes() == projection.project(e.s.state, fmt)[0]
        comparison_layout(e)
    window = output.attach(e, e.subfiles[0])
    assert window.get_visible()
    window.destroy()
    assert "昼" in e.compare_label.get_text() and "하늘" in e.compare_label.get_text()
    assert not e.japanese.get_visible()
    for mode in (3, 4, 3):
        e.choose_subtitles(mode)
        pump(lambda: e._sub_job is None and e.subfiles)
        e.at = 1600
        e.show_japanese.set_active(True)
        assert e.japanese.get_visible() and "昼" in e.japanese.get_text(), (
            mode,
            e.at,
            e.japanese.get_text(),
            output.comparison(e)[0]["language"],
        )
        assert "昼" not in e.subfiles[0].read_text()
        e.show_japanese.set_active(False)
        assert not e.japanese.get_visible()
    e.show_japanese.set_active(True)
    pos = e.placement
    pos.check.set_active(True)
    pump(lambda: k in pos.boxes)
    x, y, w, h = pos.rect
    pos.drag.emit("drag-begin", x + w / 2, y + h / 2)
    pos.drag.emit("drag-update", w / 10, 0.0)
    pos.drag.emit("drag-end", w / 10, 0.0)
    expected = e.s.state["presentation"]["events"][k]["pos"]
    assert expected == [1152, 540], (expected, pos.rect)
    e.undo(False)
    assert "pos" not in e.s.state["presentation"]["events"][k]
    e.undo(True)
    assert e.s.state["presentation"]["events"][k]["pos"] == expected
    pos.check.set_active(False)
    e.blind = True
    e.subtitles()
    assert not e.compare_scroll.get_visible()
    assert not e.compare_label.get_text() and not e.compare_label.get_tooltip_text()
    assert not e.japanese.get_visible() and not e.japanese.get_text()
    e.blind = False
    e.files.save()
    pump(lambda: not e.committing)
    assert not e.s.dirty(), e.status.get_text()
    e.win.close()
    pump(lambda: core("turn", u)["owner"] == "free")
    for i in range(2):
        info = core("produce", u, dict(operation="inspect"))
        assert core("turn", u)["owner"] == "free"
        items = info["presentation_pending"]
        assert items
        spec = dict(
            operation="presentation-review",
            run=f"cycle{i}",
            base=info["base"],
            args=dict(decisions=items, reason="합성 대조", evidence="test/render"),
        )
        plan = core("produce", u, spec)
        core(
            "produce",
            u,
            dict(
                operation="publish",
                run=spec["run"],
                approved_sha256=plan["plan_sha256"],
            ),
        )
        assert core("turn", u)["owner"] == "free"
        e = launch()
        assert e.s.state["presentation"]["rules"][k]["mode"] == "join"
        assert e.s.state["presentation_approvals"]
        assert e.s.state["presentation"]["events"][k]["pos"] == expected
        assert e.s.state["presentation"]["events"][k]["line_sizes"] == [48, 36]
        if i == 0:
            e.track.set_active(0)
            c = e.current()["cues"][0]
            e.apply_cues(e.s.prepare_edit(0, "edit", [c["cue_id"]], "朝だ", 0, 900))
            e.files.save()
            pump(lambda: not e.committing)
            assert not e.s.dirty(), e.status.get_text()
        e.win.close()
        pump(lambda: core("turn", u)["owner"] == "free")
    print("ASS GTK profile, scope, export bytes and reopen OK")

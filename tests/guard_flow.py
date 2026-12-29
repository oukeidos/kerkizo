"""Cross-language comparison and blind listening, on a disposable copy only."""

from io_gtk import pump
from io_meter import sandbox
from recovery import make

from kerkizo.api import core
from kerkizo.editor.app import options
from kerkizo.editor.desktop import Desktop

with sandbox() as root:
    u = make(root)
    core(
        "add-track",
        u,
        "--id",
        "natural",
        "--role",
        "candidate",
        "--language",
        "ko",
        "--srt",
        u / "inputs/ko.srt",
    )
    core(
        "ask",
        u,
        [
            dict(
                item_id="listen",
                kind="listening",
                prompt="secret",
                cue_ids=[],
                window=dict(start_ms=100, end_ms=900),
            )
        ],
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
    ko = next(i for i, t in enumerate(e.s.base["tracks"]) if t["track_id"] == "ko")
    e.track.set_active(ko)
    d = e.files.compare_tracks()
    default = d.others[d.other.get_active()]
    print("default", default)
    d.other.set_active(d.others.index("ja"))
    d.go.emit("clicked")
    pump(lambda: d.rows)
    print("groups", len(d.rows), "text", d.fields["text"].get_active())
    assert default == "natural" and not d.fields["text"].get_active()
    assert d.fields["display"].get_active() and not d.fields["timing"].get_active()
    d.fields["text"].set_active(True)
    d.preview()
    assert not d.confirm and "언어" in d.status.get_text()
    d.consent.set_active(True)
    d.preview()
    pump(lambda: d.confirm)
    d.confirm.cancel.emit("clicked")
    d.next.emit("clicked")
    assert not d.consent.get_active()
    d.win.close()
    from kerkizo.editor.app import Gdk

    listening = next(
        pair for pair in e.entries if pair[0] and pair[1]["kind"] == "listening"
    )
    e.open_item(listening)
    assert e.blind
    if e.win.lookup_action("compare-tracks").get_enabled():
        d = e.files.compare_tracks()
        d.other.set_active(d.others.index("ja"))
        d.go.emit("clicked")
        pump(lambda: d.rows)
        print("masked", e.blind, "visible groups", len(d.rows))
        assert not d.rows

    def check():
        for name in (
            "compare-tracks",
            "proposals",
            "track",
            "import",
            "export",
            "export-notes",
            "all",
        ):
            assert not e.win.lookup_action(name).get_enabled()
        for call in (
            e.files.compare_tracks,
            e.files.proposals,
            e.conflicts,
            e.files.register_track,
        ):
            try:
                call()
            except ValueError as exc:
                assert "공개" in str(exc)
            else:
                raise AssertionError("mask bypass")
        assert not e.cue_tab.get_sensitive() and not e.note_tab.get_sensitive()
        assert e.shortcut(None, Gdk.KEY_Up, 0, Gdk.ModifierType.ALT_MASK)
        assert (
            e.blind and not e.cue_dialog and e.pages.get_visible_child_name() == "agent"
        )

    check()
    e.record(True)
    check()
    e.commit()
    pump(lambda: not e.committing)
    check()
    e.reveal()
    assert not e.blind and e.win.lookup_action("proposals").get_enabled()
    d = e.files.compare_tracks()
    d.other.set_active(d.others.index("ja"))
    d.go.emit("clicked")
    pump(lambda: d.rows)
    print("revealed groups", len(d.rows))
    d.win.close()
    e.win.close()
    print("same-language default, cross-language warning, cancellation OK")

"""GTK three-way review in a disposable project."""

from io_gtk import pump
from io_meter import sandbox
from test_registration import transcript

from kerkizo.api import core
from kerkizo.editor.app import options
from kerkizo.editor.desktop import Desktop
from kerkizo.editor.widgets import string

with sandbox() as root:
    u = transcript(root)
    from test_proposals import propose

    obj = propose(u, when=950)
    core("offer", u, obj)
    app = Desktop(options([]), background_open=True)
    assert app.register()
    app.activate()
    opened = []
    app.launch(options(["--unit", str(u), "--smoke"]), after=opened.append)
    pump(lambda: opened)
    e = opened.pop()
    e.smoke = lambda: False
    pump(lambda: e.ready)
    assert e.win.lookup_action("proposals")
    for action in ("correct", "hold", "accept"):
        d = e.files.proposals()
        pump(lambda: d.detail)
        assert "朝" in d.panes[0].get_text()
        d.reason.set_text("재청취")
        if action == "correct":
            d.value.get_buffer().set_text("朝です")
            d.preview(action)
            pump(lambda: d.confirm)
            d.confirm.cancel.emit("clicked")
            d.confirm = None
            assert string(d.value) == "朝です" and not core("history", u)
        d.buttons[action].emit("clicked")
        pump(lambda: d.confirm)
        d.confirm.accept.emit("clicked")
        pump(lambda: not d.win.get_visible())
    first = e.current()["cues"][0]
    assert first["lines"][0]["text"] == "朝です" and first["display"]["end_ms"] == 950
    assert core("open", u)["snapshot"] == e.s.base
    assert core("proposals", u)[0]["state"] == "accept"
    e.win.close()
    print("GTK proposal correction, cancelled preview, hold, accept and reopen OK")

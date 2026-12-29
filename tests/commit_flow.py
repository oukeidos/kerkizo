"""Run only on an isolated GTK display, using synthetic media."""

from pathlib import Path
from tempfile import TemporaryDirectory

from io_gtk import pump
from recovery import make
from test_project_save import edit, note

from kerkizo.api import core
from kerkizo.editor.app import options
from kerkizo.editor.desktop import Desktop
from kerkizo.editor.journal import show
from kerkizo.i18n import tr


def save(e):
    e.win.lookup_action("save").activate(None)
    pump(lambda: not e.committing)
    assert not e.s.dirty(), e.status.get_text()


def close(e):
    e.win.lookup_action("close").activate(None)
    pump(lambda: e.closed)


app = Desktop(options([]))
assert app.register()
app.activate()
with TemporaryDirectory() as temp:
    u = make(Path(temp))
    ed = app.launch(options(["--unit", str(u)]))
    pump(lambda: ed.ready)
    edit(ed.s)
    save(ed)
    note(ed.s)
    save(ed)
    close(ed)
    l = core("log", u)
    assert len(l["records"]) == 1 and l["records"][0]["title"] == tr(
        "User edits and review"
    ), l
    ed = app.launch(options(["--unit", str(u)]))
    pump(lambda: ed.ready)
    w = show(ed)
    pump(w.get_mapped)
    w.destroy()
    ed.play_changes([[100, 450], [1500, 2000]])
    pump(lambda: ed.region is None and ed.at >= 1900)
    assert not ed.review_queue
    ed.play_changes([[100, 450], [1500, 2000]])
    ed.seek(10)
    assert not ed.review_queue
    close(ed)
    assert core("log", u) == l and core("turn", u)["owner"] == "free"
    print("GTK reopen, close commit, review and playback OK")
    from kerkizo.editor.restore_history import preview

    ed = app.launch(options(["--unit", str(u)]))
    pump(lambda: ed.ready)
    w = show(ed)
    win = preview(
        ed,
        w,
        dict(title="직전 커밋 복원", token=l["token"], revert=l["records"][0]["id"]),
    )
    win.apply()
    pump(lambda: not ed.committing and not win.win.get_visible())
    assert ed.s.base["tracks"][1]["cues"][0]["lines"][0]["text"] == "아침"
    close(ed)
    assert len(core("log", u)["records"]) == 2
    print("GTK restore OK")
    from kerkizo.editor.series import Browser

    ed = app.launch(options(["--unit", str(u)]))
    pump(lambda: ed.ready)
    b = Browser(ed)

    def mark(b):
        b.title.set_text("전체 기록")
        b.submit(False)
        pump(lambda: not b.busy)
        assert b.plan, b.status.get_text()
        b.submit(True)
        pump(lambda: not b.busy)
        assert b.rows, b.status.get_text()

    mark(b)
    b.window.destroy()
    close(ed)
    f = Path(temp) / "draft.subwork"
    core("branch", u, "HEAD", f)
    from kerkizo.editor.desktop import file_options

    ed = app.launch(file_options(f))
    pump(lambda: ed.ready)
    b = Browser(ed)
    mark(b)
    b.copy(Path(temp) / "again.subwork")
    pump(lambda: not b.busy)
    assert (Path(temp) / "again.subwork").exists(), b.status.get_text()
    b.window.destroy()
    close(ed)
    from test_restore_commit import change

    change(f, "수정본")
    ed = app.launch(file_options(f))
    pump(lambda: ed.ready)
    b = Browser(ed)
    mark(b)
    b.compare(True)
    pump(lambda: not b.busy)
    from kerkizo.editor.widgets import string

    assert "수정본" in string(b.view)
    b.compare(True, play=True)
    pump(lambda: not b.busy)
    assert ed.region, b.status.get_text()
    ed.seek(100)
    close(ed)
    print("GTK series, independent comparison, playback and copy OK")

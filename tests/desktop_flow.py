"""Exercise desktop windows with disposable data on a GTK display."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from kerkizo.editor.app import options
from kerkizo.editor.desktop import Desktop

with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    os.environ["XDG_CACHE_HOME"] = temp
    os.environ["XDG_CONFIG_HOME"] = temp
    app = Desktop(options([]))
    assert app.register()
    app.activate()
    assert app.home.get_visible()
    app.new.emit("clicked")
    assert app.home is None
    app.get_windows()[0].close()
    sample = root / "sample.srt"
    sample.write_text("1\n00:00:00,100 --> 00:00:01,000\n아침\n")
    ed = app.open_file(sample)
    assert app.home is None and len(app.get_windows()) == 1
    app.get_windows()[0].close()
    print("Welcome, blank and SRT OK")
    broken = root / "invalid.srt"
    raw = sample.read_bytes().replace("아침".encode(), b"Alice\0 and Bob")
    broken.write_bytes(raw)
    assert app.open_file(broken) is None
    assert "NUL" in app.message.get_text() and broken.read_bytes() == raw
    print("Unsafe SRT rejected without truncating the original OK")
    ed = app.launch(options([]))
    assert app.get_accels_for_action("win.import")
    ed.files.track(sample, "ja", True)
    ed.files.track(None, "ko")
    assert ed.track.get_active() == 1 and len(ed.s.state["tracks"]) == 2
    ed.files.track(sample, "ko")
    ed.list.select_row(ed.list.get_row_at_index(0))
    for button, count in ((ed.split_cue, 2), (ed.merge_cue, 1)):
        assert button.is_sensitive()
        button.emit("clicked")
        assert ed.cue_dialog and ed.cue_dialog.accept.is_sensitive()
        ed.cue_dialog.accept.emit("clicked")
        assert len(ed.current()["cues"]) == count
    assert ed.form()[2] == "아\n침"
    print("Split and merge after standalone import OK")
    dest = root / "out"
    dest.mkdir()
    ed.files.export_all(dest)
    assert (dest / "track-1.srt").read_bytes() == sample.read_bytes()
    video = root / "audio.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=d=2",
            "-c:a",
            "pcm_s16le",
            video,
        ],
        check=True,
    )
    ed.files.media(video, 0)
    assert ed.s.limit == 2000 and ed.pic.get_visible()
    doc = root / "clip.subwork"
    ed.seek(310)
    ed.files.bookmark()
    ed.flush()
    ed.s.write(doc)
    ed.win.lookup_action("save").activate(None)
    ed.win.lookup_action("close").activate(None)
    assert app.home.get_visible()
    ed.analysis_thread.join(timeout=5)
    assert not ed.analysis_thread.is_alive()
    sample.unlink()
    reopened = app.open_file(doc)
    assert (
        reopened.at == 310
        and reopened.ui["bookmarks"] == [310]
        and reopened.s.media == video
    )
    reopened.win.close()
    print("Portable document OK")
    print("Track replace, add, export and return OK")
    from kerkizo.editor import local
    from kerkizo.editor.app import Gtk, put

    assert local.read()["recent"][0]["path"] == str(doc)
    draft = app.launch(options([]))
    put(draft.body, "미저장")
    draft.flush()
    assert draft.win.get_title().startswith("*")
    assert not draft.redo_button.is_sensitive()
    draft.redo_button.emit("clicked")
    assert draft.form()[2] == "미저장" and draft.pending
    draft.win.close()
    draft.question_close.emit("response", Gtk.ResponseType.CANCEL)
    assert not draft.closed
    assert not list(local.drafts())
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            """
import os
from kerkizo.editor.session import Session
from types import SimpleNamespace
s=Session(SimpleNamespace(unit=None,media=None,audio=0,srt=[],lang="ko",desktop=True))
s.ui["pending"]=["0","1000","미저장",False]
s.save()
os._exit(0)
""",
        ],
        check=True,
    )
    path, info = next(local.drafts())
    recovered = app.restore(path, info)
    assert recovered.form()[2] == "미저장"
    recovered.undo(True)
    assert recovered.form()[2] == "미저장" and recovered.pending
    recovered.win.close()
    recovered.question_close.emit("response", Gtk.ResponseType.NO)
    assert recovered.closed and not path.exists()
    draft.discarding = True
    draft.win.close()
    print("Recent, dirty, recovery, cancel and discard OK")
    from test_projects import fixture

    from kerkizo.api import core

    registry, opt = fixture(root / "workspace")
    raw = registry.read_bytes()
    editor = app.open_file(opt.media)
    create_win = editor.files.create_form(registry)
    box = create_win.get_child()
    first = box.get_first_child()
    first.get_last_child().set_text("demo")
    box.get_last_child().emit("clicked")
    assert registry.read_bytes() != raw
    project = registry.parent / "projects/demo/project.toml"
    unit = project.parent / "units/main"
    assert core("open", unit)["snapshot"]["tracks"][0]["language"] == "en"
    for w in app.get_windows():
        w.close()
    (unit.parent / "second").mkdir()
    picker = app.open_file(project)
    assert picker.get_title().startswith("회차 선택")
    selector = picker.get_child().get_child().get_child()
    selector.get_first_child().emit("clicked")
    assert any(w.get_title().endswith("/main") for w in app.get_windows())
    for w in app.get_windows():
        w.close()
    print("Project creation, initial snapshot and episode chooser OK")
    from gi.repository import Gio

    from kerkizo.editor.app import Gdk

    app.welcome()
    settings = app.settings(app.home)
    box = settings.get_child()
    line = box.get_first_child()
    for value in ("ja", "325", "550"):
        line.get_last_child().set_text(value)
        line = line.get_next_sibling()
    box.get_last_child().emit("clicked")
    assert options([]).lang == "ja"
    assert local.read()["width"] > 0
    sample.write_text("1\n00:00:00,100 --> 00:00:01,000\n朝\n")
    files = Gdk.FileList.new_from_list([Gio.File.new_for_path(str(sample))])
    assert app.drop_target.emit("drop", files, 0.0, 0.0)
    assert app.home is None
    app.get_windows()[0].close()
    ed = app.drop([video, sample])
    assert (
        ed.zoom == 325
        and ed.pad.get_text() == "550"
        and ed.current()["language"] == "ja"
    )
    assert ed.win.get_default_size()[0] == local.read()["width"]
    ed.win.close()
    print("Drop, preferences, layout OK")

    # A normal save of a single SRT must require explicit confirmation once.
    ed = app.open_file(sample)
    ed.selection = [ed.current()["cues"][0]["cue_id"]]
    ed.refresh()
    put(ed.body, "한글로 변경")
    ed.flush()
    assert not ed.redo_button.is_sensitive()
    ed.redo_button.emit("clicked")
    assert ed.pending and ed.form()[2] == "한글로 변경"
    assert json.loads(ed.s.file.read_bytes())["ui"]["pending"] == ed.pending
    for action in ("delete", "merge", "up", "down"):
        try:
            ed.action(action)
        except ValueError as exc:
            assert "초안" in str(exc)
        else:
            raise AssertionError(action)
        assert ed.pending and ed.form()[2] == "한글로 변경"
    ed.action("edit")
    ed.undo(False)
    assert ed.redo_button.is_sensitive()
    put(ed.body, "새 입력")
    assert not ed.redo_button.is_sensitive()
    ed.undo(True)
    assert ed.pending and ed.form()[2] == "새 입력"
    ed.undo(False)
    ed.redo_button.emit("clicked")
    assert not ed.pending and ed.form()[2] == "한글로 변경"
    ed.win.lookup_action("save").activate(None)
    prompt = next(
        w
        for w in Gtk.Window.list_toplevels()
        if w.get_transient_for() == ed.win and w.get_visible()
    )
    assert "한글" not in sample.read_text()
    prompt.get_child().get_last_child().emit("clicked")
    assert "한글" in sample.read_text()
    put(ed.body, "두 번째 변경")
    ed.action("edit")
    ed.win.close()
    ed.question_close.emit("response", Gtk.ResponseType.YES)
    assert ed.closed and "두 번째" in sample.read_text()
    print("Confirmed SRT overwrite and save on close OK")

    # A replacement must not inherit consent to overwrite a different SRT.
    ed = app.open_file(sample)
    ed.files.save()
    prompt = next(
        w
        for w in Gtk.Window.list_toplevels()
        if w.get_transient_for() == ed.win and w.get_visible()
    )
    prompt.get_child().get_last_child().emit("clicked")
    before = sample.read_bytes()
    other = root / "other.srt"
    other.write_text("1\n00:00:00,000 --> 00:00:00,800\n別の字幕\n")
    ed.files.track(other, "ja", True)
    ed.files.save()
    assert sample.read_bytes() == before, "replacement overwrote original SRT"
    assert ed.win.chooser.get_visible() and ed.s.dirty()
    ed.win.chooser.destroy()
    ed.win.close()
    ed.question_close.emit("response", Gtk.ResponseType.NO)
    assert other.read_text().endswith("別の字幕\n")
    print("Replacement requires a new destination OK")


with tempfile.TemporaryDirectory() as temp:
    from longform import inputs

    from kerkizo.editor.virtual import VirtualCues

    root = Path(temp)
    os.environ["XDG_CACHE_HOME"] = temp
    os.environ["XDG_CONFIG_HOME"] = temp
    sample, other = inputs(root, 1000)
    for replace in (True, False):
        ed = app.launch(options([]))
        ed.files.track(sample, "ja", replace)
        assert isinstance(ed.list, VirtualCues)
        assert ed.list.strings.get_n_items() == len(ed.visible) == 1000
        assert ed.lasttrack == ed.track.get_active() == int(not replace)
        ed.files.track(other, "ko", True)
        ed.list.select_row(ed.list.get_row_at_index(999))
        assert ed.selection == [ed.current()["cues"][-1]["cue_id"]]
        ed.find.set_text("없는검색결과")
        ed.populate()
        assert not ed.visible
        ed.find.set_text("")
        ed.populate()
        assert len(ed.visible) == 1000
        ed.win.close()
        ed.question_close.emit("response", Gtk.ResponseType.NO)
        assert ed.closed
    print("Virtualized import after new or replacement and selection OK")

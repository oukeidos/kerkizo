"""Exercise a new process and disposable desktop profile for each locale."""

import gettext
import math
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from kerkizo import i18n


def children(widget):
    yield widget
    child = widget.get_first_child()
    while child:
        yield from children(child)
        child = child.get_next_sibling()


class Expanded(gettext.NullTranslations):
    """Keep all substitutions intact while stressing the minimum window size."""

    def gettext(self, message):
        return message + "x" * math.ceil(len(message) * 0.4)

    def ngettext(self, one, many, n):
        return self.gettext(one if n == 1 else many)


def exercise(code, root):
    stress = code == "expanded"
    if stress:
        code = "en"
    i18n.configure(code)
    if stress:
        i18n._messages = Expanded()
    from io_gtk import pump

    from kerkizo import document, inspection
    from kerkizo.editor import local
    from kerkizo.editor.app import Gtk, options
    from kerkizo.editor.desktop import Desktop
    from kerkizo.editor.diagnostics import describe
    from kerkizo.formats import digest, render

    task = inspection.Inspection()
    assert describe(task.message) == i18n.tr("Checking files")
    sample = root / "sample"
    sample.write_bytes(b"timeline")
    with inspection.tracking(task):
        digest(sample)
    assert describe(task.message) == i18n.tr(
        "Checking fingerprint · {percent}%"
    ).format(percent=100)
    try:
        document.validate({"format": "invalid"})
    except ValueError as exc:
        assert describe(exc) == i18n.tr("Unsupported work file")
    else:
        raise AssertionError("Invalid file accepted")
    assert "字幕.txt" in describe(FileNotFoundError("字幕.txt"))
    local.preferences("ja", 200, 1000, code)
    app = Desktop(options([]))
    assert app.register()
    app.activate()
    pump(lambda: app.home.get_width() > 0)
    assert app.home.measure(Gtk.Orientation.HORIZONTAL, -1).minimum <= 1024
    assert app.new.get_label() == i18n.tr("New work")
    assert i18n.LANGUAGES[code] in app.language_button.get_label()
    settings = app.settings(app.home)
    (picker,) = (w for w in children(settings) if isinstance(w, Gtk.DropDown))
    pump(lambda: picker.get_width() > 0)
    assert settings.get_width() <= 1024 and settings.get_height() <= 700
    for line in children(settings):
        if isinstance(line, Gtk.Label) and line.get_wrap() and line.get_mapped():
            assert not line.get_layout().is_ellipsized()
            assert line.get_layout().get_unknown_glyphs_count() == 0
    assert i18n.OPTIONS[picker.get_selected()] == code
    picker.set_selected(i18n.OPTIONS.index("en" if code != "en" else "ko"))
    settings.get_child().get_last_child().emit("clicked")
    assert i18n.language == code and options([]).lang == "ja"
    assert local.read()["ui_language"] != code
    path = root / "字幕.srt"
    text = "저장 Save 取消 日本語"
    path.write_text(f"1\n00:00:00,100 --> 00:00:01,000\n{text}\n")
    ed = app.open_file(path)
    ed.win.set_default_size(1024, 700)
    pump(lambda: ed.win.get_width() > 0 and ed.delete_cue.get_width() > 0)
    assert ed.win.measure(Gtk.Orientation.HORIZONTAL, -1).minimum <= 1024
    assert ed.win.measure(Gtk.Orientation.VERTICAL, 1024).minimum <= 700
    for widget in (ed.save_button, ed.delete_cue):
        assert widget.get_mapped()
        assert (
            widget.get_width()
            >= widget.get_child().measure(Gtk.Orientation.HORIZONTAL, -1).minimum
        )
    actions = []
    for syllable in ("ㅎ", "にほ", "简", "繁"):
        ed.body.emit("preedit-changed", syllable)
        assert ed.body in ed.preedit
        ed.guard(lambda: actions.append(1))
        assert not actions
        ed.body.emit("preedit-changed", "")
        assert not ed.preedit
    ed.guard(lambda: actions.append(1))
    assert actions == [1]
    assert ed.delete_cue.get_label() == i18n.tr("Delete")
    assert app.get_accels_for_action("win.save")
    assert ed.current()["language"] == "ja"
    assert text.encode() in render(ed.current())
    ed.s.edit(0, "add", [], "추가 版本", 1100, 1500)
    dest = root / "sample.subwork"
    ed.s.write(dest)
    before = dest.read_bytes()
    raw = render(ed.current())
    assert "추가 版本".encode() in raw
    ed.win.close()
    ed = app.open_file(dest)
    assert render(ed.current()) == raw
    assert dest.read_bytes() == before
    ed.win.close()
    print(
        "expanded" if stress else code,
        "preferences, mixed text, edit, save and reopen OK",
    )


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for code in (*i18n.LANGUAGES, "expanded"):
            subprocess.run([sys.executable, "-B", __file__, code], check=True)
    else:
        with TemporaryDirectory() as temp:
            for key in ("CACHE", "CONFIG", "STATE"):
                os.environ[f"XDG_{key}_HOME"] = str(Path(temp) / key)
            exercise(sys.argv[1], Path(temp))

"""Desktop entry points shared by the welcome screen and editor windows."""

import os
from concurrent.futures import CancelledError, ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from gi.repository import Gio, GLib, Pango

from .. import i18n, inspection
from ..i18n import tr
from ..store import stamp
from . import local
from .app import Editor, Gdk, Gtk, button, label, options, row, scroll
from .diagnostics import describe as diagnostic
from .rescue import RecoveryRequired
from .session import Session

_readers = ThreadPoolExecutor(max_workers=2, thread_name_prefix="kerkizo-open")


def prepare(app, task, finish, failure, parent=None):
    """Keep GTK objects on the main thread. A failed load leaves the old window intact."""
    win = Gtk.ApplicationWindow(
        application=app,
        title="Kerkizo",
        deletable=False,
        transient_for=parent,
        modal=bool(parent),
    )
    box = Gtk.Box(
        spacing=12, margin_top=18, margin_bottom=18, margin_start=24, margin_end=24
    )
    box.append(Gtk.Spinner(spinning=True))
    check = inspection.Inspection()
    message = Gtk.Label(label=diagnostic(check.message), xalign=0, width_chars=34)
    box.append(message)
    cancel = button(box, tr("Cancel"), check.cancel, tip="cancel")
    cancel.set_tooltip_text(
        tr(
            "Stop checking and keep the current work. You cannot cancel once draft recovery begins."
        )
    )

    def refresh():
        message.set_text(diagnostic(check.message))
        cancel.set_sensitive(not (check.cancelled or check.finished))
        return True

    timer = GLib.timeout_add(60, refresh)

    def inspect():
        with inspection.tracking(check):
            inspection.report(tr("Checking input files"))
            result = task()
            inspection.complete()
            return result

    win.set_child(box)
    win.connect("close-request", lambda *_: True)
    win.present()

    def done(future):
        GLib.source_remove(timer)
        try:
            finish(future.result())
        except CancelledError:
            failure(tr("File check canceled."))
        except Exception as exc:
            failure(exc if isinstance(exc, RecoveryRequired) else diagnostic(exc))
        finally:
            win.destroy()
        return False

    _readers.submit(inspect).add_done_callback(
        lambda f: GLib.idle_add(done, f, priority=GLib.PRIORITY_DEFAULT)
    )
    return win


def choose(parent, title, callback, name=None, folder=False):
    action = Gtk.FileChooserAction
    mode = action.SELECT_FOLDER if folder else action.SAVE if name else action.OPEN
    dialog = Gtk.FileChooserNative.new(
        title, parent, mode, tr("Save") if name else tr("Select"), tr("Cancel")
    )
    if name:
        dialog.set_current_name(name)

    def response(d, result):
        if result == Gtk.ResponseType.ACCEPT:
            path = d.get_file().get_path()
            if path:
                callback(Path(path))
        d.destroy()

    dialog.connect("response", response)
    parent.chooser = dialog
    dialog.show()


def file_options(path, lang=None):
    opt = options([])
    lang = lang or local.subtitle_language()
    opt.lang = lang
    if path.suffix.lower() in (".srt", ".ass"):
        opt.srt = [f"{lang}={path.resolve()}"]
    elif path.suffix.lower() == ".subwork":
        opt.document = path.resolve()
    elif path.name == "project.toml":
        opt.project = path
    else:
        opt.media = path
    return opt


class Desktop(Gtk.Application):
    def __init__(self, opt, *, background_open=False):
        # IBus 1.5.29 can omit the final empty preedit in synchronous
        # mode with Mozc and libpinyin. Set the default before the first
        # GTK input context, respecting a caller's explicit preference.
        os.environ.setdefault("IBUS_ENABLE_SYNC_MODE", "2")
        super().__init__(
            application_id="org.kerkizo.Editor", flags=Gio.ApplicationFlags.NON_UNIQUE
        )
        self.initial = opt
        self.background_open = background_open
        self.home = None

    def do_activate(self):
        opt = self.initial
        if opt.path:
            self.open_file(opt.path, opt.lang)
        elif opt.unit or opt.media or opt.srt or opt.project:
            self.launch(opt)
        else:
            self.welcome()

    def settings(self, win):
        from .actions import form

        cfg = local.read()
        extra = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        selector = row(extra)
        selector.append(
            Gtk.Label(label=tr("Interface language"), xalign=0, hexpand=True, wrap=True)
        )
        languages = Gtk.DropDown.new_from_strings(
            [tr("System default"), *i18n.LANGUAGES.values()]
        )
        languages.set_selected(i18n.OPTIONS.index(i18n.preference(cfg)))
        selector.append(languages)
        extra.append(
            Gtk.Label(
                label=tr(
                    "Interface language changes take effect the next time you start Kerkizo."
                ),
                xalign=0,
                wrap=True,
                max_width_chars=44,
            )
        )
        return form(
            win,
            tr("Preferences"),
            [
                (tr("Default subtitle language"), cfg.get("language", "en")),
                (tr("Timeline pixels per second"), cfg.get("zoom", 200)),
                (tr("Loop padding (ms)"), cfg.get("pad", 1000)),
            ],
            tr("Save"),
            lambda *args: local.preferences(
                *args, i18n.OPTIONS[languages.get_selected()]
            ),
            extra=extra,
        )

    def enable_drop(self, win):
        target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)

        def drop(_, files, x, y):
            paths = [f.get_path() for f in files.get_files()]
            if not paths or not all(paths):
                self.welcome(tr("Select a local file"))
                return False
            return self.drop([Path(p) for p in paths]) is not None

        target.connect("drop", drop)
        win.add_controller(target)
        return target

    def drop(self, paths):
        if len(paths) == 1:
            return self.open_file(paths[0])
        opt = options([])
        for p in paths:
            if p.suffix.lower() in (".srt", ".ass"):
                import re

                lang = p.stem.split(".")[-1]
                if "." not in p.stem or not re.fullmatch("[a-z]{2,3}", lang):
                    lang = opt.lang
                opt.srt.append(f"{lang}={p}")
            elif opt.media or p.suffix.lower() in (".toml", ".subwork"):
                self.welcome(
                    tr("Drop one video with SRT or ASS files, or a single work file")
                )
                return None
            else:
                opt.media = p
        return self.launch(opt)

    def close_home(self, win):
        self.home = None
        return False

    def welcome(self, message=""):
        if self.home is None:
            win = self.home = Gtk.ApplicationWindow(
                application=self, title="Kerkizo", default_width=820, default_height=540
            )
            box = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=12,
                margin_top=36,
                margin_bottom=30,
                margin_start=48,
                margin_end=48,
            )
            win.set_child(box)
            heading = row(box)
            label(heading, "Kerkizo").add_css_class("title-1")
            self.language_button = button(
                heading,
                "🌐 " + i18n.LANGUAGES[i18n.language],
                lambda: self.settings(win),
            )
            self.language_button.set_tooltip_text(tr("Interface language"))
            label(
                box, tr("Drop a video with SRT or ASS subtitles, or a saved work file.")
            ).add_css_class("dim-label")
            win.connect("close-request", self.close_home)
            self.drop_target = self.enable_drop(win)
            columns = Gtk.Box(spacing=30, vexpand=True)
            box.append(columns)
            footer = box
            box = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=10,
                width_request=260,
                hexpand=False,
            )
            columns.append(box)
            label(box, tr("Get started")).add_css_class("heading")
            new = button(
                box, tr("New work"), lambda: self.launch(options([])), tip="new"
            )
            new.add_css_class("suggested-action")
            button(
                box,
                tr("Open work, video or subtitles…"),
                lambda: choose(
                    win, tr("Open a work file, video, SRT or ASS"), self.open_file
                ),
                tip="open",
            )
            button(
                box,
                tr("Open project…"),
                lambda: choose(win, tr("Select project.toml"), self.open_file),
                tip="project",
            )
            button(
                box,
                tr("New project from video…"),
                lambda: choose(win, tr("Select reference video"), self.new_project),
                tip="new-project",
            )
            button(box, tr("Preferences…"), lambda: self.settings(win), tip="settings")
            items = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            viewport = scroll(columns, items, 100)
            viewport.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            viewport.set_hexpand(True)
            label(items, tr("Resume work")).add_css_class("heading")
            for path, info in local.drafts():
                action = button(
                    items,
                    tr("Recover · ") + Path(info["title"]).name,
                    lambda p=path, i=info: self.restore(p, i),
                )
                action.get_child().set_ellipsize(Pango.EllipsizeMode.MIDDLE)
                action.set_tooltip_text(info["title"])
            recent = local.read().get("recent", [])
            if recent:
                label(items, tr("Recent work")).add_css_class("heading")
            for item in recent:
                stamp = (
                    datetime.fromtimestamp(item["modified"]).strftime("%m/%d %H:%M")
                    if item.get("modified")
                    else ""
                )
                path = Path(item["path"])
                title = (
                    f"{path.parents[1].name} / {path.name}"
                    if item["unit"]
                    else path.name
                )
                recent_button = button(items, "", lambda i=item: self.reopen(i))
                recent_button.set_tooltip_text(str(path))
                content = Gtk.Box(
                    orientation=Gtk.Orientation.VERTICAL,
                    spacing=3,
                    margin_top=4,
                    margin_bottom=4,
                )
                recent_button.set_child(content)
                label(content, title).set_ellipsize(Pango.EllipsizeMode.MIDDLE)
                details = Gtk.Box(spacing=12)
                content.append(details)
                pos = int(item["at"]) // 1000
                label(
                    details,
                    ", ".join(item["languages"]) + f"  ·  {pos // 60:02}:{pos % 60:02}",
                ).add_css_class("dim-label")
                details.append(Gtk.Label(label=stamp))
            if not recent and not items.get_first_child().get_next_sibling():
                label(items, tr("Recent files will appear here.")).add_css_class(
                    "dim-label"
                )
            self.message = label(footer)
            self.message.set_wrap(True)
            self.message.set_ellipsize(0)
            self.new = new
        self.message.set_text(message)
        self.home.present()

    def open_file(self, path, lang=None):
        return self.launch(file_options(path, lang))

    def reopen(self, item):
        path = Path(item["path"])
        if item["unit"]:
            opt = options([])
            opt.unit = path
            return self.launch(opt)
        return self.open_file(path, item["languages"][0])

    def restore(self, path, info):
        opt = options([])
        if info["unit"]:
            opt.unit = Path(info["unit"])
        else:
            opt.recover = path
        return self.launch(opt)

    def new_project(self, path):
        return self.launch(
            file_options(path),
            after=lambda editor: editor.guard(editor.files.new_project),
        )

    def open_unit(self, path):
        opt = options([])
        opt.unit = path
        return self.launch(opt)

    def episodes(self, project, callback, episode=None, parent=None):
        if project.name != "project.toml" or not project.is_file():
            raise ValueError(tr("Choose a project.toml file"))
        units = sorted(
            p
            for p in (project.resolve().parent / "units").iterdir()
            if p.is_dir() and not p.is_symlink()
        )
        if episode:
            units = [u for u in units if u.name == episode]
        if not units:
            raise ValueError(tr("Episode not found"))
        if len(units) == 1:
            return callback(units[0])
        chooser = Gtk.ApplicationWindow(
            application=self,
            title=tr("Select episode · ") + project.parent.name,
            default_width=420,
            default_height=360,
            transient_for=parent,
            modal=True,
        )
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        sw = Gtk.ScrolledWindow()
        sw.set_child(box)
        chooser.set_child(sw)

        def select(unit):
            chooser.destroy()
            callback(unit)

        for u in units:
            button(box, u.name, lambda u=u: select(u)).set_tooltip_text(
                tr("Open subtitles and review history for {name}.").format(name=u.name)
            )
        chooser.present()
        return chooser

    def launch(self, opt, after=None):
        def failed(error):
            if not isinstance(error, RecoveryRequired):
                return self.welcome(diagnostic(error))
            self.welcome(
                tr(
                    "Recovery pending. Cancel to keep the editing lock and original files."
                )
            )
            dialog = Gtk.MessageDialog(
                transient_for=self.home,
                modal=True,
                text=tr("Review interrupted edit"),
                secondary_text=diagnostic(error),
            )
            self.recovery_dialog = dialog
            dialog.add_button(tr("Cancel"), Gtk.ResponseType.CANCEL)
            if error.can_restore:
                dialog.add_button(tr("Recover draft"), Gtk.ResponseType.YES)
            dialog.add_button(
                tr("Keep a copy and use saved version"), Gtk.ResponseType.ACCEPT
            )
            dialog.set_default_response(Gtk.ResponseType.CANCEL)

            def respond(win, response):
                win.destroy()
                self.recovery_dialog = None
                if response in (Gtk.ResponseType.YES, Gtk.ResponseType.ACCEPT):
                    opt.recovery_choice = (
                        error.proof,
                        "restore" if response == Gtk.ResponseType.YES else "adopt",
                    )
                    self.launch(opt, after)

            dialog.connect("response", respond)
            dialog.present()

        try:
            if opt.project:
                return self.episodes(
                    opt.project, self.open_unit, opt.episode, self.home
                )
            opt.desktop = True

            def show(result):
                session, key = result
                try:
                    if session.media and stamp(session.media) != key:
                        raise ValueError(tr("Media changed. Reopen the file."))
                    editor = Editor(opt, self, session=session)
                except Exception:
                    session.release()
                    raise
                editor.files.remember()
                if self.home:
                    self.home.destroy()
                    self.home = None
                if after:
                    after(editor)
                return editor

            def load():
                session = Session(opt)
                return session, stamp(session.media) if session.media else None

            if self.background_open and (
                opt.media
                or opt.unit
                or opt.srt
                or getattr(opt, "document", None)
                or getattr(opt, "recover", None)
            ):
                return prepare(self, load, show, failed, self.home)
            return show(load())
        except Exception as exc:
            failed(exc)
            return

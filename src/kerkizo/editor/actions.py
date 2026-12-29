"""Window-scoped file commands. Keep each project session independent."""

from gi.repository import Gio

from ..formats import import_srt, times
from ..i18n import tr
from ..store import stamp
from . import local, session
from .app import Gtk, button, entry, label, options, row, string
from .desktop import choose, prepare
from .diagnostics import describe as diagnostic
from .player import Player


def form(parent, title, fields, accept, submit, *, extra=None):
    win = Gtk.Window(title=title, transient_for=parent, modal=True, default_width=420)
    box = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL,
        spacing=12,
        margin_top=20,
        margin_bottom=20,
        margin_start=20,
        margin_end=20,
    )
    win.set_child(box)
    entries = []
    for caption, value in fields:
        line = row(box)
        line.append(Gtk.Label(label=caption, xalign=0, hexpand=True, wrap=True))
        entries.append(entry(line, value, 24))
    if extra is not None:
        box.append(extra)
    error = label(box)
    error.set_ellipsize(0)
    error.set_wrap(True)

    def done():
        try:
            submit(*(w.get_text().strip() for w in entries))
            win.destroy()
        except Exception as exc:
            error.set_text(diagnostic(exc))

    button(box, accept, done).add_css_class("suggested-action")
    win.present()
    return win


class Actions:
    def __init__(self, editor, top):
        self.e = e = editor
        from . import output

        self.menu = Gio.Menu()
        top.prepend(
            Gtk.MenuButton(
                label=tr("File"),
                menu_model=self.menu,
                tooltip_text=tr("Open, save, export subtitles and set preferences"),
            )
        )
        self.add(
            "new", tr("New work"), "<Control>n", lambda: e.desktop.launch(options([]))
        )
        self.add(
            "open",
            tr("Open…"),
            "<Control>o",
            lambda: choose(e.win, tr("Open"), e.desktop.open_file),
        )
        self.add("save", tr("Save"), "<Control>s", self.save)
        from .series import Browser

        self.add(
            "project-commits",
            tr("Project and work file commits…"),
            None,
            lambda: Browser(e),
        )
        if not e.s.unit:
            self.add(
                "save-as",
                tr("Save as…"),
                "<Control><Shift>s",
                lambda: self.save(True),
            )
            self.add(
                "bookmark", tr("Toggle bookmark here"), "<Control>b", self.bookmark
            )
            self.add("next-mark", tr("Next bookmark"), "F2", self.next_mark)
            self.add(
                "media",
                tr("Open or replace video…"),
                "<Control><Shift>o",
                lambda: choose(e.win, tr("Select video"), self.ask_media),
            )
            self.add(
                "import",
                tr("Import subtitles…"),
                "<Control>i",
                lambda: choose(e.win, tr("Select SRT"), self.ask_track),
            )
            self.add(
                "replace",
                tr("Replace selected track…"),
                None,
                lambda: choose(
                    e.win, tr("Select SRT"), lambda path: self.ask_track(path, True)
                ),
            )
            self.add(
                "track", tr("New subtitle track…"), None, lambda: self.ask_track(None)
            )
        self.add(
            "export-notes",
            tr("Advanced · Export registered drafts (JSON)…"),
            None,
            lambda: e.saveas(True),
        )
        if e.s.unit:
            self.add(
                "track",
                tr("Add, duplicate or archive tracks…"),
                None,
                lambda: self.register_track(),
            )
            self.add(
                "import",
                tr("Import SRT into track…"),
                "<Control>i",
                lambda: choose(e.win, tr("Select track SRT"), self.register_track),
            )
            from .journal import show

            self.add("commits", tr("Commit history and review…"), None, lambda: show(e))
            self.add("proposals", tr("Review agent proposals…"), None, self.proposals)
            self.add("compare-tracks", tr("Compare tracks…"), None, self.compare_tracks)
            self.add(
                "refresh",
                tr("Check saved version and review base"),
                "F5",
                lambda: e.check_updates(True),
            )
        self.add(
            "ass-import",
            tr("Inspect and import ASS…"),
            None,
            lambda: choose(
                e.win,
                tr("Select ASS"),
                lambda path: e.guard(lambda: output.attach(e, path)),
            ),
        )
        if not e.s.unit:
            self.add(
                "convert-pair",
                tr("Link SRT and ASS to a two-track copy…"),
                None,
                lambda: output.convert_pair(e),
            )
        self.add(
            "presentation",
            tr("SRT and ASS output settings…"),
            None,
            lambda: output.setup(e),
        )
        self.add(
            "layout",
            tr("Selected cue layout and SRT text…"),
            None,
            lambda: output.Inspector(e),
        )
        for fmt in ("ass", "srt"):
            self.add(
                "export-" + fmt,
                tr("Export {format} using output settings…").format(format=fmt.upper()),
                None,
                lambda fmt=fmt: output.export(e, fmt),
            )
        self.add(
            "export", tr("Export subtitles…"), "<Control>e", lambda: e.saveas(False)
        )
        self.add(
            "all",
            tr("Export all tracks…"),
            None,
            lambda: choose(
                e.win,
                tr("Choose an empty folder"),
                lambda p: e.guard(lambda: self.export_all(p)),
                folder=True,
            ),
        )
        self.add(
            "project",
            tr("Open project…"),
            None,
            lambda: choose(e.win, tr("Select project.toml"), e.desktop.open_file),
        )
        if not e.s.unit:
            self.add("create", tr("Convert to new project…"), None, self.new_project)
            self.add(
                "promote",
                tr("Move to an empty episode in a project…"),
                None,
                lambda: choose(
                    e.win,
                    tr("Select project.toml"),
                    lambda p: e.guard(
                        lambda: e.desktop.episodes(p, self.transfer, parent=e.win)
                    ),
                ),
            )
        self.add(
            "settings",
            tr("Preferences…"),
            "<Control>comma",
            lambda: e.desktop.settings(e.win),
        )
        self.add(
            "close",
            tr("Close episode and release lock") if e.s.unit else tr("Close work"),
            "<Control>w",
            self.home,
        )
        self.add(
            "quit",
            tr("Quit"),
            "<Control>q",
            lambda: [w.close() for w in e.desktop.get_windows()],
        )

    def add(self, name, caption, shortcut, fn):
        action = Gio.SimpleAction.new(name, None)
        action.connect("activate", lambda *_: self.e.guard(fn))
        self.e.win.add_action(action)
        self.menu.append(caption, "win." + name)
        if shortcut:
            self.e.desktop.set_accels_for_action("win." + name, [shortcut])

    def roles(self):
        return [
            (
                tr("{track_id} · {language} role").format(
                    track_id=t["track_id"], language=t["language"]
                ),
                "other",
            )
            for t in self.e.s.state["tracks"]
        ]

    def new_project(self):
        if self.e.committing:
            raise ValueError(tr("Try again after saving finishes"))
        e = self.e
        if not e.s.media:
            raise ValueError(tr("Attach the reference video from the File menu first"))
        choose(e.win, tr("Choose workspace.toml for registration"), self.create_form)

    def create_form(self, registry):
        from .projects import create

        e = self.e

        def submit(pid, title, episode, edition, src, dst, *roles):
            e.changed = True
            e.flush()
            unit = create(e.s, registry, pid, title, episode, edition, src, dst, roles)
            e.desktop.open_unit(unit)

        return form(
            e.win,
            tr("New project · transcript / translation:t0 / other"),
            [
                (tr("Project ID"), ""),
                (tr("Title"), e.s.media.stem),
                (tr("Episode ID"), "main"),
                (tr("Edition ID"), "original"),
                (tr("Source language"), e.s.state["tracks"][0]["language"]),
                (tr("Target language"), local.subtitle_language()),
                *self.roles(),
            ],
            tr("Register and open"),
            submit,
        )

    def transfer(self, unit):
        if self.e.committing:
            raise ValueError(tr("Try again after saving finishes"))
        e = self.e

        def submit(*roles):
            e.changed = True
            e.flush()
            e.s.promote(unit, roles)
            e.desktop.open_unit(unit)

        return form(
            e.win,
            tr("Move to empty episode · ") + unit.name,
            self.roles(),
            tr("Register and open"),
            submit,
        )

    def remember(self):
        try:
            local.remember(self.e.s)
        except (OSError, ValueError, KeyError) as exc:
            self.e.status.set_text(
                tr("Could not save recent work · ") + diagnostic(exc)
            )

    def interrupted(self):
        e = self.e
        stale = e.s.outdated()
        dialog = Gtk.MessageDialog(
            transient_for=e.win,
            modal=True,
            text=tr("Save interrupted."),
            secondary_text=tr(
                "External changes detected. Keep the draft and reopen to check what was saved."
            )
            if stale
            else tr(
                "Some changes may have been saved. Resume saving or keep the draft. Later edits are kept separately."
            ),
        )
        e.question_close = dialog
        dialog.add_button(tr("Cancel"), Gtk.ResponseType.CANCEL)
        dialog.add_button(tr("Keep draft and close"), Gtk.ResponseType.NO)
        if not stale:
            dialog.add_button(tr("Resume saving"), Gtk.ResponseType.YES)
        dialog.set_default_response(
            Gtk.ResponseType.CANCEL if stale else Gtk.ResponseType.YES
        )

        def respond(win, result):
            win.destroy()
            e.question_close = None
            if result == Gtk.ResponseType.NO:

                def keep():
                    e.capture_ui()
                    e.s.save()
                    e.discarding = True
                    e.win.close()

                e.guard(keep)
            elif not stale and result == Gtk.ResponseType.YES:
                e.guard(lambda: self.save(after=e.win.close))
            else:
                e.return_home = False

        dialog.connect("response", respond)
        dialog.present()

    def ask_close(self):
        e = self.e
        if e.s.saving:
            return self.interrupted()
        stale = e.s.unit and (e.external_change or e.s.outdated())
        unfinished = e.s.unfinished()
        dialog = Gtk.MessageDialog(
            transient_for=e.win,
            modal=True,
            text=tr("Version changed externally.") if stale else tr("Save changes?"),
            secondary_text=(
                tr(
                    "Unregistered comments, review drafts and unfinished replies are not shared. Keeping them reserves the episode for recovery until reopened."
                )
                if unfinished and not stale
                else str(e.s.path or e.s.unit or e.s.original or tr("New work"))
            ),
        )
        e.question_close = dialog
        dialog.add_buttons(
            tr("Cancel"),
            Gtk.ResponseType.CANCEL,
            tr("Keep a copy and close")
            if stale
            else tr("Discard unsaved input")
            if e.s.unit
            else tr("Don't save"),
            Gtk.ResponseType.NO,
            tr("Keep a copy and open latest")
            if stale
            else tr("Save and keep input")
            if unfinished
            else tr("Save and release lock")
            if e.s.unit
            else tr("Save"),
            Gtk.ResponseType.YES,
        )
        if stale:
            dialog.add_button(tr("Discard current draft"), Gtk.ResponseType.REJECT)
        dialog.set_default_response(Gtk.ResponseType.YES)

        def finish():
            e.discarding = True
            e.win.close()

        def respond(win, result):
            win.destroy()
            e.question_close = None
            if stale and result == Gtk.ResponseType.REJECT:
                e.guard(lambda: (e.s.discard(explicit=True), finish()))
            elif stale and result == Gtk.ResponseType.YES:
                e.guard(lambda: (e.protect_changes(), e.reopen(compare=True)))
            elif result == Gtk.ResponseType.NO:
                if stale or e.s.outdated():
                    e.guard(lambda: (e.protect_changes(), finish()))
                else:
                    e.guard(lambda: (e.s.discard(explicit=True), finish()))
            elif result == Gtk.ResponseType.YES:
                e.guard(lambda: self.save(after=finish))
            else:
                e.return_home = False

        dialog.connect("response", respond)
        dialog.present()

    def bookmark(self):
        e = self.e
        marks = e.ui.setdefault("bookmarks", [])
        if e.at in marks:
            marks.remove(e.at)
        else:
            marks.append(e.at)
            marks.sort()
        e.changed = True
        e.status.set_text(tr("Bookmarks · {count}").format(count=len(marks)))

    def next_mark(self):
        e = self.e
        marks = e.ui.get("bookmarks", [])
        if marks:
            e.seek(next((m for m in marks if m > e.at), marks[0]))

    def save(self, as_new=False, after=None):
        e = self.e
        s = e.s
        if s.unit:
            e.commit(after=after)
            return
        if e.committing:
            if as_new:
                raise ValueError(tr("Wait for saving to finish before using Save as"))
            e.repeat_save = True
            return
        e.capture_ui()
        if not e.background_save():
            e.changed = True
            e.flush()

        def write(path, expected=None):
            if e.background_save():
                return e.save_async(after, path, expected)
            s.write(path, expected)
            self.confirmed = path
            self.remember()
            e.status.set_text(tr("Saved · ") + str(path))
            e.win.set_title(path.name + " — Kerkizo")
            if after:
                after()

        if s.doc_version == 1 and ("presentation" in s.state or s.state["links"]):
            as_new = True
        if not as_new and s.path:
            write(s.path, s.expected)
        elif not as_new and s.original and s.simple():
            if getattr(self, "confirmed", None) == s.original:
                write(s.original, s.expected)
            else:
                form(
                    e.win,
                    tr("Overwrite original SRT · ") + s.original.name,
                    [],
                    tr("Save to original"),
                    lambda: write(s.original, s.expected),
                )
        else:
            choose(
                e.win,
                tr("Save work (.subwork or one .srt)"),
                lambda path: e.guard(lambda: write(path)),
                tr("Work.subwork"),
            )

    def home(self):
        self.e.return_home = True
        self.e.win.close()

    def export_all(self, folder):
        from ..formats import export

        if self.e.pending or any(folder.iterdir()):
            raise ValueError(tr("Apply text and choose an empty folder"))
        for i, t in enumerate(self.e.s.state["tracks"]):
            export(t, folder / f"track-{i + 1}.srt", editor_turn=self.e.s.turn)
        if p := self.e.s.state.get("presentation"):
            from ..profile_io import export as output

            for fmt in ("ass", "srt"):
                output(
                    self.e.s.state,
                    p["profile_id"],
                    fmt,
                    folder / ("output." + fmt),
                    self.e.s.turn,
                    unit=self.e.s.unit,
                )
        self.e.status.set_text(str(folder))

    def proposals(self):
        from .proposals import Proposals

        return Proposals(self.e)

    def compare_tracks(self):
        from .compare import Compare

        return Compare(self.e)

    def register_track(self, path=None):
        from .add_track import Register

        return Register(self.e, path)

    def ask_track(self, path, replace=False):
        form(
            self.e.win,
            tr("Replace track") if replace else tr("Add track"),
            [(tr("Language code"), self.e.current()["language"])],
            tr("Replace") if replace else tr("Add"),
            lambda lang: self.track(path, lang, replace),
        )

    def track(self, path, lang, replace=False):
        if self.e.committing:
            raise ValueError(tr("Try again after saving finishes"))
        e = self.e
        s = e.s
        if s.unit or e.pending or not lang:
            raise ValueError(
                tr("Apply the text and specify a language in standalone mode")
            )
        if replace and ("presentation" in s.state or s.state["links"]):
            raise ValueError(tr("Import linked work as a new track"))
        if replace and (s.notes or string(e.note)):
            raise ValueError(tr("Import tracks with notes as new tracks"))
        tracks = s.state["tracks"]
        index = e.track.get_active() if replace else len(tracks)
        tid = f"t{index}"
        while not replace and any(v["track_id"] == tid for v in tracks):
            tid += "x"
        t = import_srt(path.read_bytes() if path else b"", tid, lang, "other")
        times(t, s.limit)
        if replace:
            tracks[index] = t
            # Consent to update the original SRT belonged to the old track.
            if s.original:
                s.original = s.expected = self.confirmed = None
        else:
            tracks.append(t)
        # Do not refresh an intermediate, unselected track on replacement.
        with e.track.handler_block(e.track_handler):
            if replace:
                e.track.remove(index)
            e.track.insert_text(index, lang + " · " + t["track_id"])
            e.track.set_active(index)
        e.lasttrack = index
        e.selection = []
        s.undo.clear()
        s.redo.clear()
        e.refresh()
        e.changed = True
        e.flush()

    def ask_media(self, path):
        form(
            self.e.win,
            tr("Attach video"),
            [(tr("Audio index (from 0)"), 0)],
            tr("Link"),
            lambda audio: self.connect_media(path.resolve(), int(audio)),
        )

    def connect_media(self, path, audio):
        e = self.e
        key = stamp(path)

        def ready(result):
            if e.closed:
                return
            if stamp(path) != key:
                raise ValueError(tr("Media changed. Relink it."))
            self.media(path, audio, result)

        return prepare(
            e.desktop,
            lambda: session.probe(path, audio, reconnect=True),
            ready,
            e.status.set_text,
            e.win,
        )

    def media(self, path, audio, verified=None):
        if self.e.committing:
            raise ValueError(tr("Try again after saving finishes"))
        e = self.e
        s = e.s
        if s.unit or e.pending:
            raise ValueError(tr("Apply the text in standalone mode first"))
        path = path.resolve()
        limit, fingerprint = (
            verified
            if verified is not None
            else session.probe(path, audio, reconnect=True)
        )
        for t in s.state["tracks"]:
            times(t, limit)
        if (s.notes or string(e.note) or e.anchor) and s.base["media_sha256"] not in (
            None,
            fingerprint,
        ):
            raise ValueError(
                tr("Video with notes can only be relinked to the same edition")
            )
        player = Player(path)
        if e.player:
            e.unloop()
            e.player.close()
        e.player = player
        s.missing = None
        s.media, s.audio, s.limit = path, audio, limit
        e.reset_startup()
        s.base["media_sha256"] = s.state["media_sha256"] = fingerprint
        s.undo.clear()
        s.redo.clear()
        e.at = min(e.at, limit)
        e.start = 0
        e.cached_specs.clear()
        e.pic.set_visible(True)
        e.video.set_visible(True)
        e.watch_mode.set_visible(True)
        e.playbar.set_visible(True)
        from .app import stamp

        e.duration.set_text(stamp(limit))
        e.seekbar.set_range(0, limit)
        e.refresh()
        e.analyze()

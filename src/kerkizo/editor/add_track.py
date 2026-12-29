"""Modal preview of one append-only translation registration."""

from gi.repository import GLib, Gtk

from ..formats import base, encode, import_srt, require
from ..i18n import tr
from ..registration import build, clone, visibility
from ..store import load, project, stamp
from . import local
from .comments import track_label
from .desktop import prepare
from .diagnostics import describe as diagnostic
from .widgets import button, combo, entry, label, row


def ready(e):
    require(not e.blind, tr("Reveal candidates first."))
    require(
        e.s.unit and not e.closed and not e.external_change,
        tr("Reopen the latest project."),
    )
    require(not e.committing and not e.s.saving, tr("Retry when saving finishes."))
    require(
        not e.preedit and not e.pending and not e.cue_dialog and not e.s.dirty(),
        tr(
            "Check current edits and comments and press Ctrl+S. Unfinished notes are kept."
        ),
    )


class TrackSelector(Gtk.ComboBoxText):
    """Widgets display active rows. Session indices always refer to all tracks."""

    def __init__(self, parent, tracks, selected):
        super().__init__()
        self.reload(tracks, selected)
        parent.append(self)

    def reload(self, tracks, selected):
        self.remove_all()
        self.keys = [(t["track_id"], bool(t.get("archived"))) for t in tracks]
        self.indices = [i for i, t in enumerate(tracks) if not t.get("archived")]
        self.indices.sort(key=lambda i: tracks[i]["role"] in ("candidate", "reference"))
        for i in self.indices:
            self.append_text(track_label(tracks[i]))
        self.set_active(selected if selected in self.indices else self.indices[0])

    def get_active(self):
        n = super().get_active()
        return self.indices[n] if n >= 0 else -1

    def set_active(self, i):
        if i in self.indices:
            super().set_active(self.indices.index(i))


ROLES = ("translation", "transcript", "candidate", "reference", "other")
CAPTIONS = (
    tr("Translation draft"),
    tr("Transcript draft"),
    tr("Comparison candidate"),
    tr("Reference"),
    tr("Other draft"),
)
KINDS = ("speech", "lyrics", "signs", "other")


class Register:
    def __init__(self, e, path=None):
        ready(e)
        self.e = e
        self.path = path
        self.active = [t for t in e.s.base["tracks"] if not t.get("archived")]
        self.hidden = [t for t in e.s.base["tracks"] if t.get("archived")]
        self.sources = [t for t in self.active if t["role"] == "transcript"]
        win = self.win = Gtk.Window(
            title=tr("Manage tracks"),
            transient_for=e.win,
            modal=True,
            default_width=490,
        )
        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=13,
            margin_top=22,
            margin_bottom=22,
            margin_start=24,
            margin_end=24,
        )
        win.set_child(box)
        label(
            box, tr("Import SRT") if path else tr("Add and manage tracks")
        ).add_css_class("title-3")
        if path:
            label(box, path.name).set_tooltip_text(str(path))
        self.edit = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.append(self.edit)
        used = {t["track_id"] for t in e.s.base["tracks"]}
        lang = local.subtitle_language()
        if lang in used:
            lang = ""

        def field(caption):
            group = row(self.edit)
            label(group, caption)
            return group

        self.mode = combo(
            field(tr("Action")),
            [tr("Import SRT")]
            if path
            else [
                tr("Add empty track"),
                tr("Duplicate track"),
                tr("Archive"),
                tr("Restore"),
            ],
        )
        self.original = combo(
            field(tr("Target")),
            [track_label(t) for t in self.active],
            self.active.index(e.current()),
        )
        self.restore = combo(
            field(tr("Archive folder")), [track_label(t) for t in self.hidden]
        )
        self.role = combo(field(tr("Purpose")), CAPTIONS, 0 if self.sources else 1)
        self.title = entry(field(tr("Display name (optional)")), "", 22)
        self.kind = combo(
            field(tr("Content")),
            [tr("Dialogue"), tr("Lyrics"), tr("On-screen text"), tr("Other")],
        )
        self.lang = entry(field(tr("Language code")), lang, 22)
        self.tid = entry(field(tr("New track ID")), lang, 22)
        self.tid.set_tooltip_text(
            tr("Use a unique ID with letters, numbers, hyphens and underscores.")
        )
        self.source = combo(
            field(tr("Base transcript")),
            [f"{track_label(t)} ({t['track_id']})" for t in self.sources],
        )
        self.reason = entry(field(tr("Registration reason")), tr("Register track"), 22)
        self.message = Gtk.Label(wrap=True, xalign=0, max_width_chars=50)
        box.append(self.message)
        self.message.set_text(
            tr(
                "Role is translation. Keep existing cues and review source alignment separately."
            )
        )
        bar = row(box)
        self.cancel = button(bar, tr("Cancel"), win.destroy, tip="cancel")
        self.back = button(bar, tr("Edit"), self.reset, tip="revise")
        self.back.set_visible(False)
        spacer = Gtk.Box(hexpand=True)
        bar.append(spacer)
        self.accept = button(bar, tr("Review registration"), self.submit)
        self.accept.add_css_class("suggested-action")
        self.patch = None
        for w in (self.mode, self.role, self.original):
            w.connect("changed", self.configure)
        self.configure()
        win.present()

    def configure(self, *_):
        mode = self.mode.get_active()
        for w in (self.kind, self.lang, self.tid, self.role, self.reason, self.title):
            w.get_parent().set_visible(mode < 2)
        self.source.get_parent().set_visible(mode < 2 and self.role.get_active() == 0)
        self.original.get_parent().set_visible(mode in (1, 2))
        self.restore.get_parent().set_visible(mode == 3)
        self.lang.set_sensitive(mode != 1)
        if mode == 1:
            src = self.active[self.original.get_active()]
            self.lang.set_text(src["language"])
            self.kind.set_active(KINDS.index(src.get("content", "speech")))
        self.message.set_text(
            tr("No archived items.")
            if mode == 3 and not self.hidden
            else tr("Archiving keeps review history and locks.")
            if mode >= 2
            else tr("Keep existing cues and review source alignment separately.")
        )
        self.accept.set_sensitive(mode != 3 or bool(self.hidden))
        self.accept.set_label(tr("Review edits"))

    def reset(self):
        self.patch = None
        self.edit.set_visible(True)
        self.back.set_visible(False)
        self.configure()
        self.accept.set_label(tr("Review registration"))

    def submit(self):
        try:
            ready(self.e)
            if self.patch:
                if self.path:
                    require(
                        stamp(self.path) == self.input_key,
                        tr("SRT changed. Edit and check again."),
                    )
                self.e.save_async(track_patch=self.patch)
                self.win.set_deletable(False)
                self.win.get_child().set_sensitive(False)
                self.message.set_text(tr("Registering translation track…"))
                GLib.timeout_add(40, self.finished)
                return
            mode = self.mode.get_active()
            role = ROLES[self.role.get_active()]
            source = None
            if mode < 2 and role == "translation":
                require(self.sources, tr("No base transcript. Add a transcript first."))
                source = self.sources[self.source.get_active()]["track_id"]
            original = (
                self.active[self.original.get_active()]
                if mode in (1, 2)
                else self.hidden[self.restore.get_active()]
                if mode == 3
                else None
            )
            title = self.title.get_text().strip()
            content = KINDS[self.kind.get_active()]
            tid, lang, reason = [
                w.get_text().strip() for w in (self.tid, self.lang, self.reason)
            ]
            require(
                mode >= 2 or (tid and lang and reason),
                tr("Enter track ID, language code and reason."),
            )
            require(
                mode >= 2 or all(t["track_id"] != tid for t in self.e.s.base["tracks"]),
                tr("Track ID already registered."),
            )
            u = self.e.s.unit
            expected = self.e.s.base
            path = self.path

            def preview():
                key = stamp(path) if path else None
                snap, raw = load(u, expected["revision_id"])
                require(snap == expected, tr("Base version changed"))
                ref = base(snap, raw)
                if mode >= 2:
                    patch = visibility(
                        snap,
                        ref,
                        original["track_id"],
                        "archive" if mode == 2 else "restore",
                        editor=True,
                    )
                else:
                    t = import_srt(
                        path.read_bytes() if path else b"", tid, lang, role, source
                    )
                    require(not path or stamp(path) == key, tr("SRT changed."))
                    t["content"] = content
                    if title:
                        t["label"] = title
                    if mode == 1:
                        t = clone(t, original)
                    patch = build(snap["identity"], ref, t, [], reason, editor=True)
                    if mode == 1:
                        patch["clone_from"] = original["track_id"]
                result = project("editor-preview", u, encode(patch))
                count = sum(r["track_id"] == tid for r in result["snapshot"]["pending"])
                return patch, key, count

            prepare(
                self.e.desktop, preview, self.confirm, self.message.set_text, self.win
            )
        except Exception as exc:
            self.message.set_text(diagnostic(exc))

    def confirm(self, result):
        self.patch, self.input_key, count = result
        if "visibility" in self.patch:
            verb = (
                tr("Archive")
                if self.patch["operation"] == "archive_track"
                else tr("Restore")
            )
            self.message.set_text(
                tr("Track {visibility} · {verb}. Keep history and locks.").format(
                    visibility=self.patch["visibility"], verb=verb
                )
            )
            self.edit.set_visible(False)
            self.back.set_visible(True)
            self.accept.set_label(tr("{action} and save").format(action=verb))
            return
        t = self.patch["registration"]
        self.message.set_text(
            tr(
                "{value} · {language} ({track_id}) / Base · {value4}\nCues {count} · New pending items {count6} · No automatic alignment\nReason · {reason}\nRegistration saves a new project version."
            ).format(
                value=CAPTIONS[ROLES.index(t["role"])],
                language=t["language"],
                track_id=t["track_id"],
                value4=t.get("source_track_id", tr("None")),
                count=len(t["cues"]),
                count6=count,
                reason=self.patch["issues"][0]["reason"],
            )
        )
        self.edit.set_visible(False)
        self.back.set_visible(True)
        self.accept.set_label(tr("Register and save"))

    def finished(self):
        if self.e.committing:
            return True
        self.win.destroy()
        if self.e.s.base["revision_id"] == self.patch["next_revision_id"]:
            self.e.status.set_text(
                tr("Track registered · ")
                + (
                    self.patch.get("visibility")
                    or self.patch["registration"]["track_id"]
                )
            )
        return False

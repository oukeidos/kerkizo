"""Read the same groups as CLI while keeping an editor snapshot pinned."""

from gi.repository import Gtk

from ..alignment import differences, groups
from ..formats import bounds, displayed_line, require, text, tracks
from ..i18n import tr
from .add_track import ready
from .comments import track_label
from .desktop import prepare
from .diagnostics import describe as diagnostic
from .widgets import button, combo, label, row, scroll, stamp

TYPES = dict(
    text=tr("Text"),
    timing=tr("Display and speech"),
    display=tr("Display only"),
    speaker=tr("Speaker"),
    breaks=tr("Line breaks"),
    format=tr("Dialogue format (same display)"),
    structure=tr("Structure"),
    unmatched=tr("One side only"),
    ambiguous=tr("Check mapping"),
)


def panel(parent, title):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, hexpand=True)
    parent.append(box)
    label(box, title).add_css_class("heading")
    content = Gtk.Label(
        wrap=True, selectable=True, xalign=0, yalign=0, max_width_chars=38
    )
    scroll(box, content, 115).set_vexpand(True)
    return content


def speech_label(c):
    if "speech" not in c:
        return ""
    t = c["speech"]
    return tr("Speech {value} – {value2}\n").format(
        value=stamp(t["start_ms"]), value2=stamp(t["end_ms"])
    )


def lines(cues):
    return "\n\n".join(
        f"{stamp(bounds(c)[0])} – {stamp(bounds(c)[1])}\n"
        + speech_label(c)
        + "\n".join(
            (v.get("speaker_id", "") + "  " if v.get("speaker_id") else "")
            + displayed_line(c, v)
            for v in c["lines"]
        )
        for c in cues
    ) or tr("No cue")


class Compare:
    def __init__(self, e):
        ready(e)
        self.e = e
        self.snapshot = e.s.base
        self.left = e.current()["track_id"]
        self.tracks = tracks(self.snapshot)
        self.others = [
            k
            for k, t in self.tracks.items()
            if k != self.left and not t.get("archived")
        ]
        lang = self.tracks[self.left]["language"]
        self.others.sort(
            key=lambda k: (
                self.tracks[k]["language"] != lang,
                self.tracks[k]["role"] not in ("candidate", "reference"),
            )
        )
        require(self.others, tr("Add another track to compare first."))
        self.rows = []
        self.pos = 0
        self.win = Gtk.Window(
            title=tr("Compare tracks"),
            modal=True,
            transient_for=e.win,
            default_width=790,
            default_height=460,
        )
        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=12,
            margin_start=22,
            margin_end=22,
            margin_top=18,
            margin_bottom=18,
        )
        self.win.set_child(box)
        top = row(box)
        label(top, tr("Working copy   ") + track_label(e.current())).add_css_class(
            "title-3"
        )
        self.other = combo(top, [track_label(self.tracks[k]) for k in self.others])
        self.visit = button(
            top, tr("Go to comparison track"), lambda: e.guard(self.visit_track)
        )
        self.go = button(top, tr("Find differences"), self.load)
        self.status = label(box, tr("Choose a candidate and select Find differences."))
        columns = row(box)
        columns.set_homogeneous(True)
        columns.set_spacing(18)
        self.before = panel(columns, tr("Current cue"))
        self.after = panel(columns, tr("Comparison cue"))
        self.origin = Gtk.Label(
            xalign=0, wrap=True, max_width_chars=75, selectable=True
        )
        box.append(self.origin)
        nav = row(box)
        self.prev = button(nav, tr("← Previous"), lambda: self.show(self.pos - 1))
        self.next = button(nav, tr("Next →"), lambda: self.show(self.pos + 1))
        self.listen = button(nav, tr("Play once"), lambda: self.play(False))
        self.repeat = button(nav, tr("Listen on loop"), lambda: self.play(True))
        button(nav, tr("Stop"), self.stop)
        self.consent = Gtk.CheckButton()
        box.append(self.consent)
        self.drop = Gtk.CheckButton(
            label=tr("Remove existing speech timing and use the comparison cue timing.")
        )
        box.append(self.drop)
        self.bar = row(box)
        self.fields = {}
        for k in ("text", "display", "timing", "speaker", "breaks", "structure"):
            w = Gtk.CheckButton(label=TYPES[k], active=k == "text")
            self.bar.append(w)
            self.fields[k] = w
        self.fields["structure"].connect("toggled", self.structure)
        self.review = button(self.bar, tr("Preview adoption"), self.preview)
        self.confirm = None
        self.other.connect("changed", lambda *_: self.clear())
        for key, w in self.fields.items():
            w.connect("toggled", self.select_field, key)
        self.clear()
        self.win.connect("close-request", lambda *_: self.stop())
        self.win.present()

    def select_field(self, w, key):
        if w.get_active() and key in ("display", "timing"):
            self.fields["display" if key == "timing" else "timing"].set_active(False)
        self.consent.set_active(False)
        self.reset_drop()

    def reset_drop(self):
        from ..adoption import drops_speech

        self.drop.set_active(False)
        visible = False
        if self.rows:
            g = self.rows[self.pos]
            fields = [
                k for k, w in self.fields.items() if w.get_active() and w.is_sensitive()
            ]
            visible = drops_speech(g["left"], g["right"], fields)
        self.drop.set_visible(visible)

    def structure(self, w):
        for k, part in self.fields.items():
            if k != "structure":
                part.set_sensitive(not w.get_active())

    def preview(self):
        from ..adoption import lost_links
        from ..adoption import prepare as adopt
        from ..formats import base, names
        from ..store import load

        self.stop()
        g = self.rows[self.pos]
        a, b = names(g["left"]), names(g["right"])
        fields = [
            k for k, w in self.fields.items() if w.get_active() and w.is_sensitive()
        ]
        if not b or not fields:
            self.status.set_text(tr("Select a property and a comparison cue."))
            return
        spec = dict(
            target=self.left,
            source=self.right,
            target_ids=a,
            source_ids=b,
            fields=fields,
            reason=tr("Adopt selected properties from the comparison"),
        )
        from ..adoption import needs_consent

        if needs_consent(self.tracks[self.left], self.tracks[self.right], fields):
            if not self.consent.get_active():
                self.status.set_text(
                    tr(
                        "The working copy will include another language. Confirm before previewing."
                    )
                )
                return
            spec["allow_cross_language"] = True
        if self.drop.get_visible():
            if not self.drop.get_active():
                self.status.set_text(
                    tr("Allow speech time removal or choose Display only.")
                )
                return
            spec["allow_drop_speech"] = True
        if "structure" in fields:
            if len(a) > 1 and len(b) > 1:
                self.status.set_text(
                    tr(
                        "For many-to-many structures specify each parent and mapping in adopt."
                    )
                )
                return
            spec.update(
                parents={k: a for k in b},
                remove_links=lost_links(self.snapshot, set(a)),
            )
        elif len(a) != 1 or len(b) != 1:
            self.status.set_text(
                tr(
                    "Different segmentation. Choose Structure or specify individual mappings."
                )
            )
            return
        u = self.e.s.unit

        def plan():
            pinned, raw = load(u, self.snapshot["revision_id"])
            require(pinned == self.snapshot, tr("Base version changed"))
            return adopt(u, dict(spec, base=base(pinned, raw)), editor=True)

        def done(result):
            patch, view = result
            edit = patch["edits"][0]
            self.confirm = Confirm(
                self, patch, lines(g["left"]), lines(edit["put"]), view
            )

        prepare(self.e.desktop, plan, done, self.status.set_text, self.win)

    def clear(self):
        a = self.tracks[self.left]["language"]
        b = self.tracks[self.others[self.other.get_active()]]["language"]
        self.consent.set_visible(a != b)
        self.consent.set_label(
            tr(
                "Allow text from another language · {b} → {a} (not needed for timing only)"
            ).format(b=b, a=a)
        )
        self.fields["structure"].set_active(False)
        for k, w in self.fields.items():
            w.set_active(k == ("display" if a != b else "text"))
        self.rows = []
        self.show(0)
        self.status.set_text(
            tr("Choose a comparison track and select Find differences.")
        )

    def visit_track(self):
        ready(self.e)
        tid = self.others[self.other.get_active()]
        i = next(
            i for i, t in enumerate(self.e.s.state["tracks"]) if t["track_id"] == tid
        )
        group = self.rows[self.pos] if self.rows and self.right == tid else None
        self.stop()
        self.win.close()
        self.e.track.set_active(i)
        self.e.show_tab("cues")
        if group and group["right"]:
            cue = group["right"][0]
            self.e.selection = [cue["cue_id"]]
            self.e.refresh()
            self.e.reveal_cue(cue)
            self.e.seek(bounds(cue)[0])

    def load(self):
        self.right = self.others[self.other.get_active()]

        def compute():
            return [
                dict(g, kinds=kinds)
                for g in groups(self.snapshot, self.left, self.right)
                if (kinds := differences(g))
            ]

        def done(rows):
            self.rows = rows
            self.show(0)

        prepare(self.e.desktop, compute, done, self.status.set_text, self.win)

    def show(self, pos):
        self.consent.set_active(False)
        self.pos = pos
        self.prev.set_sensitive(pos > 0)
        self.next.set_sensitive(pos + 1 < len(self.rows))
        for w in (self.listen, self.repeat):
            w.set_sensitive(bool(self.rows and self.e.player))
        self.bar.set_sensitive(bool(self.rows))
        self.reset_drop()
        if not self.rows:
            self.before.set_text("")
            self.after.set_text("")
            self.origin.set_text("")
            self.status.set_text(tr("No differences to display."))
            return
        g = self.rows[pos]
        self.status.set_text(
            f"{pos + 1} / {len(self.rows)}   ·   "
            + ", ".join(TYPES[k] for k in g["kinds"])
        )
        self.before.set_text(lines(g["left"]))
        self.after.set_text(lines(g["right"]))
        src = self.tracks[self.left].get("source_track_id")
        self.origin.set_text(
            (
                tr("Reference transcript   ")
                + " / ".join(
                    text(c)
                    for c in self.tracks[src]["cues"]
                    if bounds(c)[0] < g["end_ms"] and bounds(c)[1] > g["start_ms"]
                )
            )
            if src
            else ""
        )
        self.e.seek(g["start_ms"])

    def play(self, loop):
        g = self.rows[self.pos]
        self.e.guard(lambda: self.e.play_region(g["start_ms"], g["end_ms"], loop))

    def stop(self):
        if self.e.player and self.e.ready:
            self.e.unloop()
            self.e.player.cmd("set", "pause", "yes")


class Confirm:
    def __init__(self, owner, patch, before, after, view):
        self.owner = owner
        self.patch = patch
        self.win = Gtk.Window(
            title=tr("Confirm changes"),
            modal=True,
            transient_for=owner.win,
            default_width=680,
            default_height=340,
        )
        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=14,
            margin_top=20,
            margin_start=20,
            margin_bottom=20,
            margin_end=20,
        )
        self.win.set_child(box)
        body = row(box)
        body.set_homogeneous(True)
        panel(body, tr("Current")).set_text(before)
        self.after = panel(body, tr("After saving"))
        self.after.set_text(after)
        links = patch["link_changes"]["remove"]
        self.note = label(
            box,
            tr(
                "Links removed {count} · Unresolved after changes {count2} · Warnings {count3}"
            ).format(
                count=len(links),
                count2=len(view["qa"]["pending"]),
                count3=len(view["qa"]["warnings"]),
            ),
        )
        self.note.set_wrap(True)
        self.note.set_ellipsize(0)
        if links:
            lost = Gtk.Label(
                label="\n".join(
                    ", ".join(k["source_ids"]) + " → " + ", ".join(k["target_ids"])
                    for k in links
                ),
                selectable=True,
                xalign=0,
            )
            scroll(box, lost, 54)
        bar = row(box)
        self.cancel = button(bar, tr("Cancel"), self.win.destroy, tip="cancel")
        self.accept = button(bar, tr("Apply and save"), self.apply)
        self.accept.add_css_class("suggested-action")
        self.win.present()

    def apply(self):
        from gi.repository import GLib

        e = self.owner.e
        try:
            ready(e)
            if hasattr(self.owner, "recheck"):
                self.owner.recheck()
            e.save_async(track_patch=self.patch)
        except Exception as exc:
            self.note.set_text(diagnostic(exc))
            return
        self.win.get_child().set_sensitive(False)
        self.win.set_deletable(False)

        def finish():
            if e.committing:
                return True
            if e.s.base["revision_id"] == self.patch["next_revision_id"]:
                self.win.destroy()
                self.owner.win.destroy()
                e.selection = []
                e.refresh()
                e.status.set_text(tr("Selected changes saved."))
            else:
                self.win.set_deletable(True)
                self.win.get_child().set_sensitive(True)
                self.note.set_text(e.status.get_text())
            return False

        GLib.timeout_add(50, finish)

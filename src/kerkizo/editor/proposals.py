"""Review detached offers through the same locked planner as CLI."""

from gi.repository import Gtk

from ..formats import encode, require, text, tracks
from ..i18n import tr
from ..store import project
from .add_track import ready
from .compare import Confirm, lines, panel
from .desktop import prepare
from .widgets import button, combo, entry, label, row, scroll, string

STATES = dict(
    new=tr("New proposal"),
    hold=tr("On hold"),
    partial=tr("Partly applied"),
    reject=tr("Reject"),
    accept=tr("Accept"),
    correct=tr("Correct"),
    structure=tr("Accept structure"),
)
REASONS = dict(
    clean=tr("Independent change"),
    same=tr("Already applied"),
    human=tr("Edited manually"),
    conflict=tr("Same property edited differently"),
    locked=tr("Unlock required"),
    missing=tr("Deleted or split"),
    archived=tr("Archived track"),
    structure=tr("Review structure and all mappings"),
    lineage_conflict=tr("Resubmit after structural changes"),
    line_size_conflict=tr(
        "Per-line sizes set. Check line breaks and layout together in the editor."
    ),
    link_conflict=tr("Resubmit after mapping changes"),
)
FIELDS = dict(text=tr("Text"), timing=tr("Time"), structure=tr("Structure"))
ACTIONS = dict(
    partial=tr("This item only"),
    accept=tr("Accept remaining"),
    correct=tr("Correct manually"),
    hold=tr("On hold"),
    reject=tr("Reject remaining"),
)


def show_value(value):
    if not value:
        return tr("No current cue")
    if "tracks" in value:
        return (
            "\n".join(t["track_id"] + "\n" + lines(t["cues"]) for t in value["tracks"])
            + tr("\nMappings {count}\n").format(count=len(value["links"]))
            + "\n".join(
                ", ".join(x["source_ids"]) + " → " + ", ".join(x["target_ids"])
                for x in value["links"]
            )
        )
    return lines([value])


class Proposals:
    def __init__(self, e):
        ready(e)
        self.e = e
        self.u = e.s.unit
        self.detail = self.confirm = None
        self.drafts = {}
        self.win = Gtk.Window(
            title=tr("Review agent proposals"),
            modal=True,
            transient_for=e.win,
            default_width=880,
            default_height=482,
        )
        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=12,
            margin_top=18,
            margin_bottom=18,
            margin_start=22,
            margin_end=22,
        )
        self.win.set_child(box)
        head = row(box)
        self.select = combo(head, [])
        self.select.connect("changed", self.load)
        self.items = combo(head, [])
        self.items.connect("changed", self.show)
        self.status = label(box, tr("Checking received proposals."))
        body = row(box)
        body.set_homogeneous(True)
        self.panes = [
            panel(body, title)
            for title in (tr("Proposal base"), tr("Current"), tr("Proposal"))
        ]
        self.purpose = label(box)
        self.value = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.value.set_tooltip_text(
            tr("Edit this text manually. Keep the original line count and speakers.")
        )
        scroll(box, self.value, 55)
        self.value.get_buffer().connect("changed", self.retain)
        self.reason = entry(box, "", 54)
        self.reason.connect(
            "changed",
            lambda w: (
                self.drafts.update({self.detail["offer_id"]: w.get_text()})
                if self.detail
                else None
            ),
        )
        self.reason.set_placeholder_text(tr("Enter a review reason"))
        bar = row(box)
        self.buttons = {
            k: button(bar, v, lambda a=k: self.preview(a)) for k, v in ACTIONS.items()
        }
        label(
            box,
            tr(
                "All choices take effect only with Apply and save in the confirmation window."
            ),
        )
        self.win.present()
        self.show()
        prepare(
            e.desktop,
            lambda: project("proposals", self.u),
            self.populate,
            self.status.set_text,
            self.win,
        )

    def populate(self, rows):
        self.rows = sorted(
            rows, key=lambda o: o["state"] not in ("new", "hold", "partial")
        )
        for o in self.rows:
            self.select.append_text(
                f"{STATES[o['state']]} · {o['author'][:20]} · {o['offer_id'][:8]}"
            )
        if self.rows:
            self.select.set_active(0)
        else:
            self.status.set_text(
                tr("No proposals. Import one using the CLI offer command.")
            )

    def load(self, *_):
        oid = self.rows[self.select.get_active()]["offer_id"]
        self.detail = None
        self.items.remove_all()
        self.reason.set_text(self.drafts.get(oid, ""))
        self.show()

        def done(d):
            require(
                d["current_base"]["revision_id"] == self.e.s.base["revision_id"],
                tr("Version changed. Reopen it."),
            )
            self.detail = d
            for i, event in enumerate(d["events"]):
                mark = tr("Applied · ") if event["done"] else ""
                self.items.append_text(
                    f"{i + 1} · {mark}{','.join(event['scope'])} · {FIELDS[event['field']]}"
                )
            self.items.set_active(
                next((i for i, v in enumerate(d["events"]) if not v["done"]), 0)
            )

        prepare(
            self.e.desktop,
            lambda: project("proposals", self.u, oid),
            done,
            self.status.set_text,
            self.win,
        )

    def retain(self, *_):
        if self.detail and self.items.get_active() >= 0:
            self.drafts[self.key] = string(self.value)

    def show(self, *_):
        for b in self.buttons.values():
            b.set_sensitive(False)
        self.value.set_sensitive(False)
        if self.detail is None or self.items.get_active() < 0:
            for w in self.panes:
                w.set_text("")
            return
        d = self.detail
        self.event = v = d["events"][self.items.get_active()]
        self.key = (d["offer_id"], v["key"])
        for w, k in zip(self.panes, ("before", "current", "after")):
            w.set_text(show_value(v[k]))
        pending = [x for x in d["events"] if not x["done"]]
        self.status.set_text(
            tr("{value} · Base {value2} · Reason  ").format(
                value=REASONS[v["status"]], value2=d["base"]["revision_id"][:8]
            )
            + d["patch"]["issues"][0]["reason"]
        )
        self.purpose.set_text(
            tr("Proposed {count} · Reviews {count2} ·  ").format(
                count=len(d["events"]), count2=len(d["history"])
            )
            + (
                d["history"][0]["reason"]
                if d["history"]
                else tr("You can manually edit the selected text.")
            )
        )
        self.value.get_buffer().set_text(
            self.drafts.get(self.key, text(v["after"]) if v["field"] == "text" else "")
        )
        if d["state"] not in ("new", "hold", "partial"):
            return

        def available(x):
            return x["status"] in ("clean", "human", "conflict", "same", "structure")

        self.buttons["accept"].set_sensitive(
            all(map(available, pending))
            and not any(x["status"] in ("human", "conflict") for x in pending)
            if len(pending) > 1
            else bool(pending and available(pending[0]))
        )
        self.buttons["partial"].set_sensitive(
            len(pending) > 1 and not v["done"] and available(v)
        )
        correct = (
            v["field"] == "text"
            and not v["done"]
            and v["status"] in ("clean", "human", "conflict")
        )
        self.buttons["correct"].set_sensitive(correct)
        self.value.set_sensitive(correct)
        for k in ("hold", "reject"):
            self.buttons[k].set_sensitive(True)

    def preview(self, action):
        reason = self.reason.get_text().strip()
        if not reason:
            self.status.set_text(tr("Enter a review reason first."))
            return
        d = self.detail
        if action == "accept" and self.event["status"] == "structure":
            action = "structure"
        spec = dict(
            action=action, token=d["token"], offer_id=d["offer_id"], reason=reason
        )
        if action in ("partial", "correct"):
            spec["keys"] = [self.event["key"]]
        if action == "correct":
            spec["text"] = string(self.value)

        def task():
            patch = project("editor-plan", self.u, spec)
            view = project("editor-preview", self.u, encode(patch))
            return patch, view

        def done(pair):
            patch, view = pair
            scope = [
                v
                for v in d["events"]
                if not v["done"] and v["key"] in spec.get("keys", [v["key"]])
            ]

            def summary(s):
                from ..formats import index

                if self.event["field"] == "structure":
                    return show_value(
                        dict(
                            tracks=[tracks(s)[k] for k in d["scope"]], links=s["links"]
                        )
                    )
                by_id = index(s)
                return "\n\n".join(
                    FIELDS[v["field"]] + " · " + show_value(by_id.get(v["cue_id"]))
                    for v in scope
                )

            after = STATES[action] + " · " + reason + "\n" + summary(view["snapshot"])
            from ..intervals import analyze, changes
            from .cue_preview import describe_change

            for delta in changes(analyze(self.e.s.base), analyze(view["snapshot"])):
                if delta.kind == "reduced":
                    after += "\n" + describe_change(delta)
            self.confirm = Confirm(self, patch, summary(self.e.s.base), after, view)

        prepare(self.e.desktop, task, done, self.status.set_text, self.win)

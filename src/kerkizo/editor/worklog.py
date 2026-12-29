"""Read-only handoff overview. Do not infer session boundaries or approvers."""

from collections import Counter
from threading import Thread

from gi.repository import GLib, Gtk

from ..i18n import tr
from ..store import project
from .comments import STATUS, wrapped
from .diagnostics import describe as diagnostic
from .widgets import label, row

OPS = {
    "edit": tr("Subtitle edit"),
    "decision": tr("Decision"),
    "reverse": tr("Revert"),
    "add_track": tr("Add track"),
    "undo_track": tr("Undo addition"),
    "archive_track": tr("Archive"),
    "restore_track": tr("Restore"),
}


def show_worklog(ed, parent):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    box.add_css_class("card")
    parent.append(box)
    status = wrapped(box, tr("Checking recent work…"))
    status.add_css_class("agent-title")
    epoch = ed.mail_epoch
    revision = ed.s.base["revision_id"]
    unit = ed.s.unit

    def active():
        return (
            not ed.closed
            and not ed.blind
            and ed.mail_epoch is epoch
            and ed.s.base["revision_id"] == revision
        )

    def render(data=None, error=None):
        if not active():
            return False
        if error or data["revision"] != revision:
            status.set_text(error or tr("Saved version changed. Reopen to check."))
            return False
        from .journal import show

        ed.btn(row(box), tr("Commit history and review"), lambda: show(ed))
        ed.worklog = data
        ed.note_revision = revision
        ed.note_positions = data["positions"]
        status.set_text(
            tr("Recent work · Unresolved {pending} · On hold {deferred}").format(
                pending=data["pending"], deferred=data["deferred"]
            )
        )
        if data["checkpoint"]:
            wrapped(
                box,
                tr("Handoff base · {checkpoint} ({value})").format(
                    checkpoint=data["checkpoint"], value=data["through"][:8]
                ),
            )
        if data["manual"]:
            wrapped(
                box, tr("Recent user saves · {manual}").format(manual=data["manual"])
            )
        if not data["groups"]:
            wrapped(box, tr("No agent saves recorded yet.")).add_css_class("muted")
            return False

        def group(container, g):
            saves = g["saves"]
            keys = {s["patch_id"] for s in saves}
            notes = [
                n
                for n in ed.s.submitted_notes
                if not n.get("superseded")
                and n.get("closed_by", n.get("patch_id")) in keys
            ]
            counts = Counter(n["decision"] for n in notes)
            wrapped(
                container,
                tr("Agent saves {count} · Latest {value}").format(
                    count=len(saves), value=saves[0]["revision"][:8]
                ),
            ).set_tooltip_text(
                tr(
                    "Consecutive saves by one editor. This may differ from the number of handoffs."
                )
            )
            if g["human_before"]:
                wrapped(
                    container,
                    tr("Previous user saves · {human_before}").format(
                        human_before=g["human_before"]
                    ),
                ).add_css_class("muted")
            if notes:
                summary = "  ·  ".join(f"{STATUS[k]} {v}" for k, v in counts.items())
                wrapped(
                    container,
                    tr("Linked comments {count} · {summary}").format(
                        count=len(notes), summary=summary
                    ),
                )
                ed.btn(
                    row(container), tr("Review results"), lambda: ed.show_batch(keys)
                )
            history = Gtk.Expander(label=tr("Changes by save"))
            records = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            for key, title in [
                ("short", tr("Short duration")),
                ("speed", tr("Reading speed")),
            ]:
                approvals = [
                    s
                    for s in saves
                    if s.get("approval") and s["approval"]["warning"] == key
                ]
                if approvals:
                    exp = Gtk.Expander(
                        label=tr("{title} · Approvals {count}").format(
                            title=title, count=len(approvals)
                        )
                    )
                    details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
                    exp.set_child(details)
                    container.append(exp)
                    for rec in approvals:
                        spec = rec["approval"]
                        wrapped(
                            details,
                            tr(
                                "{track} · {cue_id} · Version {value}\n{reason} · Evidence {evidence}"
                            ).format(
                                track=spec["track"],
                                cue_id=spec["cue_id"],
                                value=rec["revision"][:8],
                                reason=spec["reason"],
                                evidence=spec["evidence"],
                            ),
                        )
            for save in saves:
                if save.get("approval"):
                    continue
                line = row(records)
                name = OPS.get(save["operation"], save["operation"])
                label(line, save["revision"][:8] + "  ·  " + name)
                if save["edits"]:
                    ed.btn(
                        line, tr("View changes"), lambda s=save: ed.compare_result(s)
                    )
                elif save["resolutions"] or save["closed"]:
                    label(
                        line,
                        tr("Resolved {resolutions} · Holds cleared {closed}").format(
                            resolutions=save["resolutions"], closed=save["closed"]
                        ),
                    )
            history.set_child(records)
            if records.get_first_child():
                container.append(history)

        group(box, data["groups"][0])
        if len(data["groups"]) > 1:
            prior = Gtk.Expander(
                label=tr("Earlier work · {value}").format(value=len(data["groups"]) - 1)
            )
            body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            for g in data["groups"][1:]:
                group(body, g)
            prior.set_child(body)
            box.append(prior)
        return False

    def load():
        try:
            data = project("review-log", unit)
        except Exception as exc:
            GLib.idle_add(render, None, diagnostic(exc))
        else:
            GLib.idle_add(render, data)

    def start():
        if active():
            if getattr(ed, "worklog", {}).get("revision") == revision:
                render(ed.worklog)
            else:
                Thread(target=load, daemon=True).start()
        return False

    GLib.idle_add(start)

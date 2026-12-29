"""Show projected changes before using the editor's ordinary guarded save."""

from types import SimpleNamespace

from ..formats import require
from ..i18n import tr
from ..store import project
from . import records
from .add_track import ready
from .compare import Confirm
from .desktop import choose
from .journal import describe
from .widgets import combo, row


def preview(ed, w, spec):
    ready(ed)

    def read():
        return project("editor-restore", ed.s.unit, spec)

    plan = read()
    changes = plan["comparison"]
    require(not changes["tracks"], tr("Check track restoration in the CLI first"))

    def check():
        require(
            read()["approval"] == plan["approval"], tr("Review copy or plan changed")
        )

    owner = SimpleNamespace(e=ed, win=w, recheck=check)

    def summary(side):
        text = [spec["title"]]
        text.extend(
            e["track_id"] + " · " + describe(e[side]) for e in changes["events"]
        )
        if changes["presentation_changed"]:
            text.append(tr("Output settings changed"))
        if side == "after" and plan["notes"]:
            text.append(tr("Copy comments kept separately"))
            text.extend(n["memo"] for n in plan["notes"])
        return "\n\n".join(text)

    return Confirm(owner, plan["patch"], summary("before"), summary("after"), plan)


def controls(ed, w, box, action, state, target, token):
    bar = row(box)
    labels = records.restore_fields()
    fields = combo(bar, list(labels.values()))

    def restore():
        require(state.get("events"), tr("Select a changed item"))
        event = state["events"][state["i"]]
        require(
            len(event["before"]) == len(event["after"]) == 1
            and event["before"][0]["cue_id"] == event["after"][0]["cue_id"],
            tr("Review the whole commit for structural changes"),
        )
        key = event["before"][0]["cue_id"]
        attr = list(labels)[fields.get_active()]
        return preview(
            ed,
            w,
            dict(
                token=token,
                title=records.restore_title(attr),
                source="rev:" + state["start"]["base"]["revision_id"],
                fields={key: [attr]},
            ),
        )

    def accept(path):
        preview(
            ed,
            w,
            dict(token=token, title=tr("Adopt review copy"), branch=str(path)),
        )

    def create(path):
        project("branch", ed.s.unit, (target(), path))
        ed.status.set_text(tr("Review copy saved · ") + str(path))
        w.close()

    action(bar, tr("Previous value"), restore)
    action(
        bar,
        tr("Restore entire result"),
        lambda: preview(
            ed,
            w,
            dict(token=token, title=tr("Restore version"), source=target()),
        ),
    )
    action(
        bar,
        tr("Revert commit"),
        lambda: preview(
            ed,
            w,
            dict(token=token, title=tr("Revert commit"), revert=target()),
        ),
    )
    action(
        bar,
        tr("Review branch"),
        lambda: choose(
            w,
            tr("New review copy"),
            lambda p: ed.guard(lambda: create(p)),
            "review.subwork",
        ),
    )
    action(
        bar,
        tr("Adopt copy"),
        lambda: choose(w, tr("Review copy"), lambda p: ed.guard(lambda: accept(p))),
    )

"""Commit browser. Playback always uses the open timeline, never checks out a file."""

from gi.repository import Gtk

from ..commit_diff import blocks
from ..commits import submissions
from ..formats import bounds, displayed, require
from ..i18n import tr
from ..store import project
from .diagnostics import describe as diagnostic
from .style import style
from .widgets import button, combo, entry, label, put, row, scroll, stamp

LABELS = {
    "text": tr("Dialogue"),
    "timing": tr("Timing"),
    "split": tr("Split event"),
    "merge": tr("Merge event"),
    "structure": tr("Structure"),
    "links": tr("Link"),
    "format": tr("Format"),
    "breaks": tr("Line breaks"),
    "speaker": tr("Speaker"),
    "order": tr("Order"),
    "metadata": tr("Properties"),
    "add": tr("Add"),
    "delete": tr("Delete"),
    "ambiguous": tr("Uncertain match"),
    "unmatched": tr("Unmatched"),
}


def close_commit(s):
    start = s.commit_start
    edited = s.base["revision_id"] != start["base"]["revision_id"]
    reviewed = submissions(s.reviews) != start["responses"]
    if not edited and not reviewed:
        return
    log = project("log", s.unit)
    require(
        log["head"]["base"]["revision_id"] == s.base["revision_id"]
        and log["head"]["responses"] == submissions(s.reviews),
        tr("Saved version changed"),
    )
    name = (
        tr("User edits and review")
        if edited and reviewed
        else tr("User edits")
        if edited
        else tr("User review")
    )
    project(
        "commit",
        s.unit,
        dict(title=name, start=start, token=log["token"]),
        editor_turn=s.turn,
    )
    s.commit_start = log["head"]


def describe(cues):
    return (
        "  /  ".join(
            f"{stamp(l)}–{stamp(r)}  {displayed(c)}"
            for c in cues
            for l, r in [bounds(c)]
        )
        or "—"
    )


def show(ed):
    require(
        not ed.blind and not ed.committing,
        tr("Reveal candidates and finish saving first"),
    )
    s = ed.s
    log = project("log", s.unit)
    require(
        log["head"]["base"]["revision_id"] == s.base["revision_id"],
        tr("Reopen the episode"),
    )
    w = Gtk.Window(
        title=tr("Commit history and review"),
        modal=True,
        transient_for=ed.win,
        destroy_with_parent=True,
        default_width=850,
        default_height=580,
    )
    style(w)
    box = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL,
        spacing=10,
        margin_start=16,
        margin_end=16,
        margin_top=16,
        margin_bottom=16,
    )
    w.set_child(box)
    line = row(box)
    label(line, tr("Saved work · Tags do not affect approval"))
    error = label(box)
    error.set_wrap(True)
    error.set_ellipsize(0)
    error.set_vexpand(False)

    def action(bar, name, fn):
        def run():
            try:
                error.set_text("")
                fn()
            except KeyError:
                error.set_text(
                    tr(
                        "Check the selection and compare again. To revert, select a commit as the result."
                    )
                )
            except Exception as exc:
                error.set_text(diagnostic(exc))

        return button(bar, name, run)

    choices = [
        (
            r["id"],
            (tr("Tag  ") if r["kind"] == "tag" else "")
            + r["title"][:16]
            + "  ·  "
            + r["end"]["base"]["revision_id"][:8],
        )
        for r in log["records"]
    ]
    choices += [("HEAD", tr("Current saved version")), ("ROOT", tr("Initial version"))]
    choices.extend(
        ("rev:" + rid, tr("Version  ") + rid[:8]) for rid in reversed(log["revisions"])
    )
    records = {r["id"]: r for r in log["records"]}
    bar = row(box)
    label(bar, tr("Base"))
    start = combo(bar, [tr("Start of selected commit")] + [v for k, v in choices])
    label(bar, tr("Result"))
    end = combo(bar, [v for k, v in choices])
    line = row(box)
    name = entry(line, "", 26)
    name.set_placeholder_text(tr("New commit or tag name"))
    name.set_hexpand(True)

    def save(kind):
        require(
            not s.dirty() and not s.unfinished(), tr("Press Ctrl+S to save and retry")
        )
        spec = dict(title=name.get_text().strip(), token=log["token"])
        if kind == "commit":
            spec["start"] = (
                choices[start.get_active() - 1][0]
                if start.get_active()
                else s.commit_start
            )
        else:
            spec["end"] = choices[end.get_active()][0]
        project(kind, s.unit, spec, editor_turn=s.turn)
        if kind == "commit":
            s.commit_start = log["head"]
        w.destroy()
        show(ed)

    action(
        line, tr("Commit through current version"), lambda: save("commit")
    ).set_tooltip_text(
        tr("Automatic base starts at opening this episode or the last manual commit.")
    )
    action(line, tr("Tag result"), lambda: save("tag"))
    filters = row(box)
    ids = [""] + [t["track_id"] for t in s.state["tracks"]]
    track = combo(filters, [tr("All tracks")] + ids[1:])
    kind = combo(filters, [tr("All changes"), *LABELS.values()])
    pair = combo(
        filters, [tr("Compare same track")] + [tr("Base version ") + t for t in ids[1:]]
    )
    label(filters, tr("Padding ms"))
    pad = entry(filters, "1000", 5)
    view = Gtk.TextView(
        editable=False,
        wrap_mode=Gtk.WrapMode.WORD_CHAR,
        left_margin=12,
        right_margin=12,
        top_margin=12,
        bottom_margin=12,
        pixels_below_lines=4,
    )
    scroll(box, view, 220).set_vexpand(True)
    controls = row(box)
    position = label(controls)
    state = {}

    def render(i):
        items = state["events"]
        state["i"] = i = max(0, min(i, len(items) - 1))
        position.set_text(
            tr("{value} / {count} · Ranges {count3}").format(
                value=i + 1 if items else 0,
                count=len(items),
                count3=len(state["blocks"]),
            )
        )
        lines = [state["summary"]]
        for n, e in enumerate(items[i : i + 12], i + 1):
            lines.extend(
                [
                    "",
                    f"{n}   {e['track_id']}   ·   "
                    + ", ".join(LABELS.get(k, k) for k in e["kinds"]),
                    tr("Prev    ") + describe(e["before"]),
                    tr("Later    ") + describe(e["after"]),
                ]
            )
        put(view, "\n".join(lines))
        view.scroll_to_iter(view.get_buffer().get_start_iter(), 0, True, 0, 0)

    def compare():
        state.clear()
        target = choices[end.get_active()][0]
        record = records.get(target, {})
        source = (
            choices[start.get_active() - 1][0]
            if start.get_active()
            else ("PARENT" if record.get("kind") == "commit" else "ROOT")
        )
        tid = ids[track.get_active()] or None
        left = ids[pair.get_active()]
        require(
            not left or tid and left != tid,
            tr("Select a base track different from the result track"),
        )
        opts = dict(
            track=tid,
            kind=([None, *LABELS])[kind.get_active()],
            pad=int(pad.get_text()),
            pair=[left, tid] if left else None,
        )
        data = project("compare-commits", s.unit, (source, target, opts))
        require(data["token"] == log["token"], tr("Reopen history"))
        state.update(data)
        state["summary"] = tr(
            "{value} {value2}\n{value3} → {value4} · Saves {count} · Responses {count6} · Track details {count7}"
        ).format(
            value=record.get("title", ""),
            value2=record.get("description", ""),
            value3=data["start"]["base"]["revision_id"][:8],
            value4=data["end"]["base"]["revision_id"][:8],
            count=len(data["decisions"]),
            count6=len(data["responses"]),
            count7=len(data["tracks"]),
        ) + (tr(" · Output settings changed") if data["presentation_changed"] else "")
        render(0)

    def reviews():
        lines = []
        for linked in state["linked_reviews"]:
            item = linked["entry"]
            result = linked["result"]
            lines.extend(
                [
                    tr("Related comment · ") + (linked["prompt"] or tr("Comments")),
                    item.get("memo") or item.get("outcome", ""),
                    tr("Decision · ") + result["reason"],
                    "",
                ]
            )
        for r in state["responses"]:
            lines.append(tr("Review response ") + r["response_id"][:8])
            lines.extend(
                x.get("memo", "") or x.get("outcome", "")
                for x in r["answers"] + r["notes"]
            )
        for d in state["decisions"]:
            lines.append(
                tr("Save {value} · {value2}").format(
                    value=d["patch_id"][:8], value2=d.get("operation", "edit")
                )
            )
            lines.extend(x["reason"] for x in d["issues"])
        put(view, "\n".join(lines) or tr("No related review records"))

    def play(all_spans):
        require(not s.dirty() and not ed.blind, tr("Save before playing"))
        spans = (
            blocks(state["events"][state["i"] :], s.limit, int(pad.get_text()))
            if all_spans
            else blocks(
                state["events"][state["i"] : state["i"] + 1],
                s.limit,
                int(pad.get_text()),
            )
        )
        ed.play_changes(spans)
        w.close()

    from .restore_history import controls as restore_controls

    restore_controls(
        ed, w, box, action, state, lambda: choices[end.get_active()][0], log["token"]
    )
    action(filters, tr("Compare again"), compare)

    def notes():
        keys = {d["patch_id"] for d in state["decisions"]}
        require(
            any(
                n.get("closed_by", n.get("patch_id")) in keys
                and not n.get("superseded")
                for n in s.submitted_notes
            ),
            tr("No linked comments now · See Review and decisions for earlier records"),
        )
        w.close()
        ed.show_batch(keys)

    action(controls, tr("Review and decisions"), reviews)
    action(controls, tr("Related comments"), notes)
    action(controls, tr("Previous"), lambda: render(state["i"] - 1))
    action(controls, tr("Next"), lambda: render(state["i"] + 1))
    action(controls, tr("Play one"), lambda: play(False))
    action(controls, tr("Play all ranges"), lambda: play(True)).set_tooltip_text(
        tr(
            "Play changed ranges in the current editor. See the comparison for older subtitles."
        )
    )
    for widget in (start, end, track, kind, pair, pad):

        def stale(*_):
            state.clear()
            put(view, tr("Criteria changed. Select Compare again."))
            position.set_text("")

        widget.connect("changed", stale)
    compare()
    w.present()
    return w

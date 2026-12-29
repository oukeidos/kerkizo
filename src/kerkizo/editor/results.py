"""Read-only decision comparison. A follow-up always starts as a local draft."""

from gi.repository import Gtk

from ..formats import bounds
from ..i18n import tr
from ..store import project
from . import records
from .comments import STATUS, track_label, wrapped
from .diagnostics import describe as diagnostic
from .style import style
from .targets import capture, validate_target
from .widgets import label, put, row, scroll, stamp, string

KINDS = {
    "split": tr("Before split"),
    "derived": tr("After split"),
    "parent": tr("Before merge"),
    "merge": tr("After merge"),
    "add": tr("Add"),
    "delete": tr("Delete"),
    "text": tr("Dialogue"),
    "format": tr("Format and properties (same display)"),
    "timing": tr("Timing"),
    "order": tr("Order"),
    "metadata": tr("Properties"),
}
PAGE = 40


def describe(cue):
    if not cue:
        return tr("No matching cue")
    start, end = bounds(cue)
    return f"#{cue['number']}   {stamp(start)} – {stamp(end)}\n{cue['text']}"


def timing(event):
    if "timing" not in event["kinds"]:
        return ""
    a, b = bounds(event["before"])
    c, d = bounds(event["after"])
    return "   ·   ".join(
        f"{name} {delta:+d}ms"
        for name, delta in ((tr("Start"), c - a), (tr("End"), d - b))
        if delta
    )


class Results:
    def compare_result(self, result, target=None):
        if self.blind:
            raise ValueError(tr("Reveal candidates first."))
        whole = "issue_id" not in result
        if not whole and target is None:
            target = result
        report = project("result-changes", self.s.unit, (result, target))
        window = Gtk.Window(
            title=tr("Decision and changes"),
            modal=True,
            transient_for=self.win,
            default_width=720,
            default_height=500,
            destroy_with_parent=True,
        )
        style(window)
        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=10,
            margin_top=14,
            margin_start=14,
            margin_end=14,
            margin_bottom=14,
        )
        window.set_child(box)
        bar = row(box)
        bar.add_css_class("tabs")
        view = Gtk.TextView(
            left_margin=16,
            right_margin=16,
            top_margin=12,
            bottom_margin=12,
            pixels_below_lines=3,
            editable=False,
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
        )
        view.set_tooltip_text(tr("Decision patch · ") + report["patch_id"])
        pane = scroll(box, view, 200)
        pane.set_vexpand(True)
        footer = row(box)
        page = [False, 0]

        def play(cue):
            if self.blind:
                raise ValueError(tr("Reveal candidates first."))
            self.play_region(*bounds(cue), False)
            window.close()

        current = {c["cue_id"]: c for t in self.s.state["tracks"] for c in t["cues"]}

        def location(cue):
            ids = {cue["cue_id"]}
            for edges in [
                *report["later_lineage"],
                *[v for v in self.s.state.get("lineage", {}).values()],
            ]:
                ids.update({e["child_id"] for e in edges if e["parent_id"] in ids})
            return sorted((current[k] for k in ids if k in current), key=bounds)

        def show(all_changes, start=0):
            page[:] = all_changes, start
            confirmed = all_changes == 2
            events = report[
                "confirmed" if confirmed else "events" if all_changes else "related"
            ]
            count = len(events)
            for active, tab in enumerate(tabs):
                if active == all_changes:
                    tab.add_css_class("current")
                else:
                    tab.remove_css_class("current")
            prev.set_visible(count > PAGE)
            nxt.set_visible(count > PAGE)
            prev.set_sensitive(start > 0)
            nxt.set_sensitive(start + PAGE < count)
            position.set_text(
                f"{start + 1}–{min(count, start + PAGE)} / {count}"
                if count > PAGE
                else ""
            )
            buf = Gtk.TextBuffer()
            view.set_buffer(buf)
            accent = buf.create_tag(None, foreground="#7ce6c5", weight=700)
            dim = buf.create_tag(None, foreground="#b8cbe1")
            warn = buf.create_tag(None, foreground="#ffb763")
            bold = buf.create_tag(None, weight=700)

            def line(value="", tag=None):
                buf.insert_with_tags(
                    buf.get_end_iter(), value + "\n", *([tag] if tag else [])
                )

            if whole:
                line(
                    tr("Saved version · {revision} · Cue changes {count}").format(
                        revision=result["revision"][:8], count=len(events)
                    ),
                    accent,
                )
            else:
                caption = (
                    tr("My comment") if "memo" in target else tr("Review requests")
                )
                line(caption, dim)
                line(target.get("memo", target.get("prompt", "")))
                decision = report["decision"]
                status = STATUS[decision["decision"]]
                if result.get("closed_by"):
                    status = tr("Hold resolved · ") + status
                line(tr("Agent decision ·   ") + status, accent)
                line(decision["reason"])
                if result.get("affected_by"):
                    line(
                        tr(
                            "Related cues changed later. The following is the record at decision time."
                        ),
                        warn,
                    )
            if report.get("review_signal"):
                line(tr("Further edits affect this location. Review it again."), warn)
            if confirmed:
                line(
                    tr("Recorded location · Review scope ")
                    + report["effect"].get("reviewed", ""),
                    accent,
                )
                if target.get("category"):
                    line(tr("Original target · ") + self.describe(target), dim)
            added, removed = report[
                "confirmed_links"
                if confirmed
                else "links"
                if all_changes
                else "related_links"
            ]
            if added or removed:
                line(
                    tr("Source links · Added {added} · Removed {removed}").format(
                        added=added, removed=removed
                    ),
                    dim,
                )
            if confirmed:
                line(tr("These changes directly relate to this comment."), dim)
            elif all_changes:
                line(tr("All subtitle changes in that save."), dim)
            elif not count and not (added or removed):
                if decision["decision"] != "change":
                    line(tr("No cues were edited by this decision."), dim)
                else:
                    line(
                        tr(
                            "Cannot isolate changes for this target. Check all changes."
                        ),
                        warn,
                    )
            elif report["ambiguous"]:
                line(
                    tr(
                        "Items were handled together. Only related changes are shown. Individual reasons cannot be separated."
                    ),
                    warn,
                )
            for event in events[start : start + PAGE]:
                line()
                kind = " · ".join(KINDS[k] for k in event["kinds"])
                track = track_label(report["tracks"][event["track_id"]])
                if event.get("linked") and not all_changes:
                    track += tr("   · Linked cues")
                line(f"{track}   ·   {kind}", bold)
                if delta := timing(event):
                    line(delta, accent)
                for side, title, tag in (
                    ("before", tr("Before change"), dim),
                    ("after", tr("After change"), accent),
                ):
                    line(title + "    " + describe(event[side]), tag)
                if self.player:
                    cue = event["after"] or event["before"]

                    def listen(title, c):
                        btn = Gtk.Button(label=title, sensitive=self.ready)
                        btn.set_tooltip_text(
                            tr("Play this range once in the current video.")
                        )
                        btn.connect("clicked", lambda _: self.guard(lambda: play(c)))
                        view.add_child_at_anchor(
                            btn, buf.create_child_anchor(buf.get_end_iter())
                        )

                    listen(tr("▶ At decision time"), cue)
                    candidates = location(cue)
                    if not candidates:
                        line(tr("  No current linked cues"), dim)
                    for i, c in enumerate(candidates, 1):
                        line()
                        title = (
                            tr("Current location")
                            if len(candidates) == 1
                            else tr("Current candidate {i}").format(i=i)
                        )
                        listen(f"▶ {title} · {stamp(bounds(c)[0])}", c)
                    line()
            buf.place_cursor(buf.get_start_iter())
            pane.get_vadjustment().set_value(0)

        tabs = (
            self.btn(
                bar,
                tr("Related changes · {count}").format(count=len(report["related"])),
                lambda: show(False),
            ),
            self.btn(
                bar,
                tr("All changes saved together · {count}").format(
                    count=len(report["events"])
                ),
                lambda: show(True),
            ),
        )
        if "confirmed" in report:
            btn = self.btn(bar, tr("Recorded changes"), lambda: show(2))
            bar.reorder_child_after(btn, None)
            tabs = (*tabs, btn)
        prev = self.btn(footer, tr("Previous"), lambda: show(page[0], page[1] - PAGE))
        position = label(footer)
        nxt = self.btn(footer, tr("Next"), lambda: show(page[0], page[1] + PAGE))

        def request_again():
            self.follow_up(target, result)
            window.close()

        bar.set_visible(not whole)
        if not whole:
            self.btn(
                footer, tr("Request another review"), request_again, tip="follow-up"
            )
        self.btn(footer, tr("Close"), window.close, tip="close")
        show(2 if "confirmed" in report else whole)
        window.present()
        return window, view

    def result_actions(self, box, result, target):
        actions = row(box)
        self.btn(
            actions,
            tr("Compare changes"),
            lambda: self.compare_result(result, target),
            tip="compare",
        )
        self.btn(
            actions,
            tr("Request another review"),
            lambda: self.follow_up(target, result),
            tip="follow-up",
        )
        return actions

    def follow_up(self, target, result, *, chosen=None):
        if self.blind:
            raise ValueError(tr("Reveal candidates first."))
        draft = self.ui.get("followup", {})
        if draft and (draft["target"] != target or draft["result"] != result):
            self.status.set_text(
                tr(
                    "Another item has a draft. Register or cancel it in Follow-up draft."
                )
            )
            return
        if self.external_change:
            raise ValueError(tr("Reopen the project and check the current cues first."))
        tracks = self.s.state["tracks"]
        if chosen is None and not draft and target.get("response_id"):
            report = project("result-changes", self.s.unit, (result, target))
            groups = {}
            for e in report.get("confirmed", []):
                if e["after"]:
                    groups.setdefault(e["track_id"], []).append(e["after"]["cue_id"])
            if groups and (
                len(groups) > 1
                or set(next(iter(groups.values()))) != set(target.get("cue_ids", []))
            ):
                dialog = Gtk.Window(
                    title=tr("Select target for another review"),
                    modal=True,
                    transient_for=self.win,
                    destroy_with_parent=True,
                )
                box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
                dialog.set_child(box)

                def pick(key):
                    dialog.close()
                    self.follow_up(target, result, chosen=key)

                self.btn(box, tr("Original comment target"), lambda: pick(False))
                for tid, keys in groups.items():
                    present = [
                        c
                        for t in tracks
                        if t["track_id"] == tid
                        for c in t["cues"]
                        if c["cue_id"] in keys
                    ]
                    if len(present) == len(keys):
                        self.btn(
                            box,
                            tr("Applied at · {tid} · Count {count} · {value}").format(
                                tid=tid,
                                count=len(keys),
                                value=stamp(bounds(present[0])[0]),
                            ),
                            lambda t=tid, k=keys: pick((t, k)),
                        )
                dialog.present()
                return dialog
        if chosen:
            tid, keys = chosen
            target = dict(
                target, category="scope/cue", cue_ids=keys, check_tracks=[tid]
            )
        keys = target.get("check_tracks", [])
        ids = set(target.get("cue_ids", []))
        track = next(
            (
                t
                for t in tracks
                if t["track_id"] in keys or any(c["cue_id"] in ids for c in t["cues"])
            ),
            self.current(),
        )
        cues = [c for c in track["cues"] if c["cue_id"] in ids]
        span = target.get("window")
        scope = target.get("category", "").removeprefix("scope/")
        if scope not in ("track", "unit", "range", "cue", "gap"):
            scope = "cue" if ids else "range" if span else "gap"
        if scope == "cue" and (not cues or len(cues) != len(ids)):
            quotes = target.get("quotes", [])
            if quotes:
                span = dict(
                    start_ms=min(bounds(c)[0] for c in quotes),
                    end_ms=max(bounds(c)[1] for c in quotes),
                )
            if not span:
                raise ValueError(tr("Original cue removed. Select a range manually."))
            scope = "range"
        anchor = capture(
            scope,
            track,
            cues,
            target.get("at_ms", 0),
            self.s.base["revision_id"],
            self.s.limit,
            (span["start_ms"], span["end_ms"]) if span else None,
        )
        detail = target.get("memo", target.get("prompt", ""))
        previous, _ = records.split_request(detail)
        parent = target.get("note_id") or target["item_id"]
        patch = result.get("closed_by", result["patch_id"])
        history = records.history(previous, result, parent, patch)
        win = Gtk.Window(
            title=tr("Request another review"),
            modal=True,
            transient_for=self.win,
            destroy_with_parent=True,
            default_width=560,
            default_height=430,
        )
        style(win)
        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=10,
            margin_top=16,
            margin_bottom=16,
            margin_start=16,
            margin_end=16,
        )
        win.set_child(box)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        scroll(box, info, 130).set_vexpand(True)
        wrapped(info, self.describe(anchor)).add_css_class("heading")
        if scope == "range" and ids:
            wrapped(
                info, tr("Original cue changed. Requesting a time range instead.")
            ).add_css_class("warning")
        if cues:
            wrapped(info, self.quote_lines(anchor))
        wrapped(
            info,
            tr("Previous comment · {text}\nDecision · {decision} · {reason}").format(
                text=previous,
                decision=STATUS[result["decision"]],
                reason=result["reason"],
            ),
        )
        label(box, tr("Additional comment")).add_css_class("heading")
        field = Gtk.TextView(
            wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=6, left_margin=6
        )
        scroll(box, field, 100)
        put(field, draft.get("text", ""))
        hint = wrapped(box, tr("Save registered requests with Ctrl+S before handoff."))
        bar = row(box)
        composing = False

        def save_draft(*_):
            value = string(field)
            if value.strip():
                self.ui["followup"] = dict(target=target, result=result, text=value)
            else:
                self.ui.pop("followup", None)
            self.resume_followup.set_visible(bool(value.strip()))
            send.set_sensitive(not composing and bool(value.strip()))
            self.changed = True

        def preedit(_, text):
            nonlocal composing
            composing = bool(text)
            send.set_sensitive(not composing and bool(string(field).strip()))

        def cancel():
            self.ui.pop("followup", None)
            self.resume_followup.set_visible(False)
            self.changed = True
            win.close()

        def submit():
            if composing or not string(field).strip():
                return
            if self.blind or self.external_change or self.s.saving or self.committing:
                hint.set_text(tr("Check save status and blind listening, then retry."))
                return
            try:
                validate_target(anchor, self.s.state["tracks"], self.s.limit)
            except ValueError as exc:
                hint.set_text(diagnostic(exc))
                return
            memo = records.request(string(field), history)
            cancel()
            self.show_tab("notes")
            self.register_note(dict(anchor, memo=memo))
            self.status.set_text(
                tr("Follow-up registered · Not yet saved. Press Ctrl+S.")
            )

        self.btn(bar, tr("Cancel"), cancel, tip="cancel").set_tooltip_text(
            tr(
                "Discard additional comments. Closing the window keeps a follow-up draft."
            )
        )
        self.btn(bar, tr("Close draft"), win.close)
        send = self.btn(bar, tr("Register follow-up"), submit)
        send.add_css_class("suggested-action")
        field.get_buffer().connect("changed", save_draft)
        field.connect("preedit-changed", preedit)
        send.set_sensitive(bool(string(field).strip()))
        win.present()
        field.grab_focus()
        return win

    def resume_request(self):
        draft = self.ui["followup"]
        return self.follow_up(draft["target"], draft["result"])

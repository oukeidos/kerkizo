"""Comment target preview, locked drafts and explicit target changes."""

from copy import deepcopy

from gi.repository import GLib, Gtk, Pango

from ..formats import bounds, text
from ..i18n import plural, tr
from . import records
from .diagnostics import describe as diagnostic
from .review_views import VIEW_LABELS, VIEWS, note_key, result_id
from .targets import (
    SCOPES,
    capture,
    changed_targets,
    parse_time,
    scope_of,
    validate_target,
)
from .widgets import (
    center_on,
    combo,
    entry,
    incremental,
    label,
    popover,
    put,
    row,
    scroll,
    stamp,
    string,
)


def track_label(t):
    lang = {
        "ja": tr("Japanese"),
        "ko": tr("Korean"),
        "en": tr("English"),
        "zh": tr("Chinese"),
        "zh-Hans": tr("Simplified Chinese"),
        "zh-Hant": tr("Traditional Chinese"),
    }.get(t["language"], t["language"])
    if t.get("label") or t.get("archived") or t["role"] in ("candidate", "reference"):
        kind = {"candidate": tr("Candidate"), "reference": tr("Ref.")}.get(
            t["role"], lang
        )
        return (
            tr("Archived · ") if t.get("archived") else ""
        ) + f"{kind} · {t.get('label', lang)} · {t['track_id']}"
    return lang if t["language"] == t["track_id"] else f"{lang} · {t['track_id']}"


STATUS = records.decision_labels()


def wrapped(box, value="", *, selectable=False):
    item = Gtk.Label(
        label=value,
        wrap=True,
        wrap_mode=Pango.WrapMode.WORD_CHAR,
        xalign=0,
        selectable=selectable,
        max_width_chars=40,
        hexpand=True,
    )
    box.append(item)
    return item


def note_scrollbar(box, scroller):
    # IME layout can change the text adjustment during a GTK snapshot. Update
    # the visible scrollbar between frames instead of invalidating it mid-draw.
    scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.EXTERNAL)
    text = scroller.get_vadjustment()
    proxy = Gtk.Adjustment()
    bar = Gtk.Scrollbar(orientation=Gtk.Orientation.VERTICAL, adjustment=proxy)
    box.append(bar)
    bar.set_visible(False)
    pending = False

    def refresh():
        nonlocal pending
        pending = False
        proxy.configure(
            text.get_value(),
            text.get_lower(),
            text.get_upper(),
            text.get_step_increment(),
            text.get_page_increment(),
            text.get_page_size(),
        )
        bar.set_visible(text.get_upper() > text.get_page_size())

    def schedule(*_):
        nonlocal pending
        if not pending:
            pending = True
            GLib.idle_add(refresh, priority=GLib.PRIORITY_HIGH_IDLE)

    signals = [
        (
            proxy,
            proxy.connect("value-changed", lambda a: text.set_value(a.get_value())),
        ),
        (text, text.connect("changed", schedule)),
        (text, text.connect("value-changed", schedule)),
    ]
    schedule()

    def disconnect():
        for owner, handle in signals:
            owner.disconnect(handle)
        signals.clear()

    return disconnect


FILTER_LABELS = {
    **VIEW_LABELS,
    **STATUS,
    "unsaved": tr("Unsaved"),
    "saved": tr("Saved"),
    "superseded": tr("Before correction"),
    "unseen_results": tr("Results to review"),
}


class Comments:
    def setup_filters(self, page):
        self.review_batch = None
        self.last_seen = None
        self.quick = {}
        bar = row(page)
        bar.add_css_class("tabs")
        bar.set_visible(bool(self.s.unit))
        for name in ("unseen_results", "pending", "all"):
            b = self.btn(bar, FILTER_LABELS[name], lambda v=name: self.choose_queue(v))
            self.quick[name] = b
        self.resume_followup = self.btn(bar, tr("Follow-up draft"), self.resume_request)
        self.resume_followup.set_visible(bool(self.ui.get("followup")))
        self.undo_seen = self.btn(bar, tr("Undo check"), self.undo_confirmation)
        self.undo_seen.set_tooltip_text(tr("Mark the last result as unchecked again."))
        self.exit_batch = self.btn(
            page, tr("Clear scope · Show all rounds"), lambda: self.show_batch(None)
        )
        self.exit_batch.set_visible(False)
        self.views = [
            "active",
            "unsaved",
            "saved",
            *STATUS,
            "superseded",
            "unseen_results",
            *VIEWS[2:],
        ]
        line = row(page)
        self.scope_filter = combo(
            line,
            [tr("All targets"), *SCOPES.values()],
            self.ui.get("note_scope_filter", 0),
        )
        self.state_filter = combo(
            line,
            [FILTER_LABELS[key] for key in self.views],
            self.ui.get("note_state_filter", 0),
        )
        self.state_filter.set_visible(bool(self.s.unit))
        self.note_search = Gtk.SearchEntry(
            placeholder_text=tr("Find comments"), hexpand=True
        )
        line.append(self.note_search)

        def changed(*_):
            self.peek_note = None
            self.ui.update(
                note_scope_filter=self.scope_filter.get_active(),
                note_state_filter=self.state_filter.get_active(),
            )
            self.changed = True
            self.render_notes()

        for selector in (self.scope_filter, self.state_filter):
            selector.connect("changed", changed)
        self.note_search.connect("search-changed", changed)

    def show_batch(self, keys):
        self.review_batch = keys
        self.exit_batch.set_visible(bool(keys))
        self.scope_filter.set_active(0)
        self.note_search.set_text("")
        self.show_tab("notes")
        fresh = any(
            self.matches_filters(n, "unseen_results") for n in self.s.submitted_notes
        )
        self.choose_queue("unseen_results" if fresh else "all")

    def choose_queue(self, name):
        self.peek_note = None
        self.focused_note = None
        self.state_filter.set_active(self.views.index(name))
        self.render_notes()
        self.note_scroll.get_vadjustment().set_value(0)

    def confirm_result(self, n):
        key = note_key(n)
        seen = self.ui.setdefault("seen_results", {})
        self.last_seen = (key, result_id(n), seen.get(key))
        seen[key] = result_id(n)
        advance = (
            self.views[self.state_filter.get_active()] == "unseen_results"
            and n in self.shown_notes
        )
        idx = self.shown_notes.index(n) if advance else 0
        self.focused_note = n
        self.changed = True
        self.flush()
        self.render_notes()
        if advance and self.shown_notes:
            self.focus_comment(self.shown_notes[idx % len(self.shown_notes)])
        self.status.set_text(tr("Checked · View again in All records."))

    def undo_confirmation(self):
        key, token, previous = self.last_seen
        seen = self.ui["seen_results"]
        self.last_seen = None
        if seen.get(key) == token:
            if previous:
                seen[key] = previous
            else:
                seen.pop(key)
            self.changed = True
            self.flush()
        self.render_notes()
        self.status.set_text(tr("Last check undone."))

    def matches_filters(self, n, view=None):
        if self.review_batch and (
            n.get("superseded")
            or n.get("closed_by", n.get("patch_id")) not in self.review_batch
        ):
            return False
        scope = self.scope_filter.get_active()
        if scope and list(SCOPES)[scope - 1] != scope_of(n):
            return False
        if (
            self.note_search.get_text().strip().casefold()
            not in (n["memo"] + " " + n.get("reason", "")).casefold()
        ):
            return False
        view = view or self.views[self.state_filter.get_active()]
        if view == "unseen_results":
            return not n.get("superseded") and self.note_state(n)["new"]
        if view in VIEWS:
            return (view == "all" or not n.get("superseded")) and self.visible_in_view(
                self.note_state(n), view
            )
        if view == "unsaved":
            return "response_id" not in n
        if view == "saved":
            return "response_id" in n and not n["superseded"]
        if view == "superseded":
            return n.get("superseded", False)
        return not n.get("superseded") and n.get("decision") == view

    def setup_comments(self):
        self.rebinding = False
        self.peek_note = None
        self.shown_notes = []
        self.timeline_notes = []
        self.focused_note = None
        self.commented_cues = set()
        self.preview_ids = set()
        self.composer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.media_box.append(self.composer)
        self.composer.add_css_class("comment")
        head = row(self.composer)
        head.append(Gtk.Label(label=tr("Comments")))
        self.scope = combo(head, list(SCOPES.values()), self.ui.get("scope", 2))
        self.output_choice = combo(
            head, [tr("Both"), tr("ASS only"), tr("SRT only")], 0
        )
        self.output_choice.connect("changed", self.scope_changed)
        self.summary = label(head)
        self.summary.add_css_class("muted")
        self.pin_state = label(head)
        self.pin_state.set_hexpand(False)
        self.pin_state.add_css_class("muted")
        self.target_menu, detail = popover(head, tr("Details"))
        self.target_menu.set_tooltip_text(
            tr("Check or change line, language and range")
        )
        self.repeated = wrapped(detail)
        self.repeated.set_max_width_chars(46)
        self.long_target = wrapped(detail)
        self.long_target.set_size_request(320, -1)
        self.back_target = self.btn(head, tr("Back"), self.restore_target, tip="return")
        self.pin_button = self.btn(
            head, tr("Lock target"), self.change_target, tip="lock-target"
        )
        self.description = row(detail)
        self.track_choice = combo(self.description, [])
        self.track_keys = []
        self.sync_tracks()
        self.cue_details = Gtk.Label(
            xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, max_width_chars=52
        )
        self.cue_details.add_css_class("muted")
        self.cue_scroller = scroll(detail, self.cue_details, 90)
        self.range_drag = None
        self.range_listen = self.btn(
            self.description, tr("Play range"), self.audition, tip="listen-range"
        )
        self.range_repeat = self.btn(
            self.description, tr("Loop range"), lambda: self.audition(True), tip="loop"
        )
        self.range_box = row(detail)
        self.mark_start = self.btn(
            self.range_box,
            tr("Mark start"),
            lambda: self.note_start.set_text(stamp(self.at)),
            tip="mark-start",
        )
        self.note_start = entry(self.range_box, "", 10)
        self.range_box.append(Gtk.Label(label="–"))
        self.note_end = entry(self.range_box, "", 10)
        self.mark_end = self.btn(
            self.range_box,
            tr("Mark end"),
            lambda: self.note_end.set_text(stamp(self.at)),
            tip="mark-end",
        )
        self.clear_range = self.btn(
            self.range_box, tr("Reset"), self.reset_interval, tip="reset"
        )
        for w, hint in [(self.note_start, tr("Start")), (self.note_end, tr("Quit"))]:
            w.set_placeholder_text(hint)
            w.set_tooltip_text(hint + tr(" time · 00:02.320"))
            w.connect("changed", self.scope_changed)
        notes = row(self.composer)
        self.note = self.view(notes, 46)
        scroller = self.note.get_parent()
        scroller.set_hexpand(True)
        self.disconnect_note_scroll = note_scrollbar(notes, scroller)
        self.note.set_tooltip_text(tr("Ctrl+Enter to register · Esc to cancel"))
        self.cancel_note = self.btn(
            notes, tr("Cancel"), self.cancel_composing, tip="cancel"
        )
        self.add_note = self.btn(notes, tr("Register"), self.addnote, tip="register")
        self.add_note.add_css_class("notes")
        self.scope.connect("changed", self.scope_changed)
        self.track_choice.connect("changed", self.scope_changed)
        self.note.connect("preedit-changed", self.compose_note)
        self.restore_target()

    def sync_tracks(self):
        tracks = self.s.state["tracks"]
        keys = [(t["track_id"], track_label(t)) for t in tracks]
        if keys != self.track_keys:
            was = self.busy
            self.busy = True
            self.track_choice.remove_all()
            for t in tracks:
                self.track_choice.append(t["track_id"], track_label(t))
            self.track_keys = keys
            self.track_choice.set_active(self.track.get_active())
            self.busy = was

    def restore_target(self):
        self.rebinding = False
        if self.anchor:
            was = self.busy
            self.busy = True
            self.scope.set_active(list(SCOPES).index(scope_of(self.anchor)))
            if self.anchor.get("check_tracks"):
                self.track_choice.set_active_id(self.anchor["check_tracks"][0])
            if "window" in self.anchor:
                w = self.anchor["window"]
                self.note_start.set_text(stamp(w["start_ms"]))
                self.note_end.set_text(stamp(w["end_ms"]))
            self.busy = was
        if not self.busy:
            self.update_pin()

    def changing(self):
        return self.rebinding or self.anchor is None

    def scope_key(self):
        return list(SCOPES)[self.scope.get_active()]

    def change_target(self):
        if self.changing():
            self.retarget()
        else:
            self.rebinding = True
            self.update_pin()

    def draft_target(self):
        scope = self.scope_key()
        track = self.current()
        interval = None
        if scope == "track":
            track = self.s.state["tracks"][self.track_choice.get_active()]
        if scope == "range":
            interval = self.comment_interval()
        if scope == "cue" and self.blind:
            raise ValueError(tr("Subtitles are hidden during the first listen"))
        target = capture(
            scope,
            track,
            self.selected() if scope == "cue" else [],
            round(self.at),
            self.s.base["revision_id"],
            self.s.limit,
            interval,
            self.anchor["note_id"] if self.anchor else None,
        )

        if (
            self.output_choice.get_visible()
            and (index := self.output_choice.get_active()) > 0
        ):
            target["output_format"] = ["", "ass", "srt"][index]
        return target

    def comment_interval(self):
        return parse_time(self.note_start.get_text()), parse_time(
            self.note_end.get_text()
        )

    def retarget(self, *, automatic=False):
        self.anchor = self.draft_target()
        if automatic:
            self.ui["auto_anchor"] = self.anchor["note_id"]
        else:
            self.ui.pop("auto_anchor", None)
        self.rebinding = False
        self.changed = True
        self.update_pin()

    def scope_changed(self, w):
        if self.busy:
            return
        if (
            w == self.scope
            and self.scope_key() == "range"
            and self.interval_selection
            and self.changing()
        ):
            self.copy_interval()
        if w == self.scope and self.scope_key() == "track":
            self.track_choice.set_active(self.track.get_active())
        self.changed = True
        self.update_pin()

    def describe(self, n):
        tracks = self.s.state["tracks"]
        ids = n.get("check_tracks", [])
        chosen = [t for t in tracks if t["track_id"] in ids]
        title = ", ".join(map(track_label, chosen))
        scope = scope_of(n)
        if scope == "unit":
            unit = self.s.unit
            name = (
                f"{unit.parent.parent.name} / {unit.name}"
                if unit
                else tr("Current work")
            )
            langs = ", ".join(track_label(t) for t in tracks)
            return tr("{name} · All {count} tracks ({langs})").format(
                name=name, count=len(tracks), langs=langs
            )
        if scope == "track":
            return tr("{title} · All {value} cues").format(
                title=title, value=sum(len(t["cues"]) for t in chosen)
            )
        if scope == "range" and "window" in n:
            w = n["window"]
            a, b = w["start_ms"], w["end_ms"]
            return tr("{value} – {value2} · {value3} s · {title}").format(
                value=stamp(a),
                value2=stamp(b),
                value3=f"{(b - a) / 1000:.3f}",
                title=title,
            )
        if scope == "cue":
            return tr("{title} · Cues {count}").format(
                title=title, count=len(n["cue_ids"])
            )
        return f"{stamp(n['at_ms'])}  ·  {title or tr('Current position')}"

    def quote_lines(self, n):
        if self.blind:
            return ""
        numbers = {
            c["cue_id"]: i
            for t in self.s.state["tracks"]
            for i, c in enumerate(t["cues"], 1)
        }
        result = []
        for c in n.get("quotes", []):
            a, b = bounds(c)
            result.append(
                f"#{numbers.get(c['cue_id'], tr('Delete'))}   {stamp(a)} – {stamp(b)}   "
                + text(c).replace("\n", " / ")
            )
        return "\n".join(result)

    def update_pin(self):
        if self.busy:
            return
        scope = self.scope_key()
        locked = not self.changing()
        self.output_choice.set_visible("presentation" in self.s.state)
        self.output_choice.set_sensitive(not locked)
        if locked:
            self.output_choice.set_active(
                ["", "ass", "srt"].index(self.anchor.get("output_format", ""))
            )
        self.scope.set_sensitive(not locked)
        auto = locked and self.ui.get("auto_anchor") == self.anchor["note_id"]
        self.pin_state.set_text(
            tr("Changing")
            if self.rebinding
            else tr("Auto-locked")
            if auto
            else tr("Manually locked")
            if locked
            else tr("Selecting")
        )
        self.cancel_note.set_label(
            tr("Unpin") if locked and not string(self.note).strip() else tr("Cancel")
        )
        self.back_target.set_visible(self.rebinding)
        self.pin_button.set_label(
            tr("Confirm target")
            if self.rebinding
            else tr("Change target")
            if locked
            else tr("Lock target")
        )
        self.track_choice.set_visible(scope == "track" and not locked)
        self.target_menu.set_label(
            {"track": tr("Choose language"), "range": tr("Set range")}.get(
                scope, tr("Details")
            )
        )
        self.range_box.set_sensitive(not locked)
        self.range_box.set_visible(scope == "range" and not locked)
        self.cancel_note.set_visible(bool(self.anchor or string(self.note)))
        editing = self.anchor and any(
            n["note_id"] == self.anchor["note_id"] for n in self.s.notes
        )
        self.add_note.set_label(tr("Edit") if editing else tr("Register"))
        self.pin_button.set_tooltip_text(
            tr("Reselect the locked target.")
            if locked
            else tr("Keep this target and time when navigating.")
        )
        n = self.anchor if locked else None
        valid = False
        try:
            if not n:
                n = self.draft_target()
            validate_target(n, self.s.state["tracks"], self.s.limit)
            description = self.describe(n)
            valid = True
        except ValueError as exc:
            description = diagnostic(exc)
        self.add_note.set_tooltip_text(
            (
                tr("Enter a comment and check the target.\n")
                if not string(self.note).strip() or not valid
                else ""
            )
            + tr("Register the comment · Ctrl+Enter\nSave with Ctrl+S.")
        )
        for action in (self.range_listen, self.range_repeat):
            action.set_visible(scope == "range" and bool(self.player))
            action.set_sensitive(valid)
        if (
            scope == "range"
            and not self.note_start.get_text()
            and not self.note_end.get_text()
        ):
            description = tr("Drag on the spectrum or mark start and end.")
        self.preview_ids = set(n.get("cue_ids", [])) if n else set()
        if scope == "cue" and n and not self.blind and valid:
            description += "  " + self.quote_lines(n).splitlines()[0]
        prior = getattr(self, "last_registered", None)
        repeat = (
            not self.blind
            and n
            and valid
            and prior
            and all(
                n.get(k) == prior.get(k)
                for k in ("category", "check_tracks", "cue_ids", "at_ms", "window")
            )
        )
        self.repeated.set_text("")
        self.repeated.set_visible(bool(repeat))
        if repeat:
            context = [
                tr("Previous comment · ") + prior["memo"][:90],
                (tr("Locked target · ") if locked else tr("Current target · "))
                + description,
            ]
            for track in self.s.state["tracks"]:
                if n.get("check_tracks") and track["track_id"] not in n["check_tracks"]:
                    continue
                rows = track["cues"]
                if not rows or scope in ("unit", "track"):
                    continue
                keys = set(n["cue_ids"])
                a = n.get("window", {}).get("start_ms", n["at_ms"])
                b = n.get("window", {}).get("end_ms", a + 1)
                ids = [
                    i
                    for i, c in enumerate(rows)
                    if (
                        c["cue_id"] in keys
                        if keys
                        else bounds(c)[1] > a and bounds(c)[0] < b
                    )
                ]
                j = next(
                    (i for i, c in enumerate(rows) if bounds(c)[0] >= a), len(rows)
                )
                for title, i in (
                    (tr("Before"), min(ids) - 1 if ids else j - 1),
                    (tr("Afterwards"), max(ids) + 1 if ids else j),
                ):
                    if 0 <= i < len(rows):
                        context.append(f"{title} #{i + 1} · {text(rows[i])}")
            self.repeated.set_text("\n".join(context))
            description = tr("Same as previous · ") + description
        self.long_target.set_text(description)
        self.summary.set_text(description)
        self.summary.set_tooltip_text(description)
        self.cue_scroller.set_visible(bool(scope == "cue" and n and not self.blind))
        if scope == "cue" and n:
            self.cue_details.set_text(self.quote_lines(n))
        self.pin_button.set_sensitive(valid or locked)
        self.add_note.set_sensitive(
            valid and not self.rebinding and bool(string(self.note).strip())
        )
        self.note.set_editable((valid or locked) and not self.rebinding)
        self.canvas.queue_draw()

    def addnote(self):
        if self.rebinding:
            raise ValueError(tr("Confirm the target change first"))
        memo = string(self.note)
        if not memo.strip():
            raise ValueError(tr("Enter a note"))
        if not self.anchor:
            self.retarget()
        validate_target(self.anchor, self.s.state["tracks"], self.s.limit)
        n = dict(self.anchor, memo=memo)
        self.reset_note()
        self.register_note(n)

    def register_note(self, n):
        self.last_registered = n
        self.update_pin()
        self.changed = True
        self.s.notes = [x for x in self.s.notes if x["note_id"] != n["note_id"]] + [n]
        self.s.notes.sort(key=lambda item: item["at_ms"])
        self.focused_note = n
        self.peek_note = None if self.matches_filters(n) else n
        self.render_notes()
        if not self.blind and not self.active_mail:
            self.notelist()
        self.status.set_text(
            tr("Comments {count} · ").format(count=len(self.s.notes))
            + (tr("Unsaved") if self.s.unit else tr("Save to the work file"))
        )
        self.flush()

        self.canvas.grab_focus()

    def cancel_composing(self):
        self.reset_note()
        self.canvas.grab_focus()

    def release_empty(self):
        target = self.anchor
        if not target or self.ui.get("auto_anchor") != target["note_id"]:
            return

        # Buffer replacement can transiently remove all text. Wait for the end
        # of this edit and never release a subsequently confirmed target.
        def release():
            if (
                not self.closed
                and self.anchor is target
                and not self.rebinding
                and not self.preedit
                and not string(self.note).strip()
            ):
                self.anchor = None
                self.ui.pop("auto_anchor", None)
                self.changed = True
                self.update_pin()

        GLib.idle_add(release)

    def compose_note(self, w, preedit):
        if not preedit:
            self.release_empty()
        elif not self.anchor:
            try:
                self.retarget(automatic=True)
            except ValueError as exc:
                self.status.set_text(diagnostic(exc))

    def reset_note(self):
        self.rebinding = False
        self.anchor = None
        self.ui.pop("auto_anchor", None)
        self.reset_interval()
        self.output_choice.set_active(0)
        put(self.note, "")
        self.changed = True
        self.update_pin()

    def notelist(self):
        self.show_tab("notes")
        self.render_notes()

    def edit_note(self, n):
        if self.committing and n["note_id"] in self.sending_notes:
            raise ValueError(tr("This comment is being saved"))
        if string(self.note).strip():
            raise ValueError(tr("Add or cancel the unfinished comment first"))
        if scope_of(n) not in ("track", "unit"):
            self.seek(n["at_ms"])
        self.busy = True
        self.scope.set_active(list(SCOPES).index(n["category"][6:]))
        self.anchor = deepcopy(n)
        put(self.note, n["memo"])
        self.busy = False
        self.changed = True
        self.restore_target()
        self.note.grab_focus()

    def delete_note(self, n):
        if self.committing and n["note_id"] in self.sending_notes:
            raise ValueError(tr("This comment is being saved"))
        self.s.notes.remove(n)
        if self.anchor and self.anchor["note_id"] == n["note_id"]:
            self.reset_note()
        self.changed = True
        self.render_notes()
        self.flush()

    def check_note_times(self, after):
        changes = changed_targets(self.s.notes, self.s.state["tracks"])
        if not changes:
            return False
        if self.blind:
            raise ValueError(tr("Reveal candidates and check the comment target."))
        for note, new in changes:
            if not new:
                self.focus_comment(note)
                self.status.set_text(
                    tr(
                        "Save on hold · Use Edit → Change target on highlighted comments to reselect cues."
                    )
                )
                return True
        lines = []
        for old, new in changes:
            lines.append(old["memo"])
            for a, b in zip(old["quotes"], new["quotes"]):
                if a != b:
                    lines.append(
                        " – ".join(map(stamp, bounds(a)))
                        + "  →  "
                        + " – ".join(map(stamp, bounds(b)))
                    )

        def accept(_):
            if changes != changed_targets(self.s.notes, self.s.state["tracks"]):
                raise ValueError(tr("Target changed. Cancel and save again."))
            updates = {n["note_id"]: n for _, n in changes}
            self.s.notes = [updates.get(n["note_id"], n) for n in self.s.notes]
            self.changed = True
            self.render_notes()
            self.commit(after=after)

        self.confirm(
            plural(
                "Update times for {count} comment and save?\n",
                "Update times for {count} comments and save?\n",
                len(changes),
            ).format(count=len(changes))
            + "\n".join(lines),
            "",
            accept,
        )
        return True

    def note_order(self, notes):
        order = self.note_sort.get_active()
        history = {}
        if order == 2:
            from ..store import project

            rid = self.s.base["revision_id"]
            if getattr(self, "note_revision", None) != rid:
                self.note_positions = project("review-log", self.s.unit)["positions"]
                self.note_revision = rid
            history = self.note_positions

        def position(n):
            span = n.get("window")
            start = min(
                (bounds(c)[0] for c in n.get("quotes", [])),
                default=span["start_ms"] if span else n["at_ms"],
            )
            return (
                scope_of(n) in ("track", "unit"),
                history.get(result_id(n), len(history)),
                -start if order == 1 else start,
                n["note_id"],
                n.get("response_id", ""),
            )

        return sorted(notes, key=position)

    def end_peek(self):
        self.peek_note = None
        self.render_notes()

    def render_notes(self):
        all_notes = self.s.notes + self.s.submitted_notes
        self.timeline_notes = [
            n
            for n in all_notes
            if not n.get("superseded")
            and self.marker_visible(
                self.note_state(n), "notes", n.get("decision") == "defer"
            )
        ]
        self.shown_notes = self.note_order(
            n for n in all_notes if self.matches_filters(n)
        )
        if (
            not any(n is self.peek_note for n in all_notes)
            or self.peek_note in self.shown_notes
        ):
            self.peek_note = None
        unseen = sum(
            not n.get("superseded") and self.note_state(n)["new"] for n in all_notes
        )
        for name, b in self.quick.items():
            count = sum(self.matches_filters(n, name) for n in all_notes)
            b.set_label(f"{FILTER_LABELS[name]}  {count}")
            if self.views[self.state_filter.get_active()] == name:
                b.add_css_class("current")
            else:
                b.remove_css_class("current")
        self.undo_seen.set_visible(bool(self.last_seen))
        self.note_tab.set_label(
            tr("Comments · {count}").format(count=len(all_notes))
            + (tr(" · New results {unseen}").format(unseen=unseen) if unseen else "")
        )
        self.note_count.set_text(
            tr("Showing {count}").format(count=len(self.shown_notes))
            + (
                tr(" · Unsaved {count}").format(count=len(self.s.notes))
                if self.s.unit
                else ""
            )
        )
        self.commented_cues = {
            key for n in self.timeline_notes for key in n.get("cue_ids", [])
        }
        counts = {}
        for n in self.shown_notes:
            if scope_of(n) in ("track", "unit"):
                key = (
                    tr("Project")
                    if scope_of(n) == "unit"
                    else ",".join(n.get("check_tracks", []))
                )
                counts[key] = counts.get(key, 0) + 1
        self.global_notes.set_visible(bool(counts))
        self.global_notes.set_label(
            " · ".join(tr("{k} · {v}").format(k=k, v=v) for k, v in counts.items())
        )
        if self.focused_note is not self.peek_note and not any(
            n is self.focused_note for n in self.shown_notes
        ):
            self.focused_note = None
        self.note_cards = []
        self.canvas.queue_draw()
        self.mini.queue_draw()
        box = self.note_rows
        while box.get_first_child():
            box.remove(box.get_first_child())
        if self.peek_note:
            banner = row(box)
            label(banner, tr("Comments outside filter"))
            self.btn(banner, tr("Back to list"), self.end_peek)
            self.render_card(box, self.peek_note)
        elif not self.shown_notes:
            label(
                box,
                tr("No results to check. See All records for earlier comments.")
                if self.views[self.state_filter.get_active()] == "unseen_results"
                and all_notes
                else tr("No comments match the filters.")
                if all_notes
                else tr("Enter a comment below the video and press Ctrl+Enter."),
            )
        visible = self.shown_notes
        incremental(
            box,
            visible,
            self.render_card,
            lambda: not self.closed and self.shown_notes is visible,
        )

    def render_card(self, box, n):
        if (
            scope_of(n) in ("track", "unit")
            and n is not self.peek_note
            and (
                not self.note_cards
                or self.note_cards[-1][0] is self.peek_note
                or scope_of(self.note_cards[-1][0]) not in ("track", "unit")
            )
        ):
            label(box, tr("Track and project comments")).add_css_class("heading")
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        card.add_css_class("card")
        if self.focused_note is n:
            card.add_css_class("focused-note")
        box.append(card)
        if self.focused_note is n:
            center_on(self.note_scroll, card)
        line = row(card)
        kind = scope_of(n)
        title = SCOPES.get(kind, tr("Comments"))
        button = self.btn(line, title, lambda: self.focus_comment(n))
        button.set_tooltip_text(
            tr("Check the dialogue or range referenced by this comment.")
        )
        self.note_cards.append((n, card, button))
        button.set_hexpand(True)
        button.set_halign(Gtk.Align.START)
        wrapped(card, self.describe(n)).add_css_class("muted")
        body, history = records.split_request(n["memo"])
        if history is not None:
            wrapped(
                card,
                body,
                selectable=True,
            ).add_css_class("note-text")
            expand = Gtk.Expander(label=tr("Show previous comment and decision"))
            content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            wrapped(content, history, selectable=True)
            expand.set_child(content)
            card.append(expand)
        else:
            wrapped(card, n["memo"], selectable=True).add_css_class("note-text")
        if n.get("quotes"):
            wrapped(card, self.quote_lines(n)).add_css_class("muted")
        if kind == "cue" and n.get("quotes") and self.player:
            a, b = bounds(n["quotes"][0])
            self.btn(line, "▶", lambda: self.play_comment(a, b)).set_tooltip_text(
                tr("Play first cue")
            )
        if kind == "range" and "window" in n and self.player:
            w = n["window"]
            self.btn(
                line, "▶", lambda: self.play_comment(w["start_ms"], w["end_ms"])
            ).set_tooltip_text(tr("Play comment range"))
        if "response_id" in n:
            meta = self.note_state(n)
            if not n["superseded"]:
                self.view_actions(line, meta, False)
            state = (
                (tr("Checked · ") if meta["token"] and not meta["new"] else "")
                + ("★ " if meta["pinned"] else "")
                + (tr("New result · ") if meta["new"] else "")
                + STATUS[n["decision"]]
            )
            if n["superseded"]:
                state = tr("Before correction · ") + state
            badge = wrapped(
                card,
                (tr("Agent ·  ") if meta["token"] else tr("Saved  ·  "))
                + state
                + ("\n" + n["reason"] if n["reason"] else ""),
            )
            badge.add_css_class("agent-title" if meta["new"] else "muted")
            badge.set_tooltip_text(
                tr("{reason}\nBase {revision}\nResponse {response_id}").format(
                    reason=n["reason"],
                    revision=n["revision"],
                    response_id=n["response_id"],
                )
            )
        else:
            if self.s.unit:
                label(card, tr("Unsaved")).add_css_class("muted")
            try:
                validate_target(n, self.s.state["tracks"], self.s.limit)
            except ValueError as exc:
                wrapped(card, diagnostic(exc)).add_css_class("warning")
            self.btn(line, tr("Edit"), lambda: self.edit_note(n), tip="revise")
            self.btn(
                line,
                tr("Delete"),
                lambda: self.confirm(
                    tr("Delete this comment?\n") + n["memo"],
                    "",
                    lambda _: self.delete_note(n),
                ),
                tip="delete",
            ).set_tooltip_text(tr("Remove the unsaved comment from the list."))
        if n.get("patch_id") and not n.get("superseded"):
            actions = self.result_actions(card, n, n)
            if meta["new"]:
                advance = (
                    self.views[self.state_filter.get_active()] == "unseen_results"
                    and n in self.shown_notes
                )
                self.btn(
                    actions,
                    tr("Check and next") if advance else tr("Check result"),
                    lambda: self.confirm_result(n),
                ).add_css_class("suggested-action")

    def live_point(self):
        if self.changing() and self.scope_key() == "gap":
            self.summary.set_text(
                stamp(self.at) + "  ·  " + track_label(self.current())
            )
            self.long_target.set_text(self.summary.get_text())
            self.summary.set_tooltip_text(self.summary.get_text())

    def reset_interval(self):
        if hasattr(self, "range_tools"):
            self.clear_span()
        self.note_start.set_text("")
        self.note_end.set_text("")

    def valid_interval(self):
        if self.scope_key() != "range":
            return None
        try:
            a, b = self.comment_interval()
            if 0 <= a < b <= self.s.limit:
                return a, b
        except ValueError:
            pass
        return None

    def audition(self, repeat=False):
        interval = self.valid_interval()
        if interval:
            self.play_comment(*interval, repeat)

    def play_comment(self, a, b, repeat=False):
        if repeat and self.region == (a, b, True):
            self.repeat()
        else:
            self.play_region(a, b, repeat)
            if repeat and self.scope_key() == "range":
                self.range_repeat.set_label(tr("Stop loop"))

    def paint_interval(self, cr):
        interval = self.interval_selection or self.valid_interval()
        focused = False
        if (
            not interval
            and self.focused_note
            and scope_of(self.focused_note) == "range"
            and "window" in self.focused_note
            and self.pages.get_visible_child_name() == "notes"
        ):
            w = self.focused_note["window"]
            interval = w["start_ms"], w["end_ms"]
            focused = True
        if interval is None or self.blind:
            return
        l, r = map(self.x, interval)
        cr.set_source_rgba(0.28, 0.56, 1, 0.27)
        cr.rectangle(l, 20, r - l, self.spectrum_height)
        cr.fill()
        cr.set_source_rgb(0.59, 0.78, 1)
        for x in (l, r):
            cr.rectangle(x - 1, 20, 2, self.spectrum_height)
            if self.interval_selection or (self.changing() and not focused):
                cr.rectangle(x - 4, 51, 8, 22)
        cr.fill()

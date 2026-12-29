"""Contextual hints for mouse and keyboard, including disabled controls."""

from gi.repository import Gtk

from ..formats import bounds
from ..i18n import tr
from .widgets import label, row, stamp

TIPS = {
    "mark-start": tr("Use the playhead as the start of the comment range."),
    "mark-end": tr("Use the playhead as the end of the comment range."),
    "new": tr("Start with blank subtitles. Add video and tracks later. · Ctrl+N"),
    "project": tr("Choose the project's project.toml, then an episode."),
    "open": tr("Open a standalone .subwork file, video or SRT."),
    "new-project": tr("Choose a reference video to register a new project."),
    "settings": tr("Set language, timeline and playback padding defaults."),
    "read-copy": tr("Compare a conflict copy with current cues, comments and replies."),
    "keys": tr("Show playback and editing shortcuts. · F1"),
    "help": tr("View shortcuts and timeline controls."),
    "cue-list": tr("Find cues in the editing language and edit text and timing."),
    "comments": tr("View comments and results."),
    "add": tr("Create a cue at the playhead and review its timing and text."),
    "edit": tr(
        "Review selected text and timing.\nPress Ctrl+Enter while typing to apply immediately."
    ),
    "split": tr(
        "Split one cue into two.\nIn the preview, set the text break and the second cue's start time."
    ),
    "merge": tr(
        "Merge checked cues.\nCheck text and start and end times in the preview."
    ),
    "swap": tr("Swap with a neighboring cue. Preview affected lines and times first."),
    "move": tr("Shift selected cues equally, preserving their durations."),
    "delete": tr("Check how deletion affects selected cues and links before deleting."),
    "pan-left": tr("View the preceding spectrum range without seeking."),
    "pan-right": tr("View the next spectrum range without seeking."),
    "zoom-out": tr("Zoom out to show twice the duration."),
    "zoom-in": tr("Zoom in for finer timing."),
    "follow": tr("Scroll the timeline to keep the playhead visible."),
    "listen": tr("Play the selection once. · F8"),
    "repeat": tr("Loop only the selection. Stop with F9."),
    "new-range": tr("Use the selection as the start and end of a new cue."),
    "register": tr("Register the comment. · Ctrl+Enter\nPress Ctrl+S to save."),
    "revise": tr("Edit an unsaved comment in the input field."),
    "reset": tr("Redefine the selected comment range."),
    "lock-target": tr("Keep comment target and time while navigating."),
    "return": tr("Cancel target changes and restore the previous target."),
    "pin": tr("Keep showing this item in the list and timeline after processing."),
    "unpin": tr("Return to normal visibility rules."),
    "archive": tr("Archive on this computer. Pending decisions are kept."),
    "restore": tr("Restore from archive with its original status."),
    "confirm-next": tr(
        "Check this result and move to the next unchecked comment. Find it again in All records."
    ),
    "confirm": tr("Mark checked on this device without changing the decision."),
    "follow-up": tr(
        "Review the previous decision and target and add a comment. Register and save with Ctrl+S."
    ),
    "compare": tr(
        "Compare this target first. See other edits from the same save under All changes."
    ),
    "record": tr(
        "Record your choice and comments. Save with Ctrl+S to share with the agent."
    ),
    "hold": tr("Put this on hold. No need to guess when unsure."),
    "reveal": tr("Finish the first listen and reveal subtitles and possible answers."),
    "list": tr("Keep your draft reply and return to the review list."),
    "next": tr("Open the next item matching the current filter."),
    "loop": tr("Loop or stop the selected range. · F9"),
    "listen-range": tr("Play just this range once."),
    "play-range": tr("Play the requested range. · F8"),
    "stop": tr("Loop the requested range. · F9"),
    "read": tr("Mark this notice as read on this computer."),
    "unread": tr("Show as a new notice again."),
    "cancel": tr("Cancel without applying changes."),
    "apply": tr("Apply the changes shown."),
    "close": tr("Close this window."),
}


class Hints:
    def setup_hints(self, root):
        bar = row(root)
        restored = self.s.file.exists() and (
            not self.s.unit or self.s.dirty() or self.s.unfinished()
        )
        self.status = label(bar, tr("Draft restored") if restored else tr("Ready"))
        self.hint = label(bar)
        self.hint.set_visible(False)
        self.hint.add_css_class("muted")
        self.hint.set_xalign(1)
        self.drag_message = None

        # GTK omits insensitive children from ordinary event targets.
        def find(root, x, y):
            w = root.pick(x, y, Gtk.PickFlags.INSENSITIVE)
            while w and w != root:
                if w.get_tooltip_text():
                    return w
                w = w.get_parent()

        def motion(controller, x, y):
            if self.drag_message:
                return
            w = find(controller.get_widget(), x, y)
            self.show_hint(w.get_tooltip_text().splitlines()[0] if w else "")

        def disabled(widget, x, y, keyboard, tip):
            if keyboard or self.drag_message:
                return False
            w = find(widget, x, y)
            if w and not w.is_sensitive():
                tip.set_text(w.get_tooltip_text())
                return True
            return False

        root.set_has_tooltip(True)
        root.connect("query-tooltip", disabled)
        controller = Gtk.EventControllerMotion()
        controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        controller.connect("motion", motion)
        controller.connect("leave", lambda *_: self.show_hint(self.drag_message or ""))
        root.add_controller(controller)
        self.body.set_tooltip_text(
            tr("Ctrl+Enter applies the text. Select Review changes to preview.")
        )
        self.note_tab.set_tooltip_text(TIPS["comments"])
        self.global_notes.set_tooltip_text(
            tr("View comments for a project or language as a whole.")
        )
        self.watch_mode.set_tooltip_text(
            tr("Hide editing controls to enlarge video or return to editing.")
        )
        self.seekbar.set_tooltip_text(tr("Click or drag to seek."))
        self.scope.set_tooltip_text(
            tr(
                "Comment target · Selected dialogue, range, position, language or entire project"
            )
        )
        self.channel.set_tooltip_text(
            tr(
                "Spectrum audio · mono mixes channels, c0 and c1 select the first and second."
            )
        )
        self.snap.set_tooltip_text(
            tr(
                "Snap to playhead and nearby cue edges.\nHold Alt while dragging to disable temporarily."
            )
        )
        self.shared.set_tooltip_text(
            tr(
                "Adjust touching cue edges together.\nMoving one end moves the next start too."
            )
        )
        self.scope_filter.set_tooltip_text(
            tr("Find comments by cue, range, position, track or project.")
        )
        self.state_filter.set_tooltip_text(
            tr("Filter active work, completed records and archives.")
        )
        self.mail_filter.set_tooltip_text(tr("Find requests and notices by status."))
        self.cancel_note.set_tooltip_text(tr("Cancel the comment in progress. · Esc"))
        self.range_tools.set_tooltip_text(
            tr("Listen to the selection or use it for a cue or comment.")
        )

    def show_hint(self, message):
        if self.hint.get_text() != message:
            self.hint.set_text(message)
            self.hint.set_visible(bool(message))

    def cue_tips(self, n):
        rules = [
            (self.split_cue, "split", 1),
            (self.merge_cue, "merge", 2),
            (self.swap_cue, "swap", 1),
            (self.delete_cue, "delete", 0),
            (self.move_cue, "move", 0),
            (self.edit_cue, "edit", 1),
            (self.new_cue, "add", 0),
        ]
        for w, caption, count in rules:
            tip = TIPS[caption]
            if not w.get_sensitive():
                if self.pending and w != self.edit_cue:
                    reason = tr("Apply or undo pending changes first.")
                elif count == 2:
                    reason = tr("Check or Ctrl+click at least two cues.")
                elif count == 1 and n != 1:
                    reason = tr("Select only one cue.")
                elif not n:
                    reason = tr("Select a cue first.")
                else:
                    reason = tr("No neighboring cue to swap with.")
                tip = reason + "\n" + tip
            w.set_tooltip_text(tip)

    def pointer_hint(self, x, y):
        if self.blind:
            return tr(
                "Blind listening active. Reveal candidates before adjusting cues."
            )
        if y < 20:
            return tr("Drag horizontally to pan.")
        if self.interval_selection and y < self.lane_top:
            for name, ms in zip((tr("Start"), tr("Quit")), self.interval_selection):
                if abs(x - self.x(ms)) <= 10:
                    return tr("Selection {name} · {value} · Drag to adjust").format(
                        name=name, value=stamp(ms)
                    )
        hit = self.edge_at(x, y)
        if block := self.block_at(x, y):
            i, c, kind = block
            if i != self.track.get_active():
                return tr("Click to switch editing language, then drag to adjust.")
            if self.pending:
                return tr("Apply or undo the cue in progress.")
            if kind == "move":
                return tr(
                    "Ctrl+click toggles · Shift+click selects range · Drag to move together"
                )
            hit = c, kind
        if hit:
            c, kind = hit
            name, ms = (
                (tr("Start"), bounds(c)[0])
                if kind == "left"
                else (tr("Quit"), bounds(c)[1])
            )
            return tr(
                "Adjust {name} · Current {value}\nDrag to adjust · Shift for new range · Alt disables snapping"
            ).format(name=name, value=stamp(ms))
        return tr(
            "Click to seek · Drag to select · Shift for new range · Middle button or Space to pan · Wheel to zoom"
        )

    def drag_hint(self, delta=None):
        self.drag_message = None
        if delta is not None and self.touch[1]:
            cue, kind = self.touch[1]
            a, b = bounds(cue)
            old = b if kind == "right" else a
            name = {"move": tr("Shift"), "left": tr("Start"), "right": tr("Quit")}[kind]
            length = (
                b - a + (delta if kind == "right" else -delta if kind == "left" else 0)
            )
            self.drag_message = tr(
                "{name} {value} → {value3} {delta} ms · Duration {value5} s"
            ).format(
                name=name,
                value=stamp(old),
                value3=stamp(old + delta),
                delta=f"{delta:+d}",
                value5=f"{length / 1000:g}",
            )
        self.show_hint(self.drag_message or "")

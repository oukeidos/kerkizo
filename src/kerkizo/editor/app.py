import argparse
import json
import math
import traceback
from concurrent.futures import ThreadPoolExecutor

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from pathlib import Path

from gi.repository import Gdk, GLib, Gtk, Pango

from ..formats import bounds, display_count, displayed, encode, export, text, uid
from ..i18n import OPTIONS, option, tr
from ..quality import DEFAULT
from ..store import stamp as media_stamp
from . import local
from .comment_lane import CommentLane, intervals
from .comments import Comments, track_label
from .cue_preview import CuePreview
from .diagnostics import describe as diagnostic
from .gestures import Gestures
from .hints import Hints
from .inbox import Inbox
from .player import NORMAL_BUFFER, Player, change_buffer
from .save_job import SaveJob
from .session import Session, normalize_newlines
from .style import style
from .targets import SCOPES, scope_of
from .timeline import Timeline
from .timing import raw_time, time_entry, timestamp
from .updates import Updates
from .virtual import VirtualCues, play_marker
from .widgets import (
    button,
    center_on,
    combo,
    entry,
    icon_button,
    label,
    popover,
    put,
    row,
    scroll,
    stamp,
    string,
)

_writers = ThreadPoolExecutor(max_workers=2, thread_name_prefix="kerkizo-save")


_followups = ThreadPoolExecutor(max_workers=1, thread_name_prefix="kerkizo-draft")


class Editor(Hints, Updates, Gestures, Timeline, Inbox, Comments, CommentLane):
    def __init__(self, opt, desktop=None, *, session=None):
        self.desktop = desktop
        self.smoking = opt.smoke
        if session is None and opt.unit:
            opt.desktop = True
        self.s = Session(opt) if session is None else session
        self.committing = False
        self.repeat_save = False
        self.hold_frame = False
        if self.s.longform():
            _writers.submit(lambda: None)
        self.ui = self.s.ui
        cfg = local.read() if desktop else {}
        self.win = Gtk.ApplicationWindow(
            application=desktop,
            title="Kerkizo   /   "
            + str(
                self.s.unit
                or self.s.path
                or self.s.original
                or self.s.media
                or tr("New work")
            ),
            default_width=cfg.get("width", 1280),
            default_height=cfg.get("height", 850),
        )
        style(self.win)
        self.loop = GLib.MainLoop()
        self.win.connect("close-request", self.close)
        root = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=5,
            margin_start=10,
            margin_end=10,
            margin_top=8,
            margin_bottom=8,
        )
        # Overlapping cue lanes can make the content taller than a laptop screen.
        self.workspace_scroll = Gtk.ScrolledWindow()
        self.workspace_scroll.set_child(root)
        self.workspace_box = root
        self.win.set_child(self.workspace_scroll)
        self.compact = False
        self.player = Player(self.s.media, opt.smoke) if self.s.media else None
        self.at = self.ui.get("at", 0)
        self.playhead = None
        self.frame_callback = None
        self.tile_window = None
        self.next_legend = 0
        self.mini_at = None
        self.ready = False
        self.blind = False
        self.busy = True
        self.preedit = set()
        self.external_change = False
        self.refreshing = False
        self.changed = False
        self.spec = None
        self.job = None
        self.start = self.ui.get("start", 0)
        self.zoom = self.ui.get("zoom", cfg.get("zoom", 200))
        self.review = None
        self.index = 0
        self.selection = self.ui.get("selection", [])
        self.anchor = self.ui.get("anchor")
        self.pending = self.ui.get("pending")
        self.touch = None
        self.drag_x = None
        self.hits = []
        self.closed = False
        self.failed_tiles = set()
        self.following = True
        self.visible_tiles = []
        self.wanted = []
        self.subfiles = []
        self.cached_specs = {}
        top = row(root)
        top.add_css_class("workbar")
        self.watch_mode = Gtk.ToggleButton(label=tr("Enlarge video"))
        self.watch_mode.set_visible(bool(self.player))
        self.watch_mode.connect("toggled", lambda *_: self.switch())
        icon_button(
            top,
            "edit-undo",
            tr("Undo subtitle edit · Ctrl+Z"),
            lambda: self.guard(lambda: self.undo(False)),
        )
        self.redo_button = icon_button(
            top,
            "edit-redo",
            tr("Redo subtitle edit · Ctrl+Y"),
            lambda: self.guard(lambda: self.undo(True)),
        )
        self.info = label(top)
        self.global_notes = self.btn(top, "", self.notelist)
        self.global_notes.add_css_class("notes")
        self.conflict_button = self.btn(
            top, tr("View copy"), self.conflicts, tip="read-copy"
        )
        self.conflict_button.set_visible(
            bool(self.s.conflict or any(self.s.cache.glob("conflict-*.json")))
        )
        self.save_state = label(top, "")
        if self.s.unit:
            self.save_state.set_text(tr("Editing"))
            self.save_state.set_tooltip_text(
                tr(
                    "Ctrl+S only saves. Check unfinished input and close with Ctrl+W to release the lock."
                )
            )
        self.save_state.set_hexpand(False)
        self.save_state.add_css_class("muted")
        top.append(self.watch_mode)
        help_btn, help_box = popover(top, tr("Help"))
        help_btn.set_tooltip_text(tr("Show keyboard shortcuts · F1"))
        self.btn(help_box, tr("Keyboard shortcuts"), self.help_keys, tip="keys")
        self.save_button = self.btn(
            top,
            tr("Save"),
            lambda: self.files.save() if self.desktop else self.commit(),
        )
        self.save_button.set_visible(bool(desktop or self.s.unit))
        self.save_button.set_tooltip_text(
            tr(
                "Save project · Ctrl+S\nSave subtitles, locks, registered comments and recorded answers. Unfinished input stays in drafts."
            )
            if self.s.unit
            else tr("Save current work to a file · Ctrl+S")
        )
        self.save_button.add_css_class("suggested-action")
        self.pane = Gtk.Paned(
            orientation=Gtk.Orientation.HORIZONTAL,
            vexpand=True,
            position=self.ui.get("pane", cfg.get("pane", 720)),
        )
        root.append(self.pane)
        self.pic = Gtk.Picture(can_shrink=True)
        self.media_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.pane.set_start_child(self.media_box)
        self.pane.set_shrink_start_child(False)
        self.pic.set_vexpand(True)
        self.pic.set_size_request(-1, 100)
        self.video = Gtk.Overlay(vexpand=True, visible=bool(self.player))
        self.video.set_child(self.pic)
        self.retry_media = Gtk.Button(
            label=tr("Playback failed. Check the file and audio output, then retry."),
            halign=Gtk.Align.CENTER,
            valign=Gtk.Align.CENTER,
            visible=False,
            tooltip_text=tr("Reopen this file, keeping edits and playback position."),
        )
        self.retry_media.connect("clicked", lambda *_: self.guard(self.retry_playback))
        self.video.add_overlay(self.retry_media)
        self.reset_startup()
        overlay = Gtk.Box(
            spacing=4,
            halign=Gtk.Align.END,
            valign=Gtk.Align.START,
            margin_end=6,
            margin_top=5,
        )
        self.sub_menu, subbox = popover(overlay, icon="media-view-subtitles-symbolic")
        self.sub_menu.set_tooltip_text(tr("Video subtitles"))
        self.sub_menu.get_popover().add_css_class("subtitle-menu")
        self.sub_mode = self.ui.get(
            "sub_mode", 3 if "presentation" in self.s.state else 0
        )
        self.sub_choices = []
        for mode, title in enumerate(
            (
                tr("Editing language"),
                tr("Both languages"),
                tr("Hidden"),
                tr("ASS · Compare source"),
                tr("SRT · Compare source"),
            )
        ):
            choice = self.btn(subbox, title, lambda i=mode: self.choose_subtitles(i))
            line = Gtk.Box(spacing=8)
            line.append(Gtk.Image.new_from_icon_name("object-select-symbolic"))
            line.append(Gtk.Label(label=title, xalign=0))
            choice.set_child(line)
            self.sub_choices.append((choice, line.get_first_child()))
        self.japanese = Gtk.Label(
            halign=Gtk.Align.CENTER,
            valign=Gtk.Align.CENTER,
            wrap=True,
            max_width_chars=42,
            visible=False,
            can_target=False,
        )
        self.video.add_overlay(self.japanese)
        self.show_japanese = Gtk.CheckButton(
            label=tr("Japanese source overlay · Review only")
        )
        subbox.append(self.show_japanese)
        self.show_japanese.connect(
            "toggled",
            lambda w: (
                self.choose_subtitles(3)
                if w.get_active() and self.sub_mode < 3
                else self.subtitles()
            ),
        )
        from .position import Placement

        self.placement = Placement(self, subbox)
        self.video.add_overlay(overlay)
        self.mark_subtitles()
        icon_button(
            overlay,
            "view-fullscreen",
            tr("Full screen"),
            lambda: (
                self.win.unfullscreen()
                if self.win.is_fullscreen()
                else self.win.fullscreen()
            ),
        )
        self.media_box.append(self.video)
        self.pic.set_visible(bool(self.player))
        self.side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.pane.set_end_child(self.side)
        self.pane.set_shrink_end_child(False)
        self.media_box.add_css_class("panel")
        self.pic.add_css_class("video")
        self.side.add_css_class("panel")
        self.compare_label = Gtk.Label(
            xalign=0, yalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR
        )
        # Reserve three lines independently of the cues at the playhead.
        self.compare_scroll = scroll(self.side, self.compare_label, 0)
        line = self.compare_label.create_pango_layout(tr("Linked source"))
        self.compare_scroll.set_min_content_height(3 * line.get_pixel_size()[1])
        self.compare_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.compare_scroll.set_visible(False)
        self.tab_bar = row(self.side)
        self.tab_bar.add_css_class("tabs")
        self.cue_tab = self.btn(
            self.tab_bar, tr("Cues"), self.show_selection, tip="cue-list"
        )
        self.cue_tab.set_tooltip_text(tr("Open cue list and return to selection"))
        self.highlight_id = self.highlight_timer = None
        self.note_tab = self.btn(
            self.tab_bar, tr("Comments"), self.notelist, tip="comments"
        )
        self.note_tab.add_css_class("notes")
        self.pages = Gtk.Stack(vexpand=True, vhomogeneous=False, hhomogeneous=True)
        self.side.append(self.pages)
        self.cue_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        self.pages.add_named(self.cue_page, "cues")
        self.cue_tab.add_css_class("current")
        self.find = Gtk.SearchEntry(placeholder_text=tr("Find text"))
        self.cue_dialog = None
        search = row(self.cue_page)
        if self.s.unit:
            from .add_track import TrackSelector

            self.track = TrackSelector(
                search, self.s.state["tracks"], self.ui.get("track", 0)
            )
        else:
            self.track = combo(
                search,
                [track_label(t) for t in self.s.state["tracks"]],
                self.ui.get("track", 0),
            )
        self.track.set_tooltip_text(tr("Language to edit"))
        self.btn(search, tr("Edit at playhead"), self.active_edit).set_tooltip_text(
            tr("Pause and edit the cue at the playhead")
        )
        self.follow_cues = Gtk.CheckButton(label=tr("Follow cues"))
        self.follow_cues.set_visible(bool(self.player))
        self.follow_cues.set_tooltip_text(
            tr(
                "Scroll to the current cue during playback, keeping selection and input."
            )
        )
        search.append(self.follow_cues)
        self.find.set_hexpand(True)
        search.append(self.find)
        self.new_cue = self.btn(
            search, tr("＋ New cue"), lambda: self.preview("add"), tip="add"
        )
        self.find.set_tooltip_text(tr("Search current track"))
        if self.s.longform():
            self.list = VirtualCues(self)
        else:
            self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.MULTIPLE)
            click = Gtk.GestureClick(button=1)
            click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
            click.connect("pressed", self.start_selection)
            self.list.add_controller(click)
        self.cue_scroll = scroll(self.cue_page, self.list, 72)
        self.cue_scroll.set_vexpand(True)
        self.time_fields = tm = row(self.cue_page)
        self.left = time_entry(self, tm, tr("Start"))
        self.right = time_entry(self, tm, tr("Quit"))
        self.duration_text = label(tm)
        self.duration_text.add_css_class("cue-accent")
        self.lock_checks = {}
        if self.s.unit:
            self.lock_menu, lock_box = popover(tm, tr("Cue protection"))
            self.lock_menu.set_tooltip_text(
                tr(
                    "Lock text, timing and layout separately. Save to the project with Ctrl+S."
                )
            )
            for key, title in (
                ("text", tr("Lock text")),
                ("timing", tr("Lock timing")),
                ("presentation", tr("Lock layout")),
            ):
                check = Gtk.CheckButton(label=title)
                check.connect(
                    "toggled",
                    lambda w, k=key: self.guard(
                        lambda: self.toggle_lock(k, w.get_active())
                    ),
                )
                lock_box.append(check)
                self.lock_checks[key] = check
            label(lock_box, tr("Save lock changes with Ctrl+S."))
        self.body = self.view(self.cue_page, 58)
        summary = row(self.cue_page)
        self.details = label(summary)
        self.details.add_css_class("muted")
        self.dialogue = combo(summary, [tr("Plain cue"), tr("Two speakers")])
        self.dialogue.set_tooltip_text(
            tr("Enter two lines to prefix each with a dash.")
        )
        self.output_menu, preview_box = popover(summary, tr("Output"))
        self.output_preview = Gtk.Label(xalign=0, wrap=True, max_width_chars=48)
        preview_box.append(self.output_preview)
        self.format_cues = self.btn(
            preview_box,
            tr("Auto-format selected two-line dialogue"),
            self.convert_dialogue,
        )
        self.output_menu.set_tooltip_text(
            tr(
                "Check display and reading speed. Convert two-line dashes only if output stays identical."
            )
        )
        self.edit_cue = self.btn(
            summary, tr("Edit text"), lambda: self.preview("edit"), tip="edit"
        )
        actions = row(self.cue_page)
        self.split_cue = self.btn(
            actions, tr("Split"), lambda: self.action("split"), tip="split"
        )
        self.merge_cue = self.btn(
            actions, tr("Merge"), lambda: self.action("merge"), tip="merge"
        )
        self.swap_cue = self.btn(
            actions, tr("Reorder"), lambda: self.action("swap"), tip="swap"
        )
        self.move_cue = self.btn(
            actions, tr("Shift"), lambda: self.action("move"), tip="move"
        )
        self.delete_cue = self.btn(
            actions, tr("Delete"), lambda: self.action("delete"), tip="delete"
        )
        self.delete_cue.set_hexpand(True)
        self.delete_cue.set_halign(Gtk.Align.END)
        self.delete_cue.add_css_class("cue-delete")
        self.cue_hint = label(self.cue_page)
        self.cue_hint.add_css_class("muted")
        self.playbar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        self.media_box.append(self.playbar)
        self.playbar.set_visible(bool(self.player))
        self.region = None
        bar = row(self.playbar)
        self.clock = label(bar, "00:00.000")
        self.clock.set_hexpand(False)
        self.seekbar = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, 0, max(self.length(), 1), 1
        )
        self.seekbar.set_hexpand(True)
        self.seekbar.set_draw_value(False)
        self.seekbar.connect("change-value", self.slide)
        bar.append(self.seekbar)
        self.duration = Gtk.Label(label=stamp(self.length()))
        bar.append(self.duration)
        bar = row(self.playbar)
        self.backward = self.btn(bar, "", lambda: self.jump(-1))
        self.play_button = self.btn(bar, "▶", self.toggle_play)
        self.play_button.add_css_class("suggested-action")
        self.play_button.set_tooltip_text(tr("Play / Pause · Space or F7"))
        self.forward = self.btn(bar, "", lambda: self.jump(1))
        self.interval = combo(
            bar,
            [
                tr("1 frame"),
                tr("0.1 s"),
                tr("0.5 s"),
                tr("1 s"),
                tr("2 s"),
                tr("5 s"),
                tr("10 s"),
            ],
            3,
        )
        self.interval.set_tooltip_text(tr("Seek step · ← →"))
        self.interval.connect("changed", self.interval_changed)
        self.interval_changed(self.interval)
        self.btn(bar, tr("Last 2 s"), self.replay).set_tooltip_text(
            tr("Play previous two seconds · F6")
        )
        self.btn(bar, tr("Listen"), self.listen, tip="listen").set_tooltip_text(
            tr("Play selection once · F8")
        )
        self.loop_button = self.btn(bar, tr("Loop range"), self.repeat, tip="loop")
        self.loop_button.set_tooltip_text(tr("Loop / Stop · F9"))
        label(bar)
        speed = combo(bar, ["0.5×", "0.75×", "1×", "1.25×", "1.5×"], 2)
        speed.set_tooltip_text(tr("Speed"))
        speed.connect(
            "changed",
            lambda w: self.guard(
                lambda: self.player.cmd("set", "speed", w.get_active_text()[:-1])
            ),
        )
        gear, settings = popover(bar, icon="emblem-system-symbolic")
        gear.set_tooltip_text(tr("Adjust playback padding and spectrum height."))
        label(settings, tr("Cue playback padding (ms)"))
        self.pad = entry(settings, cfg.get("pad", 1000), 6)
        self.setup_inbox()
        self.setup_comments()
        note_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        self.pages.add_named(note_page, "notes")
        self.setup_filters(note_page)
        self.note_rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        self.note_scroll = scroll(note_page, self.note_rows, 160)
        self.note_scroll.set_vexpand(True)
        actions = row(note_page)
        self.note_count = label(actions)
        self.note_sort = combo(
            actions,
            [tr("Video order"), tr("Reverse order")]
            + ([tr("Latest results")] if self.s.unit else []),
        )
        self.note_sort.set_tooltip_text(
            tr("Sort regardless of save state. Track and project comments appear last.")
        )
        self.note_sort.connect("changed", lambda *_: self.guard(self.render_notes))
        self.note_count.add_css_class("muted")
        self.tools = row(root)
        for title, f in [
            ("←", lambda: self.pan(-1)),
            ("→", lambda: self.pan(1)),
            ("−", lambda: self.scale(0.5)),
            ("+", lambda: self.scale(2)),
        ]:
            self.btn(self.tools, title, f)
        self.follow_button = self.btn(
            self.tools,
            tr("✓ Follow playback"),
            lambda: self.follow(not self.following),
            tip="follow",
        )
        span = combo(
            self.tools,
            [
                tr("Time range"),
                tr("Show 2 s"),
                tr("Show 4 s"),
                tr("Show 8 s"),
                tr("Show 12 s"),
                tr("Show 24 s"),
                tr("Show 60 s"),
                tr("Show all"),
            ],
        )

        def fit(w):
            i = w.get_active()
            if i:
                self.fit([None, 2, 4, 8, 12, 24, 60, 0][i])
                w.set_active(0)

        span.set_tooltip_text(tr("Choose the duration shown in the spectrum."))
        span.connect("changed", fit)
        self.channel = combo(self.tools, ["mono", "c0", "c1"])
        self.channel.connect("changed", lambda *_: self.analyze())
        self.shared = Gtk.CheckButton(label=tr("Link edges"))
        self.shared.set_active(bool(self.ui.get("shared")))
        self.shared.connect("toggled", self.change_binding)
        self.shared.set_tooltip_text(
            tr("Adjust touching edges of adjacent cues together")
        )
        self.snap = Gtk.CheckButton(label=tr("Snap"))
        self.snap.set_tooltip_text(
            tr("Snap to playhead or adjacent cues. Hold Alt to bypass.")
        )
        self.tools.append(self.snap)
        self.tools.append(self.shared)
        self.marker_settings()
        self.legend = label(self.tools, tr("0–8 kHz · Drag edges or move cues"))
        self.spectrum_height = max(60, min(260, cfg.get("spectrum_height", 86)))
        label(settings, tr("Spectrum height"))
        size = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 60, 260, 2)
        size.set_value(self.spectrum_height)
        size.set_draw_value(True)
        size.connect(
            "value-changed", lambda w: self.resize_spectrum(round(w.get_value()))
        )
        settings.append(size)
        self.canvas = Gtk.DrawingArea(content_height=180)
        self.canvas.set_focusable(True)
        root.append(self.canvas)
        self.canvas.set_has_tooltip(True)
        self.canvas.connect("query-tooltip", self.marker_tip)
        self.mini = Gtk.DrawingArea(content_height=32)
        root.append(self.mini)
        self.mini.set_draw_func(self.draw_mini)
        self.mini.set_tooltip_text(tr("Overview · Click to seek, drag to pan"))
        mini_drag = Gtk.GestureDrag()
        for event, callback in [
            ("begin", self.mini_begin),
            ("update", self.mini_pan),
            ("end", self.mini_end),
        ]:
            mini_drag.connect("drag-" + event, callback)
        self.mini.add_controller(mini_drag)
        self.canvas.connect("resize", lambda *_: self.analyze())
        self.canvas.set_draw_func(self.draw)
        self.setup_gestures()
        self.setup_hints(root)
        self.status.add_css_class("muted")
        self.track_handler = self.track.connect(
            "changed", lambda *_: self.guard(self.change_track)
        )
        self.lasttrack = self.track.get_active()
        self.find.connect("search-changed", lambda *_: self.populate())
        if isinstance(self.list, Gtk.ListBox):
            self.list.connect(
                "selected-rows-changed", lambda *_: self.guard(self.select)
            )
        for w in [self.left, self.right]:
            w.connect("changed", self.typing)
        self.body.get_buffer().connect("changed", self.typing)
        self.note.get_buffer().connect("changed", self.typing)
        self.dialogue.connect("changed", self.typing)
        self.switch()
        self.refresh()
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.shortcut)
        keys.connect("key-released", self.release_key)
        self.win.connect(
            "notify::is-active",
            lambda w, _: (
                setattr(self, "space_pan", False) if not w.is_active() else None
            ),
        )
        self.win.add_controller(keys)
        self.pointer_x = None
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", self.track_pointer)
        motion.connect("motion", self.track_pointer)
        motion.connect("leave", lambda *_: self.track_pointer(None, None, None))
        self.canvas.add_controller(motion)
        wheel = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL)
        wheel.connect("scroll", self.wheel)
        self.canvas.add_controller(wheel)
        self.busy = True
        put(self.note, self.ui.get("note", ""))
        if self.pending:
            self.loadform(self.pending)
            self.update_pending()
        self.busy = False
        self.update_pin()
        if self.s.missing:
            self.status.set_text(
                tr("Video missing or fingerprint mismatch. Relink from File.")
            )
        if self.s.conflict:
            self.status.set_text(
                tr("Base changed · Previous draft kept ") + str(self.s.conflict)
            )
        elif self.s.recovery_message:
            self.status.set_text(self.s.recovery_message)
        if desktop:
            from .actions import Actions

            self.files = Actions(self, top)
            desktop.enable_drop(self.win)
            if cfg.get("maximized"):
                self.win.maximize()
        self.win.present()
        self.timers = [
            GLib.timeout_add(20, self.tick),
            GLib.timeout_add(500, self.flush, True),
        ]
        GLib.timeout_add(250, lambda: False if self.closed else self.analyze())
        if opt.smoke:
            GLib.timeout_add(1200, lambda: False if self.closed else self.smoke())

    def conflicts(self):
        if self.blind:
            raise ValueError(tr("Reveal candidates first"))
        if self.external_change:
            self.protect_changes()
            return self.reopen(compare=True)
        options = sorted(
            self.s.cache.glob("conflict-*.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if not options:
            raise ValueError(tr("No saved copies"))
        w = Gtk.Window(
            title=tr("View copy · Copy what you need"),
            modal=True,
            transient_for=self.win,
            default_width=760,
            default_height=420,
        )
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        chooser = Gtk.DropDown.new_from_strings([p.name for p in options])
        box.append(chooser)
        view = Gtk.TextView(editable=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        sw = Gtk.ScrolledWindow(vexpand=True)
        sw.set_child(view)
        box.append(sw)

        def show(*_):
            try:
                value = self.copy_text(options[chooser.get_selected()])
            except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
                value = tr("Cannot read copy · ") + diagnostic(exc)
            put(view, value)

        chooser.connect("notify::selected", show)
        show()
        w.set_child(box)
        w.present()
        return w, view

    def copy_text(self, path):
        old = json.loads(path.read_bytes())
        new = self.s.state

        def index(s):
            return {c["cue_id"]: c for t in s["tracks"] for c in t["cues"]}

        a, b = index(old["state"]), index(new)

        def desc(c):
            return f"{bounds(c)}  {text(c)}" if c else tr("None")

        lines = [
            str(path),
            str(old["base"]["revision_id"]) + " → " + str(new["revision_id"]),
        ]
        for k in sorted(a.keys() | b.keys()):
            if a.get(k) != b.get(k):
                lines.append(f"{k}   {desc(a.get(k))} → {desc(b.get(k))}")
        lines.extend(tr("Note · ") + n["memo"] for n in old["notes"])
        ui = old["ui"]
        if ui.get("pending"):
            lines.append(tr("Unapplied text · ") + str(ui["pending"]))
        for key, fields in old["state"].get("protection_changes", {}).items():
            lines.append(
                tr("Lock change · {key} · {fields}").format(key=key, fields=fields)
            )
        if ui.get("note", "").strip():
            lines.append(tr("Unfinished comment · ") + ui["note"])
        if ui.get("followup"):
            lines.append(tr("Follow-up draft · ") + ui["followup"]["text"])
        lines.extend(self.copy_replies(ui))
        return "\n".join(lines)

    def shortcut(self, _, key, code, mods):
        focus = self.win.get_focus()
        if self.preedit or self.sub_menu.get_popover().get_mapped():
            return False
        if (
            self.blind
            and key in (Gdk.KEY_Up, Gdk.KEY_Down, Gdk.KEY_z, Gdk.KEY_y)
            and mods & (Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.CONTROL_MASK)
        ):
            return True
        if key == Gdk.KEY_F5 and self.s.unit:
            self.check_updates(True)
            return True
        if self.player and not mods & (
            Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.CONTROL_MASK
        ):
            fn = {
                Gdk.KEY_F6: self.replay,
                Gdk.KEY_F7: self.toggle_play,
                Gdk.KEY_F8: self.listen,
                Gdk.KEY_F9: self.repeat,
            }.get(key)
            if fn:
                self.guard(fn)
                return True
        if isinstance(focus, (Gtk.TextView, Gtk.Editable)) or (
            focus and focus.get_ancestor(Gtk.ComboBox)
        ):
            return False
        if key == Gdk.KEY_Escape and (self.touch or self.interval_selection):
            if self.touch:
                self.cancel_drag()
            else:
                self.clear_span()
            return True
        if key == Gdk.KEY_F1:
            self.help_keys()
            return True
        if key == Gdk.KEY_c and not mods & (
            Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK
        ):
            self.note.grab_focus()
            return True
        if mods & Gdk.ModifierType.CONTROL_MASK and key in (Gdk.KEY_z, Gdk.KEY_y):
            self.guard(lambda: self.undo(key == Gdk.KEY_y))
        elif mods & Gdk.ModifierType.ALT_MASK and key in (Gdk.KEY_Up, Gdk.KEY_Down):
            self.guard(lambda: self.action("up" if key == Gdk.KEY_Up else "down"))
        elif (
            key in (Gdk.KEY_Up, Gdk.KEY_Down)
            and not mods & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK)
            and not self.watch_mode.get_active()
            and self.pages.get_visible_child_name() == "cues"
        ):
            self.guard(lambda: self.neighbor(-1 if key == Gdk.KEY_Up else 1))
        elif key == Gdk.KEY_space:
            if not self.space_pan:
                self.space_pan = True
                self.pan_used = False
        elif key in (Gdk.KEY_comma, Gdk.KEY_period) and mods & (
            Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK
        ):
            return False
        elif self.player and key in (
            Gdk.KEY_Left,
            Gdk.KEY_Right,
            Gdk.KEY_comma,
            Gdk.KEY_period,
        ):
            delta = (
                0
                if key in (Gdk.KEY_comma, Gdk.KEY_period)
                else 100
                if mods & Gdk.ModifierType.SHIFT_MASK
                else 5000
                if mods & Gdk.ModifierType.CONTROL_MASK
                else None
            )
            self.guard(
                lambda: self.jump(
                    -1 if key in (Gdk.KEY_Left, Gdk.KEY_comma) else 1, delta
                )
            )
        else:
            return False
        return True

    def track_pointer(self, controller, x, y):
        self.pointer_x = x
        if x is not None:
            self.canvas.set_cursor_from_name(self.pointer_shape(x, y))

    def wheel(self, controller, dx, dy):
        # A scroll event may have no position. Motion reports canvas coordinates.
        if not dy or self.touch:
            return False
        px = (
            self.pointer_x
            if self.pointer_x is not None
            else self.canvas.get_width() / 2
        )
        anchor = self.start + px * 1000 / self.zoom
        self.zoom = min(4000, max(0.1, self.zoom * (1.25 if dy < 0 else 0.8)))
        self.move_view(anchor - px * 1000 / self.zoom)
        return True

    def btn(self, b, s, f, *, tip=None):
        return button(b, s, lambda: self.guard(f), tip=tip)

    def guard(self, f):
        if self.closed or self.preedit:
            return
        try:
            f()
        except Exception as e:
            self.status.set_text(diagnostic(e))
            traceback.print_exc()

    def view(self, parent, height):
        v = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=5, left_margin=7)
        scroll(parent, v, height)
        v.connect(
            "preedit-changed",
            lambda w, s: self.preedit.add(w) if s else self.preedit.discard(w),
        )
        keys = Gtk.EventControllerKey()

        def press(controller, key, code, mods):
            # Do not capture the widget that owns this controller.
            is_note = controller.get_widget() == self.note
            if key == Gdk.KEY_Escape and is_note and not self.preedit:
                self.cancel_composing()
                return True
            if (
                key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter)
                and mods & Gdk.ModifierType.CONTROL_MASK
            ):
                if not self.preedit:
                    self.guard(self.addnote if is_note else lambda: self.action("edit"))
                return True
            return False

        keys.connect("key-pressed", press)
        v.add_controller(keys)
        return v

    def length(self):
        if self.player:
            return self.s.limit
        # Without a media duration, comments can extend beyond the last cue.
        end = max(6000, self.at, *self.ui.get("bookmarks", []))
        for track in self.s.state["tracks"]:
            if track["cues"]:
                end = max(end, self.s.cue_index(track["cues"]).ends[-1])
        for note in self.s.notes + ([self.anchor] if self.anchor else []):
            for _, stop in intervals(note):
                end = max(end, stop)
        return end

    def current(self):
        return self.s.state["tracks"][self.track.get_active()]

    def selected(self):
        return self.s.cue_index(self.current()["cues"]).selected(self.selection)

    def form(self):
        return [
            raw_time(self.left),
            raw_time(self.right),
            normalize_newlines(string(self.body)),
            bool(self.dialogue.get_active()),
        ]

    def loadform(self, data):
        l, r, s, d = data
        self.left.set_text(timestamp(l))
        self.right.set_text(timestamp(r))
        put(self.body, s)
        self.dialogue.set_active(int(d))

    def change_binding(self, *_):
        self.changed = True

    def update_pending(self):
        # An empty insertion range is just a selection. Clearing an existing
        # cue's text, on the other hand, is still an edit to protect.
        form = self.form()
        self.pending = form if self.selection or form[2] else None
        if len(self.selection) == 1 and (sel := self.selected()):
            c = sel[0]
            l, r = bounds(c)
            if form == [str(l), str(r), text(c), c["layout"] == "dialogue"]:
                self.pending = None
        self.cue_controls()

    def typing(self, w):
        if self.busy:
            return
        if w == self.note.get_buffer():
            if not string(self.note).strip():
                self.release_empty()
            elif not self.anchor:
                self.guard(lambda: self.retarget(automatic=True))
            self.update_pin()
        else:
            self.update_pending()
        self.changed = True

    def draft_finished(self, job):
        if self.closed or self.s.draft_job is not job:
            return False
        try:
            self.s.finish_draft()
            if not self.changed and not self.external_change:
                self.show_saved()
        except Exception as exc:
            self.changed = True
            self.save_state.set_text(tr("Draft save failed"))
            self.status.set_text(diagnostic(exc))
            if self.s.conflict:
                self.conflict_button.set_visible(True)
        return False

    def capture_ui(self):
        self.ui.update(
            at=self.at,
            track=self.track.get_active(),
            selection=self.selection,
            scope=list(SCOPES).index(scope_of(self.anchor))
            if self.anchor
            else self.scope.get_active(),
            note=string(self.note),
            anchor=self.anchor,
            pending=self.pending,
            shared=self.shared.get_active(),
            pane=self.pane.get_position(),
            zoom=self.zoom,
            start=self.start,
        )

    def flush(self, periodic=False):
        if self.preedit or (periodic and self.s.draft_job):
            return True
        if self.committing:
            if self.changed:
                self.capture_ui()
                job = self.save_job
                future = job.follow(self.s, _followups)
                if future is not None:
                    self.changed = False

                    def checked():
                        if self.save_job is job and future.exception():
                            self.changed = True
                            self.save_state.set_text(
                                tr("Could not log additional input for recovery")
                            )
                            self.status.set_text(diagnostic(future.exception()))
                        return False

                    future.add_done_callback(lambda _: GLib.idle_add(checked))
            return True
        if not self.changed and self.ui.get("at") != self.at and self.s.draft_hash:
            self.ui["at"] = self.at
            try:
                self.s.save_position()
            except Exception as exc:
                self.changed = True
                self.save_state.set_text(tr("Could not save position"))
                self.status.set_text(diagnostic(exc))
                if self.s.conflict:
                    self.conflict_button.set_visible(True)
            return True
        if self.changed or self.ui.get("at") != self.at:
            self.capture_ui()
            try:
                if periodic and self.background_save():
                    # Update GTK before the encoder starts competing for the GIL.
                    self.save_state.set_text(tr("Saving draft"))
                    job = self.s.queue_draft(_writers)
                    self.changed = False
                    job[1].add_done_callback(
                        lambda _: GLib.idle_add(
                            self.draft_finished, job, priority=GLib.PRIORITY_DEFAULT
                        )
                    )
                    return True
                self.s.save()
                self.changed = False
                self.show_saved()
            except Exception as e:
                self.save_state.set_text(tr("Draft save failed"))
                if self.s.conflict:
                    self.conflict_button.set_visible(True)
                self.status.set_text(tr("Save failed ") + diagnostic(e))
        return True

    def show_saved(self):
        if self.desktop:
            target = self.s.path or self.s.unit or self.s.original or self.s.media
            self.win.set_title(
                ("* " if self.s.dirty() else "")
                + (target.name if target else tr("New work"))
                + " — Kerkizo"
            )
        if self.s.saving:
            self.save_state.set_text(tr("Save interrupted · Ctrl+S to resume"))
        elif not self.external_change:
            draft = self.s.unfinished()
            self.save_state.set_text(
                tr("Draft autosaved")
                if self.s.dirty() or draft
                else tr("Saved · Still editing")
                if self.s.unit
                else tr("Saved")
                if self.s.path
                else ""
            )

    def close(self, *_):
        if self.committing or self.preedit:
            self.status.set_text(
                tr("Close after saving finishes")
                if self.committing
                else tr("Finish composing text before closing")
            )
            return True
        if not getattr(self, "discarding", False):
            self.changed = True
            self.flush()
            if self.changed and not getattr(self.s, "save_blocked", False):
                return True
            if (
                self.desktop
                and not getattr(self, "smoking", False)
                and (self.s.dirty() or self.s.unfinished())
            ):
                if not getattr(self, "question_close", None):
                    self.files.ask_close()
                return True
        if self.desktop:
            self.files.remember()
            try:
                local.layout(self)
            except (OSError, ValueError) as exc:
                self.status.set_text(diagnostic(exc))
            if not self.s.unit:
                self.s.discard()
        if self.s.desktop:
            try:
                if self.s.turn and not (
                    self.s.dirty() or self.s.unfinished() or self.s.saving
                ):
                    from .journal import close_commit

                    try:
                        close_commit(self.s)
                    except (OSError, ValueError, KeyError, TypeError) as exc:
                        if not getattr(self, "skip_commit", False):
                            self.skip_commit = True
                            self.status.set_text(
                                tr(
                                    "Commit failed. Saved work is safe. Close again to skip the commit. {exc}"
                                ).format(exc=diagnostic(exc))
                            )
                            return True
                self.s.release()
            except (OSError, ValueError) as exc:
                self.discarding = False
                self.status.set_text(tr("Could not release lock · ") + diagnostic(exc))
                return True
        if self.cue_dialog:
            self.cue_dialog.win.close()
        self.clear_highlight()
        self.closed = True
        self.stop_motion()
        self.job = None
        for timer in self.timers:
            GLib.source_remove(timer)
        if self.player:
            self.player.close()
        if getattr(self, "return_home", False):
            self.desktop.welcome()
        self.loop.quit()
        GLib.idle_add(self.release_view)
        return False

    def release_view(self):
        # GTK signal closures hold Python callbacks. Drop our widget references
        # after close-request has finished so the entire editor can be collected.
        self.disconnect_note_scroll()
        if self.desktop:
            for name in self.win.list_actions():
                self.win.remove_action(name)
        self.note_cards.clear()
        self.lock_checks.clear()
        self.marker_switches.clear()
        self.radios = {}
        self.placement.release()
        self.placement = None
        self.sub_choices.clear()
        self.cached_specs.clear()
        self.spec = None
        self.files = None
        for name, value in vars(self).items():
            if isinstance(value, Gtk.Widget):
                setattr(self, name, None)
        return False

    def reveal_row(self, index):
        if isinstance(self.list, VirtualCues):
            self.list.reveal(index)
        else:
            center_on(self.cue_scroll, self.list.get_row_at_index(index))

    def show_selection(self):
        selected = self.selected()
        if selected and not self.blind:
            self.reveal_cue(selected[0])
        else:
            self.show_tab("cues")

    def clear_highlight(self):
        if self.highlight_timer:
            GLib.source_remove(self.highlight_timer)
            self.highlight_timer = None
        if self.highlight_id:
            i = self.s.cue_index(self.visible).rank.get(self.highlight_id)
            if i is not None and (box := self.list.get_row_at_index(i).get_child()):
                box.remove_css_class("located")
            self.highlight_id = None

    def reveal_cue(self, cue):
        self.show_tab("cues")
        if self.find.get_text() and cue not in self.visible:
            self.find.set_text("")
            self.populate()
        i = self.s.cue_index(self.visible).rank.get(cue["cue_id"])
        if i is None:
            return
        self.clear_highlight()
        self.highlight_id = cue["cue_id"]
        if box := self.list.get_row_at_index(i).get_child():
            box.add_css_class("located")
        self.reveal_row(i)

        def expire():
            self.highlight_timer = None
            self.clear_highlight()
            if (
                self.follow_cues.get_active()
                and self.live_rows
                and self.player
                and self.player.prop("pause") == "no"
                and not self.pending
                and not self.touch
                and self.pages.get_visible_child_name() == "cues"
            ):
                self.reveal_row(min(self.live_rows))
            return False

        self.highlight_timer = GLib.timeout_add(1500, expire)

    def populate(self):
        # A welcome-screen session can grow past the threshold on import.
        # Keep virtualization across undo/redo to avoid replacing focused rows.
        if isinstance(self.list, Gtk.ListBox) and self.s.longform():
            was = self.busy
            self.busy = True
            try:
                self.visible = []
                self.list = VirtualCues(self)
                self.cue_scroll.set_child(self.list)
            finally:
                self.busy = was
        if isinstance(self.list, VirtualCues):
            self.list.reload()
            return
        was = self.busy
        self.busy = True
        while self.list.get_first_child():
            self.list.remove(self.list.get_first_child())
        self.cue_tab.set_label(
            tr("Cues · {count}").format(count=len(self.current()["cues"]))
        )
        self.visible = []
        self.live_rows = set()
        self.live_at = None
        if not self.blind:
            selected = set(self.selection)
            for number, c in enumerate(self.current()["cues"], 1):
                if self.find.get_text().casefold() not in text(c).casefold():
                    continue
                self.visible.append(c)
                l, r = bounds(c)
                item = Gtk.Box(spacing=8)
                if c["cue_id"] == self.highlight_id:
                    item.add_css_class("located")
                marked = c["cue_id"] in selected
                check = Gtk.CheckButton(
                    active=marked,
                    tooltip_text=tr("Select cue {number}").format(number=number),
                )
                check.connect("toggled", self.toggle_cue)
                item.append(check)
                item.append(play_marker())
                times = Gtk.Label(label=f"{number:02}   {stamp(l)} – {stamp(r)}")
                times.add_css_class("cue-time")
                item.append(times)
                label(item, text(c).replace("\n", "  /  "))
                self.list.append(item)
                source = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
                source.connect(
                    "prepare",
                    lambda *_, k=c["cue_id"]: Gdk.ContentProvider.new_for_value(k),
                )
                item.add_controller(source)
                drop = Gtk.DropTarget.new(str, Gdk.DragAction.MOVE)
                drop.connect(
                    "drop", lambda _, k, x, y, key=c["cue_id"]: self.slot_id(k, key)
                )
                item.add_controller(drop)
                if marked:
                    self.list.select_row(item.get_parent())
        self.busy = was

    def slot_id(self, key, dest):
        cue = next((c for c in self.current()["cues"] if c["cue_id"] == dest), None)
        return self.slot(key, cue) if cue else False

    def slot(self, key, dest):
        if self.pending or self.preedit:
            return False
        rows = self.current()["cues"]
        src = next((c for c in rows if c["cue_id"] == key), None)
        if not src or src == dest:
            return False
        self.preview("slot", key=key, dest=rows.index(dest))
        return True

    def toggle_cue(self, check):
        if self.busy:
            return
        target = check.get_ancestor(Gtk.ListBoxRow)
        if target:
            (self.list.select_row if check.get_active() else self.list.unselect_row)(
                target
            )

    def sync_checks(self):
        was = self.busy
        self.busy = True
        try:
            if isinstance(self.list, VirtualCues):
                return self.list.sync()
            item = self.list.get_first_child()
            while item:
                item.get_child().get_first_child().set_active(item.is_selected())
                item = item.get_next_sibling()
        finally:
            self.busy = was

    def start_selection(self, gesture, count, x, y):
        # GTK multiple mode toggles rows on an ordinary click. Keep additive
        # selection for explicit modifiers without claiming the drag gesture.
        picked = self.list.pick(x, y, Gtk.PickFlags.DEFAULT)
        if isinstance(picked, Gtk.CheckButton) or (
            picked and picked.get_ancestor(Gtk.CheckButton)
        ):
            return
        mods = gesture.get_current_event_state()
        if not (
            self.busy
            or self.preedit
            or self.pending
            or mods & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK)
        ) and self.list.get_row_at_y(int(y)):
            self.busy = True
            try:
                self.list.unselect_all()
            finally:
                self.busy = False

    def neighbor(self, direction):
        if self.pending:
            raise ValueError(tr("Apply or undo the text draft"))
        if not self.visible:
            return
        rows = self.list.get_selected_rows()
        if rows:
            index = (max if direction > 0 else min)(
                r.get_index() for r in rows
            ) + direction
        elif direction > 0:
            index = next(
                (i for i, c in enumerate(self.visible) if bounds(c)[1] > self.at),
                len(self.visible) - 1,
            )
        else:
            index = next(
                (
                    i
                    for i in reversed(range(len(self.visible)))
                    if bounds(self.visible[i])[0] < self.at
                ),
                0,
            )
        if 0 <= index < len(self.visible):
            target = self.list.get_row_at_index(index)
            self.busy = True
            try:
                self.list.unselect_all()
                self.list.select_row(target)
                target.grab_focus()
            finally:
                self.busy = False
            self.select()

    def sync_selection(self):
        # Keep the focused rows alive and avoid triggering a list-originated seek.
        self.busy = True
        try:
            self.list.unselect_all()
            rank = self.s.cue_index(self.visible).rank
            for key in self.selection:
                if key in rank:
                    self.list.select_row(self.list.get_row_at_index(rank[key]))
            self.sync_checks()
        finally:
            self.busy = False

    def select(self):
        if self.busy:
            return
        keys = [
            self.visible[r.get_index()]["cue_id"] for r in self.list.get_selected_rows()
        ]
        if self.pending or self.preedit:
            if keys != self.selection:
                self.sync_selection()
                self.status.set_text(
                    tr("Apply or undo text and timing edits")
                    if self.selection
                    else tr("Add the new cue or undo")
                )
            return
        self.clear_highlight()
        self.block_anchor = keys[0] if keys else None
        self.selection = keys
        self.clear_span()
        self.sync_checks()
        self.fill()
        self.update_pin()
        if keys:
            self.seek(bounds(self.selected()[0])[0])

    def change_track(self):
        if self.pending:
            if self.track.get_active() != self.lasttrack:
                self.track.set_active(self.lasttrack)
            raise ValueError(tr("Apply or undo the text draft"))
        self.lasttrack = self.track.get_active()
        self.block_anchor = None
        self.clear_highlight()
        self.selection = []
        self.refresh()

    def toggle_lock(self, field, value):
        if self.busy or len(self.selection) != 1 or self.pending:
            return
        key = self.selection[0]
        if value == (field in self.s.active_locks().get(key, [])):
            return
        if self.committing:
            self.cue_controls()
            raise ValueError(tr("Save before changing protection"))
        self.s.set_lock(key, field, value)
        self.changed = True
        self.cue_controls()
        self.flush()

    def convert_dialogue(self):
        if self.blind or self.pending or self.committing or self.preedit:
            raise ValueError(tr("Finish input and save first."))
        plan = self.s.prepare_edit(
            self.track.get_active(), "speaker_format", self.selection
        )
        self.output_menu.popdown()
        self.apply_cues(plan)

    def update_output(self):
        self.output_menu.set_sensitive(not self.blind)
        if self.blind:
            self.output_preview.set_text("")
            return
        l, r, value, d = self.form()
        self.output_menu.set_label(tr("− Auto") if d else tr("Output"))
        self.format_cues.set_sensitive(
            bool(self.selection) and not self.pending and not d
        )
        limit = getattr(self.s, "qa_policy", DEFAULT)["speed_cps"]
        if len(self.selection) > 1:
            self.output_preview.set_text(
                tr("Selected {count} · Both lines must start with “- ”.").format(
                    count=len(self.selection)
                )
            )
            return
        if d and len(value.split("\n")) != 2:
            self.output_preview.set_text(tr("Enter two lines for two speakers."))
            return
        cue = dict(
            layout="dialogue" if d else "plain",
            lines=[dict(text=v) for v in value.split("\n")],
        )
        info = tr("Project limit {limit} cps").format(limit=limit)
        if (
            len(l) < 16
            and len(r) < 16
            and l.isdecimal()
            and r.isdecimal()
            and int(r) > int(l)
        ):
            info = (
                tr("{value} cps · ").format(
                    value=f"{display_count(cue) * 1000 / (int(r) - int(l)):.1f}"
                )
                + info
            )
        self.output_preview.set_text(info + "\n" + displayed(cue))

    def cue_controls(self):
        self.update_output()
        n = len(self.selection)
        one = n == 1
        free = not self.pending
        self.update_redo()
        self.new_cue.set_sensitive(free or not n)
        self.edit_cue.set_sensitive(one)
        self.edit_cue.set_label(
            tr("Review changes") if one and self.pending else tr("Edit text")
        )
        if self.lock_checks:
            self.lock_menu.set_sensitive(one and free)
            fields = self.s.active_locks().get(self.selection[0], []) if one else []
            for k, w in self.lock_checks.items():
                w.set_active(k in fields)
            self.lock_menu.set_label(
                "·".join(
                    {
                        "text": tr("Text"),
                        "timing": tr("Time"),
                        "presentation": tr("Layout"),
                    }[k]
                    for k in fields
                )
                + tr(" locked")
                if fields
                else tr("Cue protection")
            )
        self.split_cue.set_sensitive(one and free)
        self.swap_cue.set_sensitive(one and free and len(self.current()["cues"]) > 1)
        self.merge_cue.set_sensitive(n >= 2 and free)
        self.move_cue.set_sensitive(bool(n and free))
        self.delete_cue.set_sensitive(bool(n and free))
        try:
            ms = int(raw_time(self.right)) - int(raw_time(self.left))
            elapsed = (
                tr("{value} s").format(value=f"{ms / 1000:g}")
                if ms > 0
                else tr("Check timing")
            )
        except ValueError:
            elapsed = tr("Check timing")
        self.duration_text.set_text(elapsed if n < 2 else "")
        for widget in (self.body, self.time_fields, self.dialogue):
            widget.set_sensitive(n < 2)
        hint = (
            (
                tr("Review changes or press Ctrl+Enter to apply · Undo to revert")
                if n
                else tr("＋ New cue or Ctrl+Enter to add")
            )
            if self.pending
            else (
                tr("List or timeline · Ctrl to add, Shift for range")
                if one
                else tr("Move, merge or delete selected cues together.")
                if n
                else tr("Click list or timeline · Ctrl to add, Shift for range")
            )
        )
        self.cue_hint.set_text(hint)
        self.cue_tips(n)

    def selection_details(self, c):
        # Refresh the indicator without reloading or clearing an unfinished form.
        lang = track_label(self.current()).split(" · ")[0]
        l, r = bounds(c)
        missing = self.body.create_pango_layout(text(c)).get_unknown_glyphs_count()
        number = self.s.cue_index(self.current()["cues"]).rank[c["cue_id"]] + 1
        policy = getattr(self.s, "qa_policy", DEFAULT)
        count = display_count(c)
        short = (
            tr("   Below minimum duration")
            if r - l < policy["min_ms"]
            else tr("   Short")
            if r - l < policy["short_ms"]
            else ""
        )
        self.details.set_text(
            (
                tr("Missing fonts · {missing}  ").format(missing=missing)
                if missing
                else ""
            )
            + tr("{lang} · Cue {number} · {value} cps").format(
                lang=lang, number=number, value=f"{count * 1000 / (r - l):.1f}"
            )
            + short
            + (
                tr("   Too fast")
                if count * 1000 > policy["speed_cps"] * (r - l)
                else ""
            )
        )

    def fill(self):
        self.busy = True
        sel = self.selected()
        self.selection = [c["cue_id"] for c in sel]
        lang = track_label(self.current()).split(" · ")[0]
        if len(sel) == 1:
            c = sel[0]
            l, r = bounds(c)
            self.loadform([l, r, text(c), c["layout"] == "dialogue"])
            self.selection_details(c)
        else:
            self.loadform([self.at, min(self.at + 1000, self.s.limit), "", False])
            self.details.set_text(
                tr("{lang} · Selected {count}").format(lang=lang, count=len(sel))
                if sel
                else tr("Empty range · Enter text and add")
            )
        self.cue_controls()
        self.busy = False
        self.changed = True
        self.canvas.queue_draw()

    def refresh(self):
        self.populate()
        self.fill()
        self.subtitles()
        self.sync_tracks()
        self.update_pin()
        self.render_notes()
        self.info.set_text(
            f"{self.s.unit.parent.parent.name}   /   {self.s.unit.name}"
            if self.s.unit
            else (
                self.s.path or self.s.media or self.s.original or Path(tr("New work"))
            ).name
        )
        self.info.set_tooltip_text(
            f"{self.s.base['revision_id']}  ·  audio {self.s.audio}  ·  "
            + str(
                self.s.base.get("identity", self.s.base).get("media_sha256") or "SRT"
            )[:12]
        )

    def action(self, k):
        if self.blind:
            self.status.set_text(tr("Reveal candidates first."))
            return
        if k not in ("edit", "add"):
            return self.preview(k)
        times = []
        for field in (self.left, self.right):
            raw = raw_time(field)
            if (
                not raw.isascii()
                or not raw.isdigit()
                or len(raw) > 16
                or int(raw) > self.s.limit
            ):
                field.grab_focus()
                self.cue_hint.set_text(tr("Check time · Example 00:02.320"))
                raise ValueError(
                    tr("Enter a time within the video · Example 00:02.320")
                )
            times.append(int(raw))
        if times[0] >= times[1]:
            self.right.grab_focus()
            self.cue_hint.set_text(tr("End must be later than start."))
            raise ValueError(self.cue_hint.get_text())
        self.apply_cues(
            self.s.prepare_form(
                self.track.get_active(),
                self.selection,
                self.form(),
                shared=self.shared.get_active(),
                add=k == "add",
            )
        )

    def preview(self, kind, **kwargs):
        if self.blind:
            self.status.set_text(tr("Reveal candidates first."))
            return
        if (
            self.committing
            and self.s.unit
            and kind in ("split", "merge", "delete", "add")
        ):
            raise ValueError(
                tr(
                    "Wait for saving to finish before adding, deleting, splitting or merging cues"
                )
            )
        if self.pending and not (
            kind == "edit" or kind == "add" and not self.selection
        ):
            raise ValueError(tr("Apply or undo the text draft first"))
        if self.cue_dialog:
            self.cue_dialog.win.present()
            return
        self.cue_dialog = CuePreview(self, kind, **kwargs)
        self.cue_dialog.win.present()

    def apply_cues(self, plan):
        if self.committing and self.s.unit:
            before = self.current()["cues"]
            after = plan[0]["tracks"][self.track.get_active()]["cues"]
            if len(before) != len(after) or {x["cue_id"] for x in before} != {
                x["cue_id"] for x in after
            }:
                raise ValueError(tr("Retry structural edits after saving"))
        self.clear_span()
        from .links import quote_notice

        notice = quote_notice(self.s.state, plan[0])
        self.selection = self.s.apply_edit(*plan, persist=False)
        self.pending = None
        self.refresh()
        self.flush(self.background_save())
        if not self.changed:
            self.status.set_text(
                notice
                if notice
                else tr("Cue changed · Undo available")
                if self.s.draft_job
                else tr("Cue changed · Draft saved · Undo available")
            )

    def confirm(self, title, value, apply, editable=False):
        w = Gtk.Window(
            title=tr("Confirm changes"),
            modal=True,
            transient_for=self.win,
            default_width=460,
        )
        b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        w.set_child(b)
        scroll(b, Gtk.Label(label=title, wrap=True), 120)
        v = self.view(b, 80)
        put(v, value)
        v.set_visible(editable)
        actions = row(b)
        self.btn(actions, tr("Cancel"), w.close, tip="cancel")
        self.btn(
            actions, tr("Confirm"), lambda: (apply(string(v)), w.close()), tip="apply"
        )
        w.present()

    def update_redo(self):
        self.redo_button.set_sensitive(not self.pending and bool(self.s.redo))

    def undo(self, forward):
        if self.blind:
            self.status.set_text(tr("Reveal candidates first."))
            return
        # Only an explicit Undo may revert an unapplied form. Shortcuts can
        # still arrive when the toolbar button is disabled.
        if forward and self.pending:
            self.status.set_text(tr("Apply or undo the text draft first"))
            return
        if forward and not self.s.redo:
            return
        if not self.pending:
            self.s.restore(forward, persist=False)
        self.pending = None
        self.refresh()
        self.changed = True
        self.flush(self.background_save())

    def background_save(self):
        return self.s.longform() or getattr(self.desktop, "background_open", False)

    def save_async(self, after=None, path=None, expected=None, *, track_patch=None):
        if self.committing:
            self.repeat_save = True
            return
        if self.cue_dialog:
            raise ValueError(tr("Close the change preview first"))
        self.capture_ui()
        self.save_job = job = SaveJob(self.s, path, expected)
        self.update_redo()
        if track_patch:
            job.worker._track_patch = track_patch
        self.committing = True
        self.sending_notes = set(job.notes) if self.s.unit else set()
        self.changed = False
        self.save_state.set_text(tr("Saving"))
        self.hold_frame = False

        def finish(future):
            if job.pending is not None and not job.pending.done():
                job.pending.add_done_callback(lambda _: GLib.idle_add(finish, future))
                return False
            self.save_job = None
            self.committing = False
            repeat, self.repeat_save = self.repeat_save, False
            ok = future.exception() is None
            job.merge(self.s, ok)
            self.update_redo()
            self.commit_controls()
            if not ok:
                self.changed = True
                if self.s.unit:
                    self.check_updates(True)
                if self.s.saving:
                    self.status.set_text(
                        tr("Some changes may have been saved. ")
                        + (
                            tr("External changes detected. Keep the draft and reopen.")
                            if self.s.outdated()
                            else tr("Press Ctrl+S to resume this save.")
                        )
                        + " · "
                        + diagnostic(future.exception())
                    )
                    self.save_state.set_text(tr("Save interrupted"))
                else:
                    self.status.set_text(
                        tr("Save failed · ") + diagnostic(future.exception())
                    )
                    self.save_state.set_text(tr("Save failed · Try again"))
                if self.s.conflict:
                    self.conflict_button.set_visible(True)
                return False
            if path:
                self.files.confirmed = path
                self.files.remember()
            else:
                if self.review:
                    key = self.review["request"]["request_id"]
                    for review_row in self.s.reviews:
                        if review_row["request"]["request_id"] == key:
                            self.review = review_row
                            if self.active_mail:
                                self.active_mail = (review_row, self.item)
                            break
                if (
                    self.pages.get_visible_child_name() == "agent"
                    and not self.active_mail
                ):
                    self.inbox_list()
                else:
                    self.update_mail()
                self.render_notes()
                self.cue_controls()
            if not self.preedit:
                self.capture_ui()
            # GTK can mark just the playhead or selection changed during a save.
            # Checkpoint those preferences without cancelling a requested close.
            dirty = self.preedit or self.s.dirty() or (self.changed and not self.s.unit)
            self.show_saved()
            if dirty:
                message = tr("Saved · More changes pending")
            elif self.s.unfinished():
                message = tr(
                    "Registered items saved · Unfinished input remains in drafts"
                )
            elif self.s.unit:
                message = tr("Saved · Ctrl+W closes the episode and releases the lock")
            else:
                message = tr("Save complete")
            self.status.set_text(message)
            if self.changed or dirty or job.pending is not None:
                self.changed = True
                self.flush(True)
            if repeat and not self.preedit:
                self.guard(self.files.save if path else self.commit)
            elif after and not dirty:
                after()
            return False

        def waiting():
            if self.save_job is job:
                self.save_state.set_text(tr("Waiting for another task"))
            return False

        job.on_busy = lambda: GLib.idle_add(waiting)
        _writers.submit(job.run).add_done_callback(
            lambda f: GLib.idle_add(finish, f, priority=GLib.PRIORITY_DEFAULT)
        )

    def commit(self, after=None):
        if self.committing:
            self.repeat_save = True
            return
        if (
            self.s.unit
            and (self.external_change or self.s.outdated())
            and not self.s.saving
        ):
            self.protect_changes()
            self.check_updates(True)
            self.status.set_text(
                tr(
                    "Base changed. Draft kept. Open the latest version to check the copy."
                )
            )
            return
        if self.pending and not self.s.saving:
            if self.blind:
                raise ValueError(tr("Reveal candidates to check unfinished text."))
            self.action("edit")
        if (
            self.s.unit
            and self.s.notes
            and not self.s.saving
            and self.check_note_times(after)
        ):
            return
        if self.background_save():
            self.save_async(after)
            return
        self.changed = True
        self.flush()
        if self.changed:
            raise ValueError(tr("Draft save failed · Project save stopped"))
        notes = len(self.s.notes)
        edited = self.s.state["tracks"] != self.s.base["tracks"]
        try:
            changed = self.s.commit()
        finally:
            self.commit_controls()
        self.commit_done(changed, notes, edited, after)

    def commit_controls(self):
        tracks = self.s.state["tracks"]
        if self.s.unit and self.track.keys != [
            (t["track_id"], bool(t.get("archived"))) for t in tracks
        ]:
            old = self.track.get_active()
            preserve = self.ui.get("note") or self.ui.get("reply_input") or self.pending
            selected = (
                len(tracks) - 1
                if not preserve and len(tracks) > len(self.track.keys)
                else old
            )
            with self.track.handler_block(self.track_handler):
                self.track.reload(tracks, selected)
            if old != self.track.get_active():
                self.change_track()
            else:
                self.refresh()
            if preserve:
                self.restore_target()
        if self.s.saving:
            self.save_state.set_text(tr("Save interrupted · Try again"))
        for part in (self.pane, self.canvas, self.tools):
            part.set_sensitive(not self.s.saving)

    def commit_done(self, changed, notes, edited, after):
        if self.blind:
            key = self.review["request"]["request_id"]
            self.review = next(
                r for r in self.s.reviews if r["request"]["request_id"] == key
            )
            self.active_mail = (self.review, self.item)
            self.update_mail()
            self.detail()
        elif self.pages.get_visible_child_name() == "agent":
            self.inbox_list()
        else:
            self.update_mail()
        self.refresh()
        self.flush()
        if not self.changed:
            message = tr("Project saved") if changed else tr("No new changes")
            if edited:
                message += tr(" · New subtitle version")
            if notes:
                message += tr(" · Comments {notes}").format(notes=notes)
            if self.s.unfinished():
                message += tr(" · Unfinished input kept in drafts")
            self.status.set_text(message)
            if after:
                after()

    def saveas(self, notes):
        if self.blind:
            self.status.set_text(tr("Reveal candidates first."))
            return
        if self.pending and not notes:
            raise ValueError(tr("Apply the text draft"))
        dialog = Gtk.FileChooserNative.new(
            tr("New file"),
            self.win,
            Gtk.FileChooserAction.SAVE,
            tr("Save"),
            tr("Cancel"),
        )
        dialog.set_current_name(
            "preliminary-notes.json"
            if notes
            else self.current()["language"] + ".work.srt"
        )

        def save():
            p = Path(dialog.get_file().get_path())
            if notes:
                from ..turns import new_file

                with new_file(p, self.s.turn) as f:
                    f.write(
                        encode(
                            dict(preliminary=True, base=self.s.base, notes=self.s.notes)
                        )
                    )
            else:
                export(self.current(), p, editor_turn=self.s.turn)
            self.status.set_text(str(p))

        dialog.connect(
            "response",
            lambda _, r: self.guard(save) if r == Gtk.ResponseType.ACCEPT else None,
        )
        dialog.show()
        self.dialog = dialog

    def active_edit(self):
        if self.blind:
            self.status.set_text(tr("Reveal candidates first."))
            return
        if self.pending:
            raise ValueError(tr("Apply the text draft"))
        self.show_tab("cues")
        self.selection = [
            c["cue_id"]
            for c in self.current()["cues"]
            if bounds(c)[0] <= self.at < bounds(c)[1]
        ][:1]
        self.populate()
        self.fill()
        if self.player:
            self.player.cmd("set", "pause", "yes")
        self.update_pin()
        self.body.grab_focus()

    def slide(self, w, typ, value):
        # GTK emits a burst when the slider is dragged. Keep the latest target.
        self.pending_slide = round(value)
        w.set_value(value)
        if not getattr(self, "slide_source", 0):

            def settle():
                self.slide_source = 0
                self.guard(lambda: self.seek(self.pending_slide))
                return False

            self.slide_source = GLib.timeout_add(35, settle)
        return True

    def help_keys(self):
        w = Gtk.Window(title=tr("Keyboard shortcuts"), transient_for=self.win)
        w.set_child(
            Gtk.Label(
                label=tr(
                    "← → Seek by step · Shift 0.1 s · Ctrl 5 s\n, . Step one frame · Space / F7 Play or pause\nF6 Previous 2 s · F8 Play once · F9 Loop or stop\n\n↑ ↓ Previous / next cue · C Comment\nCtrl+Enter Apply text / add comment\nUse F6–F9 when editing text.\nShortcuts pause during IME composition.\n\nTime ↑ ↓ 10 ms · Shift 100 ms · Ctrl 1 ms · Alt 1 frame\nDrag to select · Space+drag to pan · Esc to clear\nF5 Check saved version · Ctrl+W Close · Ctrl+S Save\nCtrl+E Export subtitles · Ctrl+Z / Y Undo / redo"
                ),
                margin_top=20,
                margin_bottom=20,
                margin_start=20,
                margin_end=20,
            )
        )
        w.present()

    def interval_changed(self, w):
        unit = w.get_active_text()
        self.backward.set_label("↶ " + unit)
        self.forward.set_label(unit + " ↷")
        self.backward.set_tooltip_text(unit + tr(" back · ←"))
        self.forward.set_tooltip_text(unit + tr(" forward · →"))

    def jump(self, direction, delta=None):
        if delta is None:
            delta = (0, 100, 500, 1000, 2000, 5000, 10000)[self.interval.get_active()]
        if delta:
            self.seek(self.at + direction * delta)
        else:
            self.unloop()
            self.player.cmd("set", "pause", "yes")
            self.player.cmd("frame-step" if direction > 0 else "frame-back-step")

    def reset_startup(self):
        self.stop_motion()
        self.ready = False
        self.startup_stamp = media_stamp(self.s.media) if self.player else None
        self.startup_deadline = GLib.get_monotonic_time() + 2_000_000
        self.retry_media.set_visible(False)

    def retry_playback(self):
        if self.ready or not self.retry_media.get_visible():
            return
        if media_stamp(self.s.media) != self.startup_stamp:
            raise ValueError(tr("Media changed · Save and reopen"))
        self.player.cmd("set", "pause", "yes")
        self._sub_signature = None
        self.player.cmd("loadfile", self.s.media)
        self.startup_deadline = GLib.get_monotonic_time() + 2_000_000
        self.retry_media.set_visible(False)

    def toggle_play(self):
        if self.retry_media.get_visible():
            self.retry_playback()
            return
        self.unloop()
        if self.player.prop("eof-reached") == "yes":
            self.seek(0)
            self.player.cmd("set", "pause", "no")
        else:
            if self.player.prop("pause") == "yes":
                self.prefetch_tiles = True
                self.player.set_read_ahead(NORMAL_BUFFER)
            self.player.cmd("cycle", "pause")

    def seek(self, ms, *, read_ahead=NORMAL_BUFFER):
        if getattr(self, "slide_source", 0):
            GLib.source_remove(self.slide_source)
            self.slide_source = 0
        self.unloop()
        self.stop_motion()
        self.at = max(0, min(round(ms), self.s.limit))
        if self.player and self.ready:
            if read_ahead is not None:
                self.prefetch_tiles = read_ahead == NORMAL_BUFFER
                self.player.set_read_ahead(read_ahead)
            self.player.cmd("seek", self.at / 1000, "absolute+exact")
        self.follow()
        self.live_point()

    def replay(self):
        if self.at:
            self.play_region(max(0, self.at - 2000), self.at, False)

    def listen(self, repeat=False):
        if self.interval_selection and not self.blind and not self.reviewrange:
            self.play_comment(*self.interval_selection, repeat)
            return
        pad = int(self.pad.get_text())
        if pad < 0:
            raise ValueError(tr("Padding must be at least 0 ms"))
        l, r = (
            self.reviewrange
            if self.reviewrange and self.active_mail is not None
            else (int(raw_time(self.left)), int(raw_time(self.right)))
        )
        if not 0 <= l < r <= self.s.limit:
            raise ValueError(tr("Check range"))
        self.play_region(max(0, l - pad), min(self.s.limit, r + pad), repeat)

    def play_region(self, l, r, repeat, *, read_ahead=NORMAL_BUFFER):
        if not self.ready:
            raise ValueError(tr("Preparing video"))
        self.seek(l, read_ahead=read_ahead)
        self.region = (l, r, repeat)
        if repeat:
            self.player.cmd("set", "ab-loop-a", l / 1000)
            self.player.cmd("set", "ab-loop-b", r / 1000)
            self.loop_button.set_label(tr("Stop loop"))
        self.player.cmd("set", "pause", "no")

    def play_changes(self, spans, *, previous_end=None):
        if self.blind or not spans:
            raise ValueError(tr("No changed ranges to play"))
        self.play_region(
            *spans[0], False, read_ahead=change_buffer(spans, previous_end)
        )
        self.review_queue = spans[1:]
        self.status.set_text(
            tr("Playing changes · {count} left · F7 to stop").format(
                count=len(self.review_queue)
            )
        )

    def _finish_region(self):
        self.player.cmd("set", "pause", "yes")
        end = self.region[1]
        if self.review_queue and not self.blind:
            self.play_changes(self.review_queue, previous_end=end)
        else:
            # An ordinary seek here would read another minute while paused.
            self.seek(end, read_ahead=None)

    def repeat(self):
        if self.region and self.region[2]:
            self.unloop()
            self.player.cmd("set", "pause", "yes")
        else:
            self.listen(True)

    def unloop(self):
        self.review_queue = []
        if self.region and self.region[2]:
            for k in ["ab-loop-a", "ab-loop-b"]:
                self.player.cmd("set", k, "no")
            self.loop_button.set_label(tr("Loop range"))
            self.range_repeat.set_label(tr("Loop range"))
        self.region = None

    def choose_subtitles(self, mode):
        self.sub_menu.popdown()
        if mode >= 3 and "presentation" not in self.s.state:
            from .output import setup

            return setup(self)
        self.ui["sub_mode"] = self.sub_mode = mode
        self.mark_subtitles()
        self.subtitles()

    def mark_subtitles(self):
        for i, (choice, check) in enumerate(self.sub_choices):
            active = i == self.sub_mode
            check.set_opacity(1 if active else 0)
            (choice.add_css_class if active else choice.remove_css_class)("cue-active")

    def subtitles(self):
        from .output import context

        context(self)
        self.placement.sync()
        if not self.ready:
            return
        p = self.player
        tracks = [self.current()]
        if self.sub_mode == 1:
            all_tracks = [t for t in self.s.state["tracks"] if not t.get("archived")]
            source = tracks[0].get("source_track_id")
            if source:
                tracks.insert(0, next(t for t in all_tracks if t["track_id"] == source))
            else:
                other = next(
                    (
                        t
                        for t in all_tracks
                        if t.get("source_track_id") == tracks[0]["track_id"]
                    ),
                    None,
                )
                if other:
                    tracks.append(other)
                elif len(all_tracks) > 1:
                    tracks.append(next(t for t in all_tracks if t is not tracks[0]))

        state = self.s.state
        fmt = {3: "ass", 4: "srt"}.get(self.sub_mode)
        profile = state.get("presentation")
        if fmt:
            tracks = list(state["tracks"])
        hidden = self.blind or self.sub_mode == 2 or bool(fmt and not profile)
        signature = (
            p,
            hidden,
            self.sub_mode,
            id(profile),
            tuple(id(t["cues"]) for t in tracks),
        )
        if signature == getattr(self, "_sub_signature", None):
            return
        self._sub_signature = None
        old = getattr(self, "_sub_job", None)
        if old:
            old.cancel()
            self._sub_job = None
        self._sub_tracks = tracks
        self._sub_profile = profile
        p.cmd("set", "sid", "no")
        p.cmd("set", "secondary-sid", "no")
        for i in reversed(range(int(p.prop("track-list/count") or 0))):
            if (
                p.prop(f"track-list/{i}/type") == "sub"
                and p.prop(f"track-list/{i}/external") == "yes"
            ):
                p.cmd("sub-remove", p.prop(f"track-list/{i}/id"))
        if hidden:
            self._sub_signature = signature
            return
        for path in self.subfiles:
            path.unlink(missing_ok=True)
        self.subfiles.clear()

        def prepare():
            paths = []
            try:
                if fmt:
                    from ..projection import project

                    path = Path(self.s.tmp.name) / (uid() + "." + fmt)
                    from ..profile_io import policy_for

                    raw, _ = project(state, fmt, policy_for(state, self.s.unit))
                    path.write_bytes(raw)
                    return [(0, path)]
                for i, t in enumerate(reversed(tracks)):
                    if t["cues"]:
                        path = Path(self.s.tmp.name) / (uid() + ".srt")
                        paths.append((i, path))
                        export(t, path)
                return paths
            except Exception:
                for _, path in paths:
                    path.unlink(missing_ok=True)
                raise

        def attach(paths):
            for i, path in paths:
                self.subfiles.append(path)
                p.cmd("sub-add", path, "auto")
                idx = int(p.prop("track-list/count")) - 1
                p.cmd(
                    "set",
                    "secondary-sid" if i else "sid",
                    p.prop(f"track-list/{idx}/id"),
                )
            self._sub_signature = signature

        if not self.s.longform() and not fmt:
            attach(prepare())
            return

        def complete(job):
            if job.cancelled():
                return False
            if self.closed or self.player is not p or self._sub_job is not job:
                if not job.exception():
                    for _, path in job.result():
                        path.unlink(missing_ok=True)
                return False
            self._sub_job = None
            try:
                attach(job.result())
            except Exception as exc:
                self._sub_signature = None
                self.status.set_text(
                    tr("Could not refresh video subtitles · ") + diagnostic(exc)
                )
            return False

        self._sub_signature = signature
        self._sub_job = _writers.submit(prepare)
        self._sub_job.add_done_callback(
            lambda f: GLib.idle_add(complete, f, priority=GLib.PRIORITY_DEFAULT)
        )

    def tick(self):
        if self.sub_mode >= 3 or self.compare_scroll.get_visible():
            from .output import context

            context(self)
        compact = 0 < self.win.get_height() < 820
        if compact != self.compact:
            self.compact = compact
            self.workspace_box.set_spacing(2 if compact else 5)
            self.workspace_box.set_margin_top(3 if compact else 8)
            self.workspace_box.set_margin_bottom(3 if compact else 8)
            self.media_box.set_spacing(2 if compact else 6)
            self.cue_page.set_spacing(2 if compact else 5)
            self.playbar.set_spacing(2 if compact else 5)
            self.composer.set_spacing(2 if compact else 4)
            if compact:
                self.win.add_css_class("compact")
            else:
                self.win.remove_css_class("compact")
        if not self.player:
            return True
        p = self.player
        w, h = self.pic.get_width(), self.pic.get_height()
        rgba = p.stream(w, h) if w > 0 and h > 0 else None
        fresh = rgba is not None
        # No file is being decoded after a failed load (e.g. no audio sink).
        # Never time out an active decoder or an ordinary seek.
        if (
            not self.ready
            and GLib.get_monotonic_time() >= self.startup_deadline
            and p.prop("idle-active") == "yes"
            and not p.prop("duration")
        ):
            self.retry_media.set_visible(True)
            return True
        # Duration is published before the decoder has produced its first frame.
        # Keep rendering through startup, but defer the first seek until then.
        if (
            not self.ready
            and p.prop("duration")
            and p.prop("time-pos")
            and p.prop("seeking") == "no"
        ):
            self.ready = True
            self.retry_media.set_visible(False)
            ids = [
                p.prop(f"track-list/{i}/id")
                for i in range(int(p.prop("track-list/count")))
                if p.prop(f"track-list/{i}/type") == "audio"
            ]
            if p.prop("aid") != ids[self.s.audio] and p.prop("aid") != "no":
                p.cmd("set", "aid", ids[self.s.audio])
            self.subtitles()
            self.seek(self.at)
            return True
        if fresh:
            self.pic.set_paintable(
                Gdk.MemoryTexture.new(
                    w,
                    h,
                    Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED,
                    GLib.Bytes.new(rgba),
                    w * 4,
                )
            )
        position = p.prop("time-pos")
        stable = self.ready and position and p.prop("seeking") == "no"
        if stable:
            self.at = round(float(position) * 1000)
            if (
                self.region
                and not self.region[2]
                and (self.at >= self.region[1] or p.prop("eof-reached") == "yes")
            ):
                self._finish_region()
        if self.placement.check.get_active():
            self.placement.sync()
        paused = p.prop("pause") == "yes"
        if stable and not paused and self.canvas.get_mapped():
            self.observe_playback(float(p.prop("speed") or 1))
        elif self.playhead:
            self.stop_motion()
        icon = "▶" if paused else "Ⅱ"
        if icon != self.play_button.get_label():
            self.play_button.set_label(icon)
        settled = (
            self.at,
            self.pages.get_visible_child_name(),
            self.live_at,
            None if self.playhead else self.start,
            self.zoom,
            self.following,
        )
        if (
            self.ready
            and not fresh
            and getattr(self, "_last_tick", None) == settled
            and not self.touch
        ):
            return True
        self._last_tick = settled
        if not self.playhead:
            self.track_time()
        if self.live_at != self.at and self.pages.get_visible_child_name() == "cues":
            live = set(self.s.cue_index(self.visible).intersect(self.at, self.at + 1))
            for i in self.live_rows ^ live:
                if isinstance(self.list, VirtualCues):
                    self.list.play(i, i in live)
                else:
                    row = self.list.get_row_at_index(i)
                    (row.add_css_class if i in live else row.remove_css_class)(
                        "playing"
                    )
            if (
                not paused
                and live
                and live != self.live_rows
                and self.follow_cues.get_active()
                and not self.highlight_id
                and not self.pending
                and not self.touch
            ):
                self.reveal_row(min(live))
            self.live_rows = live
            self.live_at = self.at
        self.clock.set_text(stamp(self.at))
        if self.changing() and self.scope_key() == "gap":
            self.live_point()
        if not getattr(self, "slide_source", 0):
            self.seekbar.set_value(self.at)
        return True

    def resize_spectrum(self, height):
        self.spectrum_height = height
        self.canvas.queue_draw()

    def x(self, ms):
        return (ms - self.start) * self.zoom / 1000

    def draw(self, w, cr, width, height):
        cr.set_source_rgb(0.06, 0.08, 0.12)
        cr.paint()
        self.paint_tiles(
            cr,
            self.visible_tiles,
            self.zoom / 1000,
            self.start,
            20,
            self.spectrum_height,
        )
        if self.region:
            l, r, _ = self.region
            cr.set_source_rgba(1, 0.75, 0.3, 0.18)
            cr.rectangle(self.x(l), 20, self.x(r) - self.x(l), self.spectrum_height)
            cr.fill()
        step = max(1, 10 ** math.ceil(math.log10(75 * 1000 / self.zoom)))
        for ms in range(
            math.ceil(self.start / step) * step, int(self.start + self.width()), step
        ):
            x = self.x(ms)
            cr.set_source_rgb(0.8, 0.84, 0.9)
            cr.move_to(x + 2, 14)
            cr.show_text(f"{ms / 1000:g}s")
            cr.set_source_rgba(1, 1, 1, 0.18)
            cr.rectangle(x, 18, 1, self.spectrum_height + 2)
            cr.fill()
        self.hits = []
        if not self.blind:
            from gi.repository import PangoCairo

            linked = set()
            relations = self.s.relations(self.s.state["links"])
            for k in self.selection:
                for link in relations.get(k, ()):
                    linked.update(link["source_ids"])
                    linked.update(link["target_ids"])
            y = self.cue_top
            for i, t in enumerate(self.s.state["tracks"]):
                if t.get("archived"):
                    continue
                lanes = []
                index = self.s.cue_index(t["cues"])
                for position in index.intersect(
                    self.start - 1, self.start + self.width() + 1
                ):
                    c = t["cues"][position]
                    l, r = map(self.x, bounds(c))
                    if r < 0 or l > width:
                        continue
                    lane = next(
                        (j for j, end in enumerate(lanes) if end <= l), len(lanes)
                    )
                    if lane == len(lanes):
                        lanes.append(r)
                    else:
                        lanes[lane] = r
                    top = y + lane * 32
                    on = c["cue_id"] in self.selection
                    cr.set_source_rgb(
                        *((0.06, 0.44, 0.48) if i == 0 else (0.32, 0.29, 0.57))
                    )
                    cr.rectangle(l, top, max(1, r - l - 1), 30)
                    cr.fill()
                    cr.set_source_rgb(1, 1, 1)
                    if c["cue_id"] in linked:
                        cr.set_source_rgb(1, 0.8, 0.3)
                        cr.rectangle(l, top, r - l, 3)
                        cr.fill()
                        cr.set_source_rgb(1, 1, 1)
                    if on:
                        cr.rectangle(l, top, r - l, 30)
                        cr.stroke()
                        for px, side, color in [
                            (l, 1, (0.36, 1, 0.78)),
                            (r, -1, (1, 0.62, 0.39)),
                        ]:
                            cr.set_source_rgb(*color)
                            cr.rectangle(px - 1, 20, 2, self.spectrum_height)
                            cr.rectangle(px, 53, side * 7, 20)
                            cr.fill()
                        cr.set_source_rgb(1, 1, 1)
                        if "speech" in c:
                            cr.set_dash([3, 4])
                            for ms in c["speech"].values():
                                cr.move_to(self.x(ms), 20)
                                cr.line_to(self.x(ms), self.spectrum_height + 20)
                                cr.stroke()
                            cr.set_dash([])
                    available = min(width, r) - max(0, l)
                    if available > 24:
                        body = text(c).replace("\n", " / ")
                        layout = w.create_pango_layout(f"{position + 1:02}   {body}")
                        layout.set_width(int((available - 8) * Pango.SCALE))
                        layout.set_ellipsize(Pango.EllipsizeMode.END)
                        cr.move_to(max(0, l) + 4, top + 6)
                        PangoCairo.show_layout(cr, layout)
                    key = c["cue_id"]
                    if key in self.commented_cues or key in self.preview_ids:
                        cr.set_source_rgb(0.45, 0.75, 1)
                        cr.set_line_width(
                            3
                            if key in self.preview_ids
                            or key in (self.focused_note or {}).get("cue_ids", [])
                            else 1.5
                        )
                        cr.rectangle(l + 1.5, top + 1.5, max(1, r - l - 4), 27)
                        cr.stroke()
                        cr.set_line_width(2)
                    self.hits.append((i, c, l, r, top))
                y += 32 * max(1, len(lanes))
            if w.get_content_height() != y + 4:
                w.set_content_height(y + 4)
        if self.drag_x is not None and not self.blind:
            x, hit = self.touch
            dx = self.drag_x
            left, right = x, x + dx
            if hit:
                c, kind = hit
                left, right = map(self.x, bounds(c))
                if kind != "right":
                    left += dx
                if kind != "left":
                    right += dx
            cr.set_source_rgba(0.2, 0.85, 1, 0.35)
            cr.rectangle(left, 20, right - left, self.spectrum_height)
            cr.fill()
            cr.set_source_rgb(1, 1, 1)
            cr.move_to(max(2, min(width - 95, x + dx)), 40)
            a, b = [
                round(self.start + px * 1000 / self.zoom)
                for px in sorted((left, right))
            ]
            title = f"{stamp(a)} – {stamp(b)}  {(b - a) / 1000:g}s"
            px = max(0, min(width - 244, x + dx + 8))
            cr.set_source_rgba(0.04, 0.07, 0.12, 0.96)
            cr.rectangle(px, 45, 244, 24)
            cr.fill()
            cr.set_source_rgb(0.45, 1, 0.78)
            if self.drag_snap is not None:
                cr.rectangle(self.x(self.drag_snap), 20, 2, self.spectrum_height)
                cr.fill()
                title += "  SNAP"
            cr.move_to(px + 5, 62)
            cr.show_text(title)
        self.paint_interval(cr)
        self.draw_markers(cr, self.x, False)
        cr.set_source_rgb(1, 0.65, 0.2)
        cr.rectangle(self.x(self.display_at), 0, 2, height)
        cr.fill()

    def switch(self):
        visible = not self.watch_mode.get_active()
        self.watch_mode.set_label(tr("Enlarge video") if visible else tr("Editor"))
        for widget in (self.side, self.canvas, self.mini, self.tools):
            widget.set_visible(visible)

    def show_tab(self, name):
        if self.blind:
            self.status.set_text(tr("Reveal candidates first."))
            return
        self.watch_mode.set_active(False)
        if name == "agent":
            self.inbox_list()
            return
        if self.active_mail:
            self.leave_item()
        self.select_page(name)

    def select_page(self, name):
        if self.blind and name != "agent":
            return
        self.pages.set_visible_child_name(name)
        for key, tab in (
            ("cues", self.cue_tab),
            ("notes", self.note_tab),
            ("agent", self.agent_tab),
        ):
            if key == name:
                tab.add_css_class("current")
            else:
                tab.remove_css_class("current")

    def smoke(self):
        try:
            assert self.ready and self.player.prop("aid") and self.spec
            self.note.emit("preedit-changed", "ㅎ")
            self.guard(lambda: self.action("delete"))
            assert self.preedit and self.close() and not self.s.undo
            self.note.emit("preedit-changed", "")
            assert not self.preedit
            self.track.set_active(0)
            self.selection = [self.current()["cues"][0]["cue_id"]]
            self.refresh()
            put(self.body, "받침 日本語 中文 عربي é 🌏")
            self.action("edit")
            self.scope.set_active(2)
            put(self.note, tr("No subtitles"))
            self.addnote()
            self.open_inbox()
            assert self.pages.get_visible_child_name() == "agent"
            self.show_tab("cues")
            print("GTK smoke OK", self.spec is not None, flush=True)
        finally:
            self.win.close()
        return False


def options(argv=None):
    p = argparse.ArgumentParser(
        description=tr("Kerkizo subtitle editor"), allow_abbrev=False
    )
    p.add_argument("path", nargs="?", type=Path)
    p.add_argument("--unit", type=Path)
    p.add_argument(
        "--promote",
        type=Path,
        help=tr("Move standalone work to an empty registered episode"),
    )
    p.add_argument(
        "--role",
        action="append",
        default=[],
        help=tr("Track roles in order, e.g. transcript, translation:t0, other"),
    )
    p.add_argument("--project", type=Path)
    p.add_argument("--episode")
    p.add_argument("--media", type=Path)
    p.add_argument("--audio", type=int, default=0)
    p.add_argument("--srt", action="append", default=[], metavar="LANG=PATH")
    p.add_argument(
        "--ui-lang",
        type=option,
        choices=OPTIONS,
        help=tr("Interface language for this session"),
    )
    p.add_argument("--lang", default=local.subtitle_language())
    p.add_argument("--smoke", action="store_true", help=argparse.SUPPRESS)
    opt = p.parse_args(argv)
    if opt.unit and (opt.media or opt.srt):
        p.error(tr("Cannot combine --unit with standalone input"))
    if opt.episode and not opt.project:
        p.error(tr("--episode requires --project"))
    if opt.project and (opt.unit or opt.promote or opt.media or opt.srt):
        p.error(tr("Cannot combine project and standalone input"))
    if opt.path and (opt.unit or opt.project or opt.media or opt.srt):
        p.error(tr("Cannot combine a path with input options"))
    if opt.promote:
        if opt.unit or not opt.media or not opt.role:
            p.error(tr("Supply --media and --role for each track"))
        source = Session(opt)
        source.promote(opt.promote, opt.role)
        opt.unit = opt.promote
        opt.media = None
    return opt


def main(argv=None):
    from .desktop import Desktop

    return Desktop(options(argv), background_open=True).run([])

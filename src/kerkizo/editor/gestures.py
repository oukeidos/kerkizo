"""Hit testing and editing use the same pixel coordinates as the spectrum."""

from gi.repository import Gdk, Gtk

from ..formats import bounds, text
from ..i18n import tr
from .widgets import label, row, stamp


class Gestures:
    def setup_gestures(self):
        self.block_anchor = None
        self.interval_selection = None
        self.space_pan = False
        self.pan_used = False
        self.pan_origin = None
        self.drag_snap = None
        self.range_tools = row(self.tools)
        self.range_label = label(self.range_tools)
        self.range_label.set_tooltip_text(tr("Selected range"))
        if self.player:
            self.btn(
                self.range_tools,
                tr("Listen"),
                lambda: self.play_comment(*self.interval_selection),
                tip="listen",
            )
            self.btn(
                self.range_tools,
                tr("Loop"),
                lambda: self.play_comment(*self.interval_selection, True),
                tip="repeat",
            )
        self.btn(self.range_tools, tr("＋ Cue"), self.range_add, tip="new-range")
        self.btn(
            self.range_tools, tr("Comments"), self.range_note, tip="comments"
        ).set_tooltip_text(tr("Use the selection as the comment target."))
        self.btn(self.range_tools, "×", self.clear_span).set_tooltip_text(
            tr("Clear range · Esc")
        )
        self.range_tools.set_visible(False)
        for button in (1, 2):
            drag = Gtk.GestureDrag(button=button)
            drag.connect("drag-begin", self.begin)
            drag.connect("drag-update", self.drag_preview)
            drag.connect(
                "drag-end", lambda _, dx, dy: self.guard(lambda: self.finish(dx))
            )
            drag.connect("cancel", lambda *_: self.cancel_drag())
            self.canvas.add_controller(drag)

    def release_key(self, controller, key, *_):
        if key == Gdk.KEY_space and self.space_pan:
            self.space_pan = False
            if not self.pan_used and self.player:
                self.guard(self.toggle_play)

    def clear_span(self):
        self.set_span(None)

    def set_span(self, span):
        self.interval_selection = span
        self.range_tools.set_visible(bool(span))
        self.legend.set_visible(not span)
        if span:
            a, b = span
            title = tr("{value} – {value2} · {value3} s").format(
                value=stamp(a), value2=stamp(b), value3=f"{(b - a) / 1000:g}"
            )
            self.range_label.set_text(title)
            self.range_label.set_tooltip_text(title)
        self.canvas.queue_draw()

    def range_note(self):
        if not self.changing():
            raise ValueError(
                tr("Change the comment target or register the comment first.")
            )
        self.scope.set_active(1)
        self.copy_interval()
        self.note.grab_focus()

    def copy_interval(self):
        a, b = self.interval_selection
        self.busy = True
        try:
            self.note_start.set_text(stamp(a))
            self.note_end.set_text(stamp(b))
        finally:
            self.busy = False
        self.update_pin()

    def range_add(self):
        if self.pending:
            raise ValueError(tr("Apply or undo the cue in progress."))
        if self.blind:
            raise ValueError(tr("Finish blind listening before adding cues."))
        self.show_tab("cues")
        self.preview("add", span=self.interval_selection)

    def cancel_drag(self):
        self.drag_hint()
        if self.touch and self.range_drag:
            self.set_span(self.range_drag[0])
        self.drag_x = self.range_drag = self.touch = self.pan_origin = (
            self.drag_snap
        ) = None
        self.canvas.queue_draw()

    def edge_at(self, x, y):
        if self.blind or self.pending or not 20 <= y < self.lane_top:
            return None
        options = [
            (abs(x - self.x(ms)), c, edge)
            for c in self.selected()
            for ms, edge in zip(bounds(c), ("left", "right"))
            if abs(x - self.x(ms)) <= 11
        ]
        if options:
            _, c, edge = min(options, key=lambda hit: hit[0])
            return c, edge

    def block_at(self, x, y):
        for i, c, l, r, top in self.hits:
            if top <= y < top + 32 and l <= x <= r:
                kind = "move"
                if min(x - l, r - x) < min(11, (r - l) / 3):
                    kind = "left" if x - l <= r - x else "right"
                return i, c, kind

    def pointer_shape(self, x, y):
        if self.space_pan:
            return "grab"
        if self.blind:
            return "default"
        if self.lane_top <= y < self.cue_top and self.matching_notes(x, self.x):
            return "pointer"
        if abs(y - 35) <= 11 and self.agent_hits(x, self.x):
            return "pointer"
        if self.edge_at(x, y):
            return "ew-resize"
        if y < self.lane_top:
            if (
                self.interval_selection
                and min(abs(x - self.x(v)) for v in self.interval_selection) <= 10
            ):
                return "ew-resize"
            return "crosshair" if y >= 20 else "grab"
        if block := self.block_at(x, y):
            if block[0] != self.track.get_active():
                return "pointer"
            return "move" if block[2] == "move" else "ew-resize"
        return "default"

    def begin(self, gesture, x, y):
        if self.preedit:
            return
        self.touch = (x, None)
        self.hit_y = y
        self.drag_x = self.drag_snap = self.range_drag = self.pan_origin = None
        self.blocked = False
        self.block_mods = 0
        self.canvas.grab_focus()
        mods = gesture.get_current_event_state() if gesture else 0
        force = mods & Gdk.ModifierType.SHIFT_MASK
        if self.space_pan or (gesture and gesture.get_button() == 2) or y < 20:
            self.pan_origin = self.start
            self.pan_used = True
            return
        if self.blind:
            self.blocked = True
            return
        if y < self.lane_top:
            span = self.interval_selection
            if not force and span:
                idx = min((0, 1), key=lambda i: abs(x - self.x(span[i])))
                if abs(x - self.x(span[idx])) <= 10:
                    self.range_drag = (span, idx, self.start, self.zoom)
                    return
            hit = self.edge_at(x, y)
            if hit and not force:
                self.touch = (x, hit)
            else:
                self.range_drag = (span, None, self.start, self.zoom)
            return
        if y < self.cue_top:
            return
        if self.pending:
            self.blocked = True
            self.status.set_text(tr("Apply or undo the cue changes first."))
            return
        block = self.block_at(x, y)
        if block:
            i, c, kind = block
            if i != self.track.get_active():
                self.track.set_active(i)
                self.blocked = True
                self.status.set_text(
                    tr("Switched editing language. Drag again to adjust timing.")
                )
            else:
                self.block_mods = mods & (
                    Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK
                )
            # Preserve a group until release so dragging one member moves all.
            if self.block_mods:
                self.blocked = True
            elif c["cue_id"] not in self.selection:
                self.select_block(c)
            else:
                self.clear_span()
            self.touch = (x, (c, kind))

    def select_block(self, cue):
        key = cue["cue_id"]
        ctrl = self.block_mods & Gdk.ModifierType.CONTROL_MASK
        shift = self.block_mods & Gdk.ModifierType.SHIFT_MASK
        keys = set(self.selection)
        if shift and keys:
            anchor = (
                self.block_anchor if self.block_anchor in keys else self.selection[0]
            )
            self.block_anchor = anchor
            rows = self.current()["cues"]
            rank = self.s.cue_index(rows).rank
            first, last = sorted((rank[anchor], rank[key]))
            span = {c["cue_id"] for c in rows[first : last + 1]}
            keys = keys | span if ctrl else span
        elif ctrl:
            keys.symmetric_difference_update([key])
            self.block_anchor = key if key in keys else None
        else:
            self.block_anchor = key
            keys = {key}
        # Never leave hidden members of a timeline range selected for a merge.
        if self.find.get_text() and not keys.issubset(
            self.s.cue_index(self.visible).rank
        ):
            self.find.set_text("")
            self.populate()
        self.selection = list(keys)
        self.clear_span()
        self.fill()
        self.sync_selection()
        self.update_pin()

    def shift_amount(self, dx, gesture=None):
        delta = round(dx * 1000 / self.zoom)
        self.drag_snap = None
        if not self.touch[1]:
            return delta
        c, kind = self.touch[1]
        l, r = bounds(c)
        anchor = r if kind == "right" else l
        if self.snap.get_active() and not (
            gesture and gesture.get_current_event_state() & Gdk.ModifierType.ALT_MASK
        ):
            pts = [self.at] + [
                v
                for q in self.current()["cues"]
                if q["cue_id"] not in self.selection
                for v in bounds(q)
            ]
            target = min(pts, key=lambda v: abs(v - anchor - delta))
            if abs(target - anchor - delta) * self.zoom < 8000:
                delta = target - anchor
                self.drag_snap = target
        if kind == "left":
            return min(r - l - 1, max(-l, delta))
        if kind == "right":
            return min(self.s.limit - r, max(l - r + 1, delta))
        selected = self.selected()
        return max(
            -min(bounds(q)[0] for q in selected),
            min(self.s.limit - max(bounds(q)[1] for q in selected), delta),
        )

    def drag_preview(self, gesture, dx, dy):
        if not self.touch or self.blocked:
            return
        if self.pan_origin is not None:
            if abs(dx) >= 2:
                self.move_view(self.pan_origin - dx * 1000 / self.zoom)
            return
        if self.range_drag:
            if abs(dx) < 2:
                return
            span, edge, start, zoom = self.range_drag

            def pos(px):
                return min(self.s.limit, max(0, round(start + px * 1000 / zoom)))

            x = self.touch[0]
            t = pos(x + dx)
            if edge == 0:
                a, b = min(t, span[1] - 1), span[1]
            elif edge == 1:
                a, b = span[0], max(span[0] + 1, t)
            else:
                a, b = sorted((pos(x), t))
            if a < b:
                self.set_span((a, b))
            return
        if self.lane_top <= self.hit_y < self.cue_top:
            return
        delta = self.shift_amount(dx, gesture)
        self.drag_hint(delta)
        self.drag_x = delta * self.zoom / 1000
        self.canvas.queue_draw()

    def finish(self, dx):
        self.drag_hint()
        if not self.touch:
            return
        x, hit = self.touch
        span = self.range_drag
        pan = self.pan_origin
        if span or pan is not None:
            self.drag_preview(None, dx, 0)
        delta = 0
        if not self.blocked and abs(dx) >= 2:
            delta = (
                round(self.drag_x * 1000 / self.zoom)
                if self.drag_x is not None
                else self.shift_amount(dx)
            )
        self.touch = self.drag_x = self.range_drag = self.pan_origin = (
            self.drag_snap
        ) = None
        self.canvas.queue_draw()
        if pan is not None and abs(dx) >= 2:
            return
        if self.lane_top <= self.hit_y < self.cue_top:
            if abs(dx) < 2:
                self.hit_comment(x, self.x)
            return
        at = round(self.start + x * 1000 / self.zoom)
        if abs(dx) < 2:
            if abs(self.hit_y - 35) <= 10 and self.open_marker(at, self.zoom / 1000):
                return
            if hit and self.hit_y >= self.cue_top:
                cue = hit[0]
                if self.block_mods or self.selection != [cue["cue_id"]]:
                    self.select_block(cue)
                if cue["cue_id"] in self.selection:
                    self.reveal_cue(cue)
                else:
                    self.clear_highlight()
                if self.block_mods:
                    return
            self.seek(at)
            return
        if self.blocked:
            return
        if span:
            self.follow(False)
            if (
                self.interval_selection
                and self.changing()
                and self.scope_key() == "range"
            ):
                self.copy_interval()
            return
        if not delta or self.pending or self.blind:
            return
        if hit:
            c, kind = hit
            if kind == "move":
                rows = self.current()["cues"]
                ordered = sorted(
                    rows,
                    key=lambda q: (
                        bounds(q)[0] + (delta if q["cue_id"] in self.selection else 0)
                    ),
                )

                if rows != ordered:
                    self.preview("move", delta=delta)
                    return
                self.apply_cues(
                    self.s.prepare_edit(
                        self.track.get_active(), "move", self.selection, l=delta
                    )
                )
                return
            else:
                l, r = bounds(c)
                self.apply_cues(
                    self.s.prepare_edit(
                        self.track.get_active(),
                        "edit",
                        [c["cue_id"]],
                        text(c),
                        l + (delta if kind == "left" else 0),
                        r + (delta if kind == "right" else 0),
                        dialogue=c["layout"] == "dialogue",
                        shared=self.shared.get_active(),
                    )
                )
        else:
            at = max(0, min(self.s.limit, at))
            delta = max(-at, min(self.s.limit - at, delta))
            if not delta:
                return
            self.canvas.grab_focus()
            self.selection = []
            self.busy = True
            try:
                self.list.unselect_all()
                self.loadform([min(at, at + delta), max(at, at + delta), "", False])
            finally:
                self.busy = False
            self.details.set_text(tr("Empty range · Enter text and add"))
            self.sync_checks()
            self.cue_controls()
            self.update_pin()
            self.changed = True

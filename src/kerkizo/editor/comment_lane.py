"""Comment lane geometry shared by hit testing and both timeline views."""

import math

from ..formats import bounds
from .markers import glyph, groups
from .targets import scope_of
from .widgets import center_on

LANE_TOP = 108
CUE_TOP = 136


def intervals(note):
    kind = scope_of(note)
    if kind == "cue":
        return [bounds(c) for c in note.get("quotes", [])]
    if kind == "range" and "window" in note:
        w = note["window"]
        return [(w["start_ms"], w["end_ms"])]
    if kind == "gap":
        return [(note["at_ms"], note["at_ms"])]
    return []


class CommentLane:
    @property
    def lane_top(self):
        return self.spectrum_height + 22

    @property
    def cue_top(self):
        return self.lane_top + CUE_TOP - LANE_TOP

    def note_groups(self, project):
        return groups(
            (
                (max(11, project(a)), n)
                for n in self.timeline_notes
                for a, _ in intervals(n)
                if -1 <= project(a) <= self.canvas.get_width()
            ),
            24,
        )

    def matching_notes(self, x, project):
        matches = [
            n
            for n in self.timeline_notes
            if any(project(a) - 6 <= x <= project(b) + 6 for a, b in intervals(n))
        ]
        if project == self.x:
            for px, items in self.note_groups(project):
                if abs(px - x) <= 11:
                    for n in items:
                        if n not in matches:
                            matches.append(n)
        return matches

    def paint_comments(self, cr, x, mini):
        if self.blind:
            return
        if not mini:
            cr.set_source_rgb(0.09, 0.13, 0.20)
            cr.rectangle(
                0, self.lane_top, self.canvas.get_width(), CUE_TOP - LANE_TOP - 2
            )
            cr.fill()
        y = 8 if mini else self.lane_top + 12
        notes = self.timeline_notes
        if self.anchor and not self.rebinding:
            notes = [*notes, self.anchor]
        for n in notes:
            active = n is self.focused_note or n is self.anchor
            color = {"defer": (1, 0.72, 0.27), "recheck": (1, 0.49, 0.39)}.get(
                n.get("decision"), (0.38, 0.63, 1)
            )
            cr.set_source_rgb(*((0.72, 0.9, 1) if active else color))
            for a, b in intervals(n):
                l, r = x(a), x(b)
                if a == b:
                    cr.arc(l, y, 4 if mini else 6, 0, math.tau)
                    cr.fill()
                    if not mini:
                        cr.rectangle(l - 1, y, 2, 10)
                        cr.fill()
                else:
                    h = 3 if mini else 7 if active else 4
                    cr.rectangle(l, y - h / 2, max(2, r - l), h)
                    if not mini:
                        for px in (l, r):
                            cr.rectangle(px - 1, y - 7, 2, 14)
                    cr.fill()

        if not mini:
            for px, items in self.note_groups(x):
                glyph(
                    cr,
                    px,
                    y,
                    "comment",
                    (0.66, 0.84, 1) if self.focused_note in items else (0.43, 0.69, 1),
                    len(items),
                )

    def hit_comment(self, x, project):
        if self.blind or self.preedit:
            return False
        matches = self.matching_notes(x, project)
        if not matches:
            return False
        i = next((i + 1 for i, n in enumerate(matches) if n is self.focused_note), 0)
        self.focus_comment(matches[i % len(matches)])
        return True

    def focus_comment(self, n):
        peek = None if n in self.shown_notes else n
        refresh = peek is not self.peek_note
        self.peek_note = peek
        self.focused_note = n
        if self.pages.get_visible_child_name() != "notes" or refresh:
            self.notelist()
        for note, card, button in self.note_cards:
            if note is n:
                card.add_css_class("focused-note")
                center_on(self.note_scroll, card)
            else:
                card.remove_css_class("focused-note")
        spans = intervals(n)
        if spans:
            if self.player:
                self.player.cmd("set", "pause", "yes")
            start = min(a for a, _ in spans)
            end = max(b for _, b in spans)
            self.seek(start)
            if end > self.start + self.width():
                if self.width() < (end - start) * 1.1:
                    self.fit((end - start) * 1.2 / 1000)
                self.move_view(start - self.width() * 0.06)
        self.canvas.queue_draw()
        self.mini.queue_draw()

"""ASS drag handles and rendered-ink outlines in the video viewport."""

from copy import deepcopy

from gi.repository import Gtk

from .. import presentation, projection
from ..formats import require
from ..i18n import tr
from . import output
from .diagnostics import describe as diagnostic


def viewport(width, height, aspect):
    w = min(width, round(height * aspect))
    h = min(height, round(width / aspect))
    return (width - w) // 2, (height - h) // 2, max(w, 1), max(h, 1)


def anchor(p, a):
    if "pos" in a:
        return a["pos"]
    s = p["styles"][a["style"]]
    align = int(a.get("an", s["Alignment"])) - 1
    left, right, v = [n or int(s["Margin" + k]) for n, k in zip(a["margins"], "LRV")]
    x, y = (int(p["info"]["PlayRes" + d]) for d in "XY")
    return [left, (x + left - right) / 2, x - right][align % 3], [y - v, y / 2, v][
        align // 3
    ]


class Placement:
    def __init__(self, e, menu):
        self.e = e
        self.check = Gtk.CheckButton(label=tr("ASS positioning · Show collisions"))
        menu.append(self.check)
        self.area = Gtk.DrawingArea(hexpand=True, vexpand=True, visible=False)
        self.area.set_cursor_from_name("move")
        e.video.add_overlay(self.area)
        self.area.set_draw_func(self.draw)
        self.drag = Gtk.GestureDrag()
        self.area.add_controller(self.drag)
        for signal, fn in [
            ("drag-begin", self.begin),
            ("drag-update", self.update),
            ("drag-end", self.end),
        ]:
            self.drag.connect(signal, lambda g, x, y, fn=fn: e.guard(lambda: fn(x, y)))
        self.drag.connect("cancel", lambda *_: self.clear())
        self.check.connect("toggled", lambda w: e.guard(self.toggle))
        self.last = self.start = None
        self.boxes = {}
        self.offset = (0, 0)

    def release(self):
        # GTK retains the bound draw and gesture callbacks until widget disposal.
        self.area.set_draw_func(None)
        self.area.remove_controller(self.drag)
        self.drag = self.area = self.check = self.e = None

    def toggle(self):
        if self.check.get_active():
            self.e.choose_subtitles(3)
        self.sync()

    def clear(self):
        self.start = None
        self.offset = (0, 0)
        self.area.queue_draw()

    def sync(self):
        e = self.e
        enabled = bool(
            self.check.get_active()
            and e.player
            and e.ready
            and e.sub_mode == 3
            and not e.blind
            and "presentation" in e.s.state
        )
        self.area.set_visible(enabled)
        if not enabled:
            self.last = None
            self.start = None
            self.boxes = {}
            return
        try:
            from ..geometry import active, measure
        except (ImportError, OSError, AttributeError) as exc:
            self.check.set_active(False)
            e.status.set_text(tr("Cannot load ASS bounds checker · ") + diagnostic(exc))
            return

        state = e.s.state
        a = float(e.player.prop("video-params/aspect") or 0)
        if not a:
            a = float(e.player.prop("dwidth") or 16) / float(
                e.player.prop("dheight") or 9
            )
        self.rect = viewport(self.area.get_width(), self.area.get_height(), a)
        x, y, w, h = self.rect
        if min(w, h) < 2:
            return
        rows = active(state, e.at)
        sig = (
            id(state),
            tuple(c["cue_id"] for c, _ in rows),
            self.rect,
            tuple(e.selection),
        )
        if self.last == sig:
            return
        self.last = sig
        self.clear()
        self.boxes = {}
        try:
            self.boxes = measure(state["presentation"], rows, e.at, w, h)
        except Exception as exc:
            e.status.set_text(tr("ASS bounds check failed · ") + diagnostic(exc))
            return
        problems = []
        for key, r in self.boxes.items():
            if r["outside"]:
                problems.append(tr("At screen edge, outside screen or invisible"))
            if r["collision"]:
                problems.append(tr("Text collision"))
        self.warning = " · ".join(dict.fromkeys(problems))
        self.area.set_tooltip_text(
            self.warning or tr("Drag selected cue to reposition")
        )

    def begin(self, x, y):
        e = self.e
        self.clear()
        require(
            e.player.prop("pause") == "yes"
            and not e.pending
            and not e.committing
            and not e.blind,
            tr("Pause and apply the text"),
        )
        require(len(e.selected()) == 1, tr("Select one cue"))
        k = e.selected()[0]["cue_id"]
        require(k in self.boxes, tr("Select a cue at the current time"))
        state = e.s.state
        p, b, t = projection.sources(state)
        a = presentation.event(p, k, e.current() is not b)
        self.start = (k, a, state, x, y)

    def update(self, dx, dy):
        if self.start:
            self.offset = (dx, dy)
            self.area.queue_draw()

    def end(self, dx, dy):
        if not self.start:
            return
        k, a, state, x, y = self.start
        self.clear()
        e = self.e
        require(
            e.s.state is state
            and e.sub_mode == 3
            and self.check.get_active()
            and e.player.prop("pause") == "yes",
            tr("Check playback state"),
        )
        p = deepcopy(state["presentation"])
        left, top, w, h = self.rect
        sx, sy = int(p["info"]["PlayResX"]), int(p["info"]["PlayResY"])
        box = self.boxes[k]["box"]
        if box and box[0] <= x - left <= box[2] and box[1] <= y - top <= box[3]:
            if abs(dx) + abs(dy) < 2:
                return
            ax, ay = anchor(p, a)
            nx, ny = ax + dx * sx / w, ay + dy * sy / h
        else:
            nx, ny = (x + dx - left) * sx / w, (y + dy - top) * sy / h
        a["pos"] = [max(0, min(sx, round(nx))), max(0, min(sy, round(ny)))]
        output.place(p, k, a)
        output.apply(e, dict(state, presentation=p))
        e.status.set_text(tr("ASS position · ") + str(a["pos"]))

    def draw(self, area, cr, w, h):
        if not self.boxes or self.e.blind:
            return
        x, y, _, _ = self.rect
        cr.set_line_width(2)
        for k, r in self.boxes.items():
            if not r["box"]:
                continue
            l, t, b, z = r["box"]
            cr.set_source_rgb(
                *(
                    (1, 0.22, 0.12)
                    if r["collision"] or r["outside"]
                    else (0.1, 1, 0.7)
                    if k in self.e.selection
                    else (0.4, 0.7, 1)
                )
            )
            dx, dy = self.offset if self.start and self.start[0] == k else (0, 0)
            cr.rectangle(x + l + dx - 1, y + t + dy - 1, b - l + 2, z - t + 2)
            cr.stroke()
        if self.warning:
            cr.set_source_rgba(0.56, 0.04, 0.03, 0.92)
            cr.rectangle(5, 5, 260, 23)
            cr.fill()
            cr.set_source_rgb(1, 1, 1)
            cr.set_font_size(13)
            cr.move_to(11, 21)
            cr.show_text(self.warning)

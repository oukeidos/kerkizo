"""GTK timeline. All cache mutation and drawing happens on the main thread."""

import math
import threading

import cairo
import numpy as np
from gi.repository import GLib

from ..formats import bounds
from ..i18n import tr
from . import tile_cache
from .diagnostics import describe as diagnostic
from .markers import glyph, groups
from .player import overview
from .playhead import Playhead


def palette():
    anchors = np.array([0x101522, 0x1B3554, 0x255F80, 0x41A7B3, 0x99E4D4, 0xFFDA89])
    result = np.zeros(256, dtype=np.uint32)
    for shift in (16, 8, 0):
        values = np.interp(
            np.linspace(0, 5, 256), np.arange(6), (anchors >> shift) & 255
        )
        result |= values.astype(np.uint32) << shift
    return result


COLORS = palette()


def surface_for(key, limit, cancelled):
    media, audio, channel, fingerprint, stride, start = key
    name = tile_cache.token(key, limit)
    width = min(12000 * stride, limit - start)
    indices = tile_cache.read(name, math.ceil(width / (5 * stride)))
    if indices is None:
        a = overview(media, audio, start, width, channel, stride, cancelled)
        if a is None or cancelled():
            return None
        intensity = np.clip((20 * np.log10(a[:, ::-1].T + 1e-6) + 65) / 85, 0, 1)
        indices = np.rint(intensity * 255).astype(np.uint8)
        if name == tile_cache.token(key, limit):
            tile_cache.store(name, indices)
    if name != tile_cache.token(key, limit):
        raise ValueError(tr("Media changed during analysis"))
    buf = np.ascontiguousarray(COLORS[indices])
    return cairo.ImageSurface.create_for_data(
        buf, cairo.FORMAT_RGB24, buf.shape[1], buf.shape[0]
    )


class Timeline:
    prefetch_tiles = True

    def width(self):
        return max(1, self.canvas.get_width()) * 1000 / self.zoom

    def set_start(self, ms):
        self.start = max(0, min(ms, self.length() - self.width()))

    def follow(self, on=True):
        self.following = on
        self.follow_button.set_label(
            tr("✓ Follow playback") if on else tr("↳ Go to playhead")
        )
        if on:
            self.set_start(self.display_at - self.width() * 0.42)
        self.analyze()

    def move_view(self, ms):
        self.set_start(ms)
        self.follow(False)

    def pan(self, d):
        self.move_view(self.start + self.width() * d * 0.6)

    def fit(self, v):
        self.zoom = max(
            0.1, min(4000, self.canvas.get_width() / (v or self.length() / 1000))
        )
        self.follow()

    def scale(self, d):
        self.zoom = min(4000, max(0.1, self.zoom * d))
        self.follow()

    @property
    def display_at(self):
        return self.playhead.shown if self.playhead else self.at

    def observe_playback(self, speed):
        now = GLib.get_monotonic_time() / 1000
        if self.playhead is None:
            self.playhead = Playhead(self.at, now, speed)
            self.frame_callback = self.canvas.add_tick_callback(self.animation_frame)
        else:
            self.playhead.observe(self.at, now, speed)

    def stop_motion(self):
        if self.frame_callback is not None:
            self.canvas.remove_tick_callback(self.frame_callback)
            self.frame_callback = self.playhead = None

    def animation_frame(self, widget, clock):
        limit = self.region[1] if self.region else self.length()
        self.playhead.frame(clock.get_frame_time() / 1000, limit)
        self.track_time()
        return True

    def track_time(self):
        if self.following and self.touch is None and self.canvas.get_visible():
            previous = self.start
            self.set_start(self.display_at - self.width() * 0.42)
            if previous != self.start:
                self.update_view()
        self.canvas.queue_draw()
        if not self.playhead or self.mini_at != self.at:
            self.mini_at = self.at
            self.mini.queue_draw()

    def analyze(self):
        if getattr(self, "closed", False):
            return False
        self.set_start(self.start)
        self.canvas.queue_draw()
        self.mini.queue_draw()
        self.mini_at = self.at
        self.changed = True
        self.update_view(force=True)
        return False

    def update_view(self, force=False):
        span = min(self.width(), self.length())
        now = GLib.get_monotonic_time()
        if (
            force
            or not self.playhead
            or now >= self.next_legend
            or self.start + span >= self.length()
        ):
            self.legend.set_text(
                tr("{value} – {value2} s · 0–8 kHz").format(
                    value=f"{self.start / 1000:.2f}",
                    value2=f"{(self.start + span) / 1000:.2f}",
                )
            )
            self.next_legend = now + 100_000
        if not self.player:
            return
        stride = max(1, math.ceil(span / 48000))
        size = 12000 * stride
        first = int(self.start // size) * size
        stop = min(self.s.limit, math.ceil(self.start + span))
        # Isolated review ranges jump away before either neighbor is needed.
        prefetch = self.prefetch_tiles or not self.following
        window = (stride, first, math.ceil(stop / size), prefetch)
        if not force and window == self.tile_window:
            return
        self.tile_window = window
        base = getattr(self.s, "base", {})
        fingerprint = base.get("identity", base).get("media_sha256")
        prefix = (
            self.s.media,
            self.s.audio,
            self.channel.get_active_text(),
            fingerprint,
            stride,
        )
        visible = [(*prefix, x) for x in range(first, stop, size)]
        end = first + len(visible) * size
        neighbors = (end, first - size) if prefetch else ()
        self.wanted = visible + [
            (*prefix, x) for x in neighbors if 0 <= x < self.s.limit
        ]
        self.visible_tiles = visible
        self.spec = self.cached_specs.get(visible[0]) if visible else None
        self.schedule_tile()

    def schedule_tile(self):
        if self.job is not None or self.closed:
            return
        key = next(
            (
                k
                for k in self.wanted
                if k not in self.cached_specs and k not in self.failed_tiles
            ),
            None,
        )
        if key is None:
            return
        self.job = key
        limit = self.s.limit

        def finish(surface, error):
            self.job = None
            if self.closed:
                return
            if key in self.wanted:
                if error:
                    self.failed_tiles.add(key)
                    self.status.set_text(tr("Spectrum unavailable · ") + error)
                elif surface is not None:
                    if len(self.cached_specs) >= 9:
                        stale = next(
                            k for k in self.cached_specs if k not in self.wanted
                        )
                        del self.cached_specs[stale]
                    self.cached_specs[key] = surface
                    self.spec = self.cached_specs.get(self.visible_tiles[0])
                    self.canvas.queue_draw()
                    self.mini.queue_draw()
            self.schedule_tile()

        def work():
            try:
                result = surface_for(
                    key, limit, lambda: self.closed or key not in self.wanted
                )
                GLib.idle_add(finish, result, None, priority=GLib.PRIORITY_DEFAULT)
            except Exception as exc:
                GLib.idle_add(
                    finish, None, diagnostic(exc), priority=GLib.PRIORITY_DEFAULT
                )

        self.analysis_thread = threading.Thread(target=work, daemon=True)
        self.analysis_thread.start()

    def paint_tiles(self, cr, tiles, scale, start, y, h):
        for key in tiles:
            tile = self.cached_specs.get(key)
            if tile is None:
                continue
            cr.save()
            cr.translate((key[-1] - start) * scale, y)
            cr.scale(scale * 5 * key[-2], h / 342)
            cr.set_source_surface(tile, 0, 0)
            cr.paint()
            cr.restore()

    def draw_mini(self, w, cr, width, height):
        cr.set_source_rgb(0.06, 0.08, 0.12)
        cr.paint()
        scale = width / self.length()
        if self.visible_tiles:
            prefix = self.visible_tiles[0][:-1]
            self.paint_tiles(
                cr,
                [k for k in self.cached_specs if k[:-1] == prefix],
                scale,
                0,
                2,
                height - 4,
            )
        if not self.blind:
            if self.sub_mode >= 3 and "presentation" in self.s.state:
                from ..formats import tracks
                from ..presentation import screens
                from .output import comparison

                s = self.s.state
                ts = tracks(s)
                lanes = (
                    *comparison(self)[:2],
                    *(ts[k] for k in screens(s["presentation"])),
                )
            else:
                lanes = (self.current(),)
            colors = [(0.5, 0.8, 1), (0.4, 1, 0.7), (1, 0.72, 0.38)]
            for i, track in enumerate(lanes):
                if not track:
                    continue
                cr.set_source_rgba(*colors[min(i, 2)], 0.8)
                step = min(4, (height - 4) / len(lanes))
                for cue in track["cues"]:
                    a, b = bounds(cue)
                    cr.rectangle(
                        a * scale,
                        height - 2 - step * (len(lanes) - i),
                        max(1, (b - a) * scale - 1),
                        min(3, step),
                    )
                cr.fill()
        cr.set_source_rgba(0.4, 1, 0.85, 0.16)
        cr.rectangle(
            self.start * scale, 1, min(width, self.width() * scale), height - 2
        )
        cr.fill_preserve()
        cr.set_source_rgb(0.4, 0.9, 0.8)
        cr.stroke()
        self.draw_markers(cr, lambda t: t * scale, True)
        cr.set_source_rgb(1, 0.65, 0.2)
        cr.rectangle(self.display_at * scale, 0, 2, height)
        cr.fill()

    def mini_begin(self, gesture, x, y):
        self.mini_x = x
        self.mini_y = y

    def mini_pan(self, gesture, dx, dy):
        if abs(dx) >= 3:
            self.move_view(
                (self.mini_x + dx) * self.length() / self.mini.get_width()
                - self.width() / 2
            )

    def mini_end(self, gesture, dx, dy):
        if abs(dx) < 3:
            scale = self.mini.get_width() / self.length()
            if self.mini_y < 14 and self.hit_comment(
                self.mini_x, lambda ms: ms * scale
            ):
                return
            if abs(self.mini_y - 20) <= 10 and self.open_marker(
                self.mini_x / scale, scale
            ):
                return
            self.seek(self.mini_x / scale)
        else:
            self.mini_pan(gesture, dx, dy)

    def draw_markers(self, cr, x, mini):
        self.paint_comments(cr, x, mini)

        for px, items in self.agent_groups(x):
            ms, pair, state = items[0]
            color = (
                (0.62, 0.69, 0.76)
                if state in ("read", "done", "withdrawn")
                else (1, 0.75, 0.37)
                if state == "held"
                else (1, 0.49, 0.39)
                if state == "recheck"
                else (0.79, 0.68, 1)
            )
            if mini:
                cr.set_source_rgb(*color)
                cr.arc(px, 20, 3, 0, 2 * math.pi)
                cr.fill()
            else:
                glyph(cr, px, 35, state if pair[0] else "notice", color, len(items))

    def agent_groups(self, project):
        return groups(
            (
                (max(11, project(m[0])), m)
                for m in self.markers
                if -1 <= project(m[0]) <= self.canvas.get_width()
            ),
            24,
        )

    def agent_hits(self, x, project):
        return [
            m
            for px, items in self.agent_groups(project)
            if abs(x - px) <= 11 or any(abs(x - project(v[0])) <= 6 for v in items)
            for m in items
        ]

    def marker_tip(self, widget, x, y, keyboard, tip):
        if self.blind or self.touch or self.drag_message:
            return False
        if self.lane_top <= y < self.cue_top:
            items = self.matching_notes(x, self.x)
            if items:
                tip.set_text("\n".join(n["memo"][:120] for n in items[:4]))
                return True
        if abs(y - 35) <= 11:
            hits = self.agent_hits(x, self.x)
            if hits:
                from .inbox import masked

                tip.set_text(
                    "\n".join(
                        state
                        + " · "
                        + (
                            (tr("Blind listening") if masked(i) else i["prompt"])
                            if r
                            else i["message"]["title"]
                        )[:120]
                        for _, (r, i), state in hits[:4]
                    )
                )
                return True
        tip.set_text(self.pointer_hint(x, y))
        return True

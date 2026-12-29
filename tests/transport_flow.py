"""GTK transport and timeline regression with a real decoder and null output."""

import os
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from kerkizo.editor.app import Editor, Gdk, GLib, options, put, string


def pump(until, seconds=6):
    end = time.monotonic() + seconds
    while not until():
        assert time.monotonic() < end, "GTK timeout"
        GLib.MainContext.default().iteration(False)
        time.sleep(0.003)


with TemporaryDirectory() as tmp:
    os.environ["XDG_CACHE_HOME"] = tmp
    media = Path(tmp) / "test.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=160x96:r=25:d=24",
            "-f",
            "lavfi",
            "-i",
            "sine=d=24",
            "-c:a",
            "pcm_s16le",
            "-c:v",
            "mpeg4",
            media,
        ],
        check=True,
    )
    opt = options(["--media", str(media)])
    opt.smoke = True

    frames = []

    class Trial(Editor):
        def draw(self, *args):
            if self.playhead:
                frames.append((self.at, self.display_at, self.start))
            super().draw(*args)

        def smoke(self):
            return False

    ed = Trial(opt)
    try:
        pump(lambda: ed.ready and ed.spec and ed.canvas.get_width() > 0)
        # Simulate a failed load without depending on the host's audio devices.
        ed.seek(2320)
        ed.player.cmd("stop")
        ed.reset_startup()
        pump(ed.retry_media.get_visible)
        ed.retry_media.emit("clicked")
        pump(lambda: ed.ready and abs(ed.at - 2320) < 50)
        assert not ed.retry_media.get_visible()
        print("Retry idle player with position preserved OK")
        ed.seek(4000)
        for i, step in enumerate((100, 500, 1000, 2000, 5000, 10000), 1):
            ed.interval.set_active(i)
            ed.forward.emit("clicked")
            assert ed.at == 4000 + step
            ed.backward.emit("clicked")
            assert ed.at == 4000
        ed.body.grab_focus()
        assert not ed.shortcut(None, Gdk.KEY_Left, 0, 0)
        ed.note.emit("preedit-changed", "ㅎ")
        assert not ed.shortcut(None, Gdk.KEY_F8, 0, 0)
        ed.note.emit("preedit-changed", "")
        ed.pad.set_text("100")
        ed.left.set_text("600")
        ed.right.set_text("1000")
        assert ed.shortcut(None, Gdk.KEY_F8, 0, 0)
        assert ed.region == (500, 1100, False)
        pump(lambda: not ed.region and ed.player.prop("pause") == "yes")
        assert abs(ed.at - 1100) < 65, ed.at
        ed.interval.set_active(0)
        pump(lambda: ed.player.prop("seeking") == "no")
        before = ed.at
        ed.jump(1)
        pump(lambda: ed.at > before)
        assert ed.at - before <= 80
        ed.repeat()
        assert ed.player.prop("ab-loop-a") not in ("", "no")
        pump(lambda: ed.at >= 900)
        pump(lambda: ed.at < 800)
        assert ed.display_at < 875
        ed.repeat()
        assert not ed.region and ed.player.prop("pause") == "yes"
        ed.seek(5400)
        ed.replay()
        assert ed.region == (3400, 5400, False)
        ed.jump(-1, 500)
        assert not ed.region and ed.at == 2900
        ed.player.cmd("set", "pause", "yes")
        print(
            "GTK intervals, focus, frame step, listen once, replay and native repeat OK"
        )
        ed.fit(4)
        ed.seek(7000)
        ed.player.cmd("set", "speed", "0.5")
        ed.player.cmd("set", "pause", "no")
        pump(lambda: ed.at >= 7200 and ed.playhead)
        frames.clear()
        tiles = ed.visible_tiles
        pump(lambda: ed.at >= 7700)
        assert ed.visible_tiles is tiles
        assert any(
            a == b and x < y and left < right
            for (a, x, left), (b, y, right) in zip(frames, frames[1:])
        )
        assert all(abs(x - a) <= 75 for a, x, _ in frames)
        assert all(abs(x - left - ed.width() * 0.42) < 0.01 for _, x, left in frames)
        ed.capture_ui()
        assert ed.ui["at"] == ed.at and isinstance(ed.at, int)
        ed.player.cmd("set", "speed", "1.5")
        pump(lambda: ed.at >= 7900 and ed.playhead.speed == 1.5)
        ed.player.cmd("set", "pause", "yes")
        pump(lambda: ed.frame_callback is None)
        assert (
            ed.at == ed.display_at and abs(ed.start + ed.width() * 0.42 - ed.at) < 0.01
        )
        ed.player.cmd("set", "speed", "1")
        print("GTK interpolated display, exact capture, speed change, pause OK")
        ed.seek(3400)
        assert ed.display_at == ed.at == 3400
        ed.player.cmd("set", "pause", "no")
        pump(lambda: ed.at > 4600)
        assert ed.start < ed.at < ed.start + ed.width() and ed.start > 2000
        ed.begin(None, 400, 40)
        start = ed.start
        pump(lambda: ed.at > 4800)
        assert ed.start == start
        ed.finish(200)
        assert (
            ed.interval_selection
            == tuple(round(start + px * 1000 / ed.zoom) for px in (400, 600))
            and not ed.pending
        )
        ed.clear_span()
        ed.space_pan = True
        ed.begin(None, 400, 40)
        ed.space_pan = False
        ed.drag_preview(None, -200, 0)
        ed.finish(-200)
        position = ed.start
        pump(lambda: ed.at > 5300)
        assert not ed.following and ed.start == position
        ed.follow_button.emit("clicked")
        assert ed.following and ed.start != position
        ed.player.cmd("set", "pause", "yes")
        ed.play_button.grab_focus()
        assert not ed.shortcut(None, Gdk.KEY_comma, 0, Gdk.ModifierType.CONTROL_MASK)
        ed.seek(11600)
        ed.track_pointer(None, 300, 70)
        anchor = ed.start + 300000 / ed.zoom
        assert ed.wheel(None, 0, -1)
        assert not ed.following and abs(ed.x(anchor) - 300) < 0.01
        assert not ed.wheel(None, 1, 0)
        ed.fit(4)
        ed.seek(11600)
        pump(
            lambda: (
                len(ed.visible_tiles) == 2
                and all(k in ed.cached_specs for k in ed.visible_tiles)
            )
        )
        tiles = ed.visible_tiles.copy()
        ed.player.cmd("set", "pause", "no")
        pump(lambda: ed.at > 12500)
        assert ed.visible_tiles == tiles
        ed.mini_begin(None, ed.mini.get_width() * 0.85, 0)
        ed.mini_end(None, 0, 0)
        assert ed.at == 20400 and ed.spec is ed.cached_specs[tiles[1]]
        ed.pan(100)
        assert abs(ed.start + ed.width() - 24000) < 1
        ed.fit(0)
        assert abs(ed.width() - 24000) < 1 and ed.start < 1
        print(
            "GTK continuous follow, manual pan, resume, tile boundary and overview OK"
        )
        ed.player.cmd("set", "pause", "yes")
        put(ed.body, "본문 초안")
        ed.seek(6000)
        ed.note.emit("preedit-changed", "ㅂ")
        ed.seek(7200)
        ed.note.emit("preedit-changed", "")
        put(ed.note, "발음 확인")
        ed.add_note.emit("clicked")
        assert (
            ed.s.notes[0]["at_ms"] == 6000
            and ed.pages.get_visible_child_name() == "notes"
        )
        ed.edit_note(ed.s.notes[0])
        put(ed.note, "한글 수정")
        ed.seek(8400)
        ed.addnote()
        assert ed.s.notes[0]["at_ms"] == 6000 and len(ed.s.notes) == 1
        ed.edit_note(ed.s.notes[0])
        ed.seek(9000)
        ed.pin_button.emit("clicked")
        assert ed.rebinding and not ed.add_note.get_sensitive()
        ed.pin_button.emit("clicked")
        ed.addnote()
        assert ed.s.notes[0]["at_ms"] == 9000
        ed.cue_tab.emit("clicked")
        assert string(ed.body) == "본문 초안" and ed.s.notes[0]["memo"] == "한글 수정"
        ed.delete_note(ed.s.notes[0])
        assert not ed.s.notes
        print(
            "GTK Korean composition anchor, comment edit, retarget, tabs and delete OK"
        )
        ed.player.cmd("stop")
        ed.reset_startup()
        pump(ed.retry_media.get_visible)
        media.touch()
        try:
            ed.retry_playback()
        except ValueError as exc:
            assert "미디어 변경" in str(exc)
        else:
            raise AssertionError("Changed media must be reopened")
        assert ed.retry_media.get_visible()
        print("Retry refused after external change OK")
    finally:
        ed.win.close()

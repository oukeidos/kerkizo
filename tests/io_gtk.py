"""Exercise the production asynchronous launch path with a real GTK loop."""

import argparse
import shutil
import subprocess
import threading
import time
from unittest.mock import patch

from io_meter import emit, sandbox, stats
from recovery import make

from kerkizo import store
from kerkizo.editor import session
from kerkizo.editor.app import GLib, options
from kerkizo.editor.desktop import Desktop


def pump(ready, limit=20):
    end = time.monotonic() + limit
    while not ready():
        GLib.MainContext.default().iteration(False)
        assert time.monotonic() < end, "GTK timeout"
        time.sleep(0.001)


def test(large):
    with sandbox() as root:
        u = make(root)
        media = root / "first.mkv"
        if large:
            assert shutil.disk_usage(root).free > 3 * 1024**3
        size = "1280x720" if large else "160x90"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"color=s={size}:r=12:d=132",
                "-f",
                "lavfi",
                "-i",
                "sine=r=24000:d=132",
                "-c:v",
                "rawvideo" if large else "mpeg4",
                "-ac",
                "2",
                "-c:a",
                "pcm_s16le",
                "-fflags",
                "+bitexact",
                media,
            ],
            check=True,
        )
        app = Desktop(options([]), background_open=True)
        assert app.register()
        app.activate()
        home = app.home
        opened = []
        bad = app.open_file(root / "absent.srt")
        pump(lambda: bad not in app.get_windows())
        assert app.home is home and app.message.get_text()
        # Stop after the history walk, before either the cache or a lease is published.
        paused = threading.Event()
        resume = threading.Event()
        collect = store.collect

        def hold(*args, **kwargs):
            paused.set()
            assert resume.wait(8)
            return collect(*args, **kwargs)

        unit_opt = options(["--unit", str(u), "--smoke"])
        with patch.object(store, "collect", hold):
            busy = app.launch(unit_opt, after=opened.append)
            try:
                cancel = busy.get_child().get_last_child()
                message = cancel.get_prev_sibling()
                pump(lambda: paused.is_set() and "이력" in message.get_text())
                assert cancel.get_label() == "취소"
                cancel.emit("clicked")
                pump(lambda: not cancel.get_sensitive())
            finally:
                resume.set()
            pump(lambda: busy not in app.get_windows())
        assert not opened and app.home is home and "취소" in app.message.get_text()
        assert not store.verified(u)["prefix"]
        print("History progress and cancellation before editor launch OK")

        entered = threading.Event()
        release = threading.Event()
        original = session.probe

        def slow(*args):
            assert threading.current_thread() is not threading.main_thread()
            entered.set()
            assert release.wait(5)
            return original(*args)

        opt = options(["--media", str(media), "--smoke"])
        times = []
        start = time.monotonic()
        with patch.object(session, "probe", slow):
            busy = app.launch(opt, after=opened.append)
            returned = time.monotonic()
            timer = GLib.timeout_add(10, lambda: times.append(time.monotonic()) or True)
            try:
                pump(lambda: entered.is_set() and busy.get_mapped() and len(times) >= 4)
                release.set()
                began = time.monotonic()
                pump(lambda: opened)
            finally:
                release.set()
                GLib.source_remove(timer)
        ed = opened.pop()
        ed.smoke = lambda: False
        assert busy not in app.get_windows() and app.home is None
        pump(lambda: ed.ready and ed.spec)
        emit(
            size=media.stat().st_size,
            dispatch=(returned - start) * 1000,
            load_and_show=(time.monotonic() - began) * 1000,
            heartbeat=stats([(b - a) * 1000 for a, b in zip(times, times[1:])]),
        )
        ticks = []
        ed.toggle_play()
        for _ in range(40):
            GLib.MainContext.default().iteration(False)
            time.sleep(0.02)
            t = time.perf_counter()
            ed.tick()
            ticks.append((time.perf_counter() - t) * 1000)
        ed.toggle_play()
        assert ed.at > 200
        emit(tick_playing=stats(ticks))
        replacement = root / "samplemain.mkv"
        assert replacement.is_file()
        busy = ed.files.connect_media(replacement, 0)
        replacement.touch()
        pump(lambda: busy not in app.get_windows())
        assert ed.s.media == media and "미디어" in ed.status.get_text()
        busy = ed.files.connect_media(replacement, 0)
        pump(lambda: busy not in app.get_windows())
        assert ed.s.media == replacement
        print("Media replacement and external change guard OK")
        ed.win.close()
        app.launch(options(["--unit", str(u), "--smoke"]), after=opened.append)
        pump(lambda: opened)
        ed = opened.pop()
        ed.smoke = lambda: False
        assert ed.s.unit == u
        pump(lambda: ed.ready)
        ed.win.close()
        print("Async error, media and project launch OK")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--large", action="store_true")
    test(p.parse_args().large)

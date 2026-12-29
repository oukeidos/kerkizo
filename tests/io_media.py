"""Use a real MKV and production timeline scheduler, without a display or audio device."""

import argparse
import shutil
import subprocess
import time
from types import SimpleNamespace
from unittest.mock import Mock

from gi.repository import GLib
from io_meter import Meter, emit, sandbox

from kerkizo.editor.player import Player
from kerkizo.editor.session import probe
from kerkizo.editor.timeline import Timeline
from kerkizo.store import probe_media, stamp


def wait(player, t):
    end = time.monotonic() + 10
    while time.monotonic() < end:
        player.frame(320, 180)
        if (
            abs(float(player.prop("time-pos") or -1) - t) < 0.09
            and player.prop("seeking") == "no"
        ):
            return
    raise TimeoutError(t)


def seek(player, t):
    player.cmd("seek", t, "absolute+exact")
    wait(player, t)


class Tiles(Timeline):
    def __init__(self, path):
        self.s = SimpleNamespace(media=path, audio=0, limit=132000)
        self.canvas = self.mini = self.legend = self.channel = self.status = Mock()
        self.canvas.get_width.return_value = 1000
        self.channel.get_active_text.return_value = "mono"
        self.player = True
        self.at = 0
        self.job = None
        self.closed = False
        self.cached_specs = {}
        self.failed_tiles = set()

    def length(self):
        return self.s.limit

    def load(self, start, zoom=100):
        self.start = start
        self.zoom = zoom
        self.analyze()
        end = time.monotonic() + 30
        while self.job is not None:
            assert time.monotonic() < end
            GLib.MainContext.default().iteration(False)
            time.sleep(0.001)
        assert not self.failed_tiles and len(self.cached_specs) <= 9
        return self.cached_specs[self.visible_tiles[0]]


def bench(large):
    m = Meter()
    with sandbox() as root:
        path = root / "media.mkv"
        assert shutil.disk_usage(root).free > (3 if large else 1) * 1024**3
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
                path,
            ],
            check=True,
        )
        key = stamp(path)
        first = m.sample("verify-first", probe_media, path, key)
        emit(size=key[2], digest=first[0])
        for _ in range(5):
            assert m.sample("verify-hit", probe_media, path, stamp(path)) == first
        assert m.sample("independent-probe", probe, path, 0) == (132000, first[0])
        player = m.sample("decoder", Player, path, True)
        try:
            m.sample("first-frame", wait, player, 0)
            for t in [12, 89, 1, 131, 31, 86, 3, 119, 6, 125]:
                m.sample("seek", seek, player, t)
        finally:
            player.close()
        tiles = Tiles(path)
        tiles.s.base = {"media_sha256": first[0]}
        surface = m.sample("first-tiles", tiles.load, 0)
        m.sample("neighbor", tiles.load, 12000)
        for _ in range(10):
            assert m.sample("revisit", tiles.load, 0) is surface
            assert not m.rows["revisit"][-1]["events"].get("subprocess.Popen")
        for start in range(24000, 132000, 12000):
            m.sample("pan", tiles.load, start)
        assert m.sample("evicted", tiles.load, 0) is not surface
        assert not m.rows["evicted"][-1]["events"].get("subprocess.Popen")
        m.sample("overview", tiles.load, 0, 8)
        tiles.channel.get_active_text.return_value = "c0"
        assert m.sample("channel", tiles.load, 0) is not surface
        assert key == stamp(path)
        m.report(size=key[2])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--large", action="store_true")
    bench(parser.parse_args().large)

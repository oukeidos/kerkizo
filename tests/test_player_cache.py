"""Exercise the editor's libmpv cache without a display or audio device."""

import subprocess
import time

import pytest

from kerkizo.editor import player


@pytest.mark.parametrize("minor", [0, 1])
def test_older_libmpv_keeps_cache_defaults(monkeypatch, minor):
    monkeypatch.setattr(player, "client_api_version", lambda: (2 << 16) | minor)
    assert player._cache_options() == {}


def test_time_based_refill_enabled_from_api_2_2(monkeypatch):
    monkeypatch.setattr(player, "client_api_version", lambda: (2 << 16) | 2)
    assert player._cache_options()["demuxer-hysteresis-secs"] == "10"


@pytest.mark.skipif(
    player.client_api_version() < player.MIN_CACHE_API,
    reason="Time-based refill requires mpv 0.37 or later",
)
def test_editor_cache_seeks_and_refill(tmp_path):
    video = tmp_path / "sample.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=96x64:r=10:d=150",
            "-c:v",
            "mpeg4",
            "-g",
            "10",
            video,
        ],
        check=True,
    )
    p = player.Player(video, silent=True)

    def wait_at(target, expected):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            p.stream(96, 64)
            pos = float(p.prop("time-pos") or -1)
            ahead = float(p.prop("demuxer-cache-duration") or -1)
            if p.prop("seeking") == "no" and abs(pos - target) < 0.2:
                if abs(ahead - expected) < 2:
                    return
            time.sleep(0.01)
        pytest.fail(
            f"Expected {expected}s buffered at {target}s, got {ahead}s at {pos}s"
        )

    try:
        assert float(p.prop("options/demuxer-hysteresis-secs")) == 10
        assert p.prop("options/cache") == "yes"
        assert float(p.prop("options/cache-secs")) == 60
        assert int(p.prop("options/demuxer-max-bytes")) == 1024**3
        assert int(p.prop("options/demuxer-max-back-bytes")) == 512 * 1024**2
        wait_at(0, 60)
        # A nearby forward seek and a rewind reuse the original buffer.
        # A seek past the refill threshold should bring it back to a minute.
        for target, expected in [(20, 40), (10, 50), (48, 12), (54, 60)]:
            p.cmd("seek", target, "absolute+exact")
            wait_at(target, expected)
    finally:
        p.close()

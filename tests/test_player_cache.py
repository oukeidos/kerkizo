"""Exercise the editor's libmpv cache without a display or audio device."""

import subprocess
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from kerkizo.editor import player


@pytest.mark.parametrize("minor", [0, 1])
def test_older_libmpv_keeps_cache_defaults(monkeypatch, minor):
    monkeypatch.setattr(player, "client_api_version", lambda: (2 << 16) | minor)
    assert player._cache_options() == {}
    p = player.Player.__new__(player.Player)
    p._read_ahead = player.NORMAL_BUFFER
    p.cmd = Mock()
    p.set_read_ahead((8, 2))
    p.cmd.assert_not_called()


def test_time_based_refill_enabled_from_api_2_2(monkeypatch):
    monkeypatch.setattr(player, "client_api_version", lambda: (2 << 16) | 2)
    assert player._cache_options()["demuxer-hysteresis-secs"] == "10"


def test_changes_use_neighbor_gaps_and_range_length():
    a = [0, 4000]
    b = [14000, 18000]
    c = [29000, 33000]
    assert player.change_buffer([a, b, c], None) == (60, 10)
    assert player.change_buffer([b, c], a[1]) == (60, 10)
    assert player.change_buffer([c], b[1]) == (8, 2)
    assert player.change_buffer([c], None) == (60, 10)
    assert player.change_buffer([[0, 12400], c], None) == (16, 2)
    assert player.change_buffer([[50000, 120000]], 10000) == (60, 10)


@pytest.fixture
def playback(tmp_path):
    if player.client_api_version() < player.MIN_CACHE_API:
        pytest.skip("Time-based refill requires mpv 0.37 or later")
    video = tmp_path / "sample.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=96x64:r=10:d=540",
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
            tolerance = 0.2 if p.prop("pause") == "yes" else 1.5
            if p.prop("seeking") == "no" and abs(pos - target) < tolerance:
                if abs(ahead - expected) < 2:
                    return
            time.sleep(0.01)
        pytest.fail(
            f"Expected {expected}s buffered at {target}s, got {ahead}s at {pos}s"
        )

    try:
        yield p, wait_at
    finally:
        p.close()


def test_editor_cache_seeks_and_refill(playback):
    p, wait_at = playback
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


def test_review_stops_without_refilling_and_restores_on_resume(playback):
    from kerkizo.editor.app import Editor

    p, wait_at = playback
    ed = Editor.__new__(Editor)
    ed.player = p
    ed.s = SimpleNamespace(limit=540000)
    ed.ready, ed.blind, ed.region = True, False, None
    ed.retry_media = Mock()
    ed.retry_media.get_visible.return_value = False
    ed.stop_motion = ed.follow = ed.live_point = ed.status = Mock()
    wait_at(0, 60)
    spans = [[100000, 104000], [200000, 204000], [210000, 214000], [310000, 314000]]
    ed.play_changes(spans)
    wait_at(100, 8)
    assert float(p.prop("options/demuxer-hysteresis-secs")) == 2
    ed._finish_region()
    wait_at(200, 60)
    ed._finish_region()
    wait_at(210, 50)
    ed._finish_region()
    wait_at(310, 8)
    ed._finish_region()
    wait_at(314, 4)
    assert p.prop("pause") == "yes"
    assert ed.region is None and not ed.review_queue
    assert float(p.prop("options/cache-secs")) == 8
    ed.toggle_play()
    wait_at(314, 60)
    assert float(p.prop("options/demuxer-hysteresis-secs")) == 10

    # F7 stops the queue without refilling it. An ordinary seek cancels it too.
    ed.play_changes(spans)
    ed.toggle_play()
    assert p.prop("pause") == "yes" and not ed.review_queue
    assert float(p.prop("options/cache-secs")) == 8
    ed.toggle_play()
    assert float(p.prop("options/cache-secs")) == 60
    ed.play_changes(spans)
    ed.seek(410000)
    wait_at(410, 60)
    assert ed.region is None and not ed.review_queue

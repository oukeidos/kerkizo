"""Timestamp and read-ahead checks for the production timeline."""

import subprocess
import time
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from gi.repository import GLib

from kerkizo.editor import player
from kerkizo.editor.app import Editor
from kerkizo.formats import digest


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    path = tmp_path_factory.mktemp("spectrum") / "pulses.mkv"
    # Pulses every 12 s, then real 50 ms and 6 s PTS gaps. Track 2 starts
    # late enough to force a retry even with a perfectly indexed container.
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=64x64:r=10:d=146",
            "-f",
            "lavfi",
            "-i",
            "aevalsrc='if(lt(mod(t,12),0.010),sin(6283*t),0)':s=24000:d=139",
            "-itsoffset",
            "136.25",
            "-f",
            "lavfi",
            "-i",
            "aevalsrc='if(lt(t,0.010),sin(6283*t),0)':s=24000:d=9",
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-map",
            "2:a",
            "-filter:a:0",
            "asetpts='PTS+(0.05*gte(T,114)+6*gte(T,125))/TB'",
            "-c:v",
            "mpeg4",
            "-g",
            "10",
            "-c:a",
            "pcm_s16le",
            "-output_ts_offset",
            "2.75",
            path,
        ],
        check=True,
    )
    return path


def test_short_seek_and_late_audio_retry(media, monkeypatch):
    calls = []
    decode = subprocess.check_output

    def record(command):
        i = command.index("-i")
        calls.append(command[i - 2 : i])
        return decode(command)

    monkeypatch.setattr(player.sp, "check_output", record)
    # A real second of digital silence before the pulse is still a valid seek.
    sound = player.spectrum(media, 0, 136, 4, "c0")
    assert calls == [["-ss", "134"]]
    assert sound.max() > 1 and abs(sound.max(1).argmax() * 5 - 2055) <= 5
    calls.clear()
    late = player.spectrum(media, 1, 132, 6)
    assert calls == [["-ss", "130"], ["-ss", "12"]]
    assert late.max() > 1 and abs(late.max(1).argmax() * 5 - 4255) <= 5


def test_seek_error_retries_once_and_reports_persistent_errors(monkeypatch):
    error = subprocess.CalledProcessError(1, ["ffmpeg"])
    decode = Mock(side_effect=[error, b"pcm", error, error])
    monkeypatch.setattr(player.sp, "check_output", decode)
    assert player._samples("clip.mkv", 0, 136, 4, "mono") == b"pcm"
    with pytest.raises(subprocess.CalledProcessError):
        player._samples("clip.mkv", 0, 136, 4, "mono")
    assert decode.call_count == 4


def test_detail_matches_overview_across_gaps_and_edges(media):
    def peaks(start, width, stride=1):
        return player.overview(media, 0, start, width, "mono", stride, lambda: False)

    full = peaks(0, 144000)
    assert full.shape == (28800, 342)
    assert not full[126000 // 5 : 131000 // 5].any()
    for start, peak in [
        (12000, 12005),
        (60000, 60005),
        (120000, 120055),
        (132000, 138055),
    ]:
        tile = peaks(start, 12000)
        reference = full[start // 5 : (start + 12000) // 5]
        for bins in [tile, reference]:
            assert bins.max() > 1
            assert abs(start + bins.max(1).argmax() * 5 - peak) <= 5
    pooled = peaks(0, 144000, 13)
    assert np.allclose(
        pooled, np.maximum.reduceat(full, np.arange(0, len(full), 13), axis=0)
    )


def test_change_review_analyzes_visible_tiles_and_resumes_prefetch(
    media, tmp_path, monkeypatch
):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    ed = Editor.__new__(Editor)
    ed.s = SimpleNamespace(
        media=media, audio=0, limit=146000, base={"media_sha256": digest(media)}
    )
    ed.player = Mock()
    ed.ready = True
    ed.blind = ed.closed = False
    ed.region = ed.job = ed.playhead = ed.frame_callback = None
    ed.retry_media = Mock()
    ed.retry_media.get_visible.return_value = False
    ed.canvas = ed.mini = ed.follow_button = ed.legend = ed.status = ed.channel = Mock()
    ed.canvas.get_width.return_value = 1200
    ed.channel.get_active_text.return_value = "mono"
    ed.live_point = Mock()
    ed.zoom = 200
    ed.cached_specs = {}
    ed.failed_tiles = set()

    context = GLib.MainContext.default()

    def settle(prefetch):
        deadline = time.monotonic() + 5
        while ed.job is not None:
            assert time.monotonic() < deadline
            ed.analysis_thread.join(timeout=5)
            assert not ed.analysis_thread.is_alive()
            context.iteration(False)
        assert not ed.failed_tiles and ed.spec is not None
        assert all(k in ed.cached_specs for k in ed.wanted)
        assert len(ed.wanted) == len(ed.visible_tiles) + (2 if prefetch else 0)

    ed.play_changes([[24000, 28000], [72000, 76000], [82000, 86000], [120000, 124000]])
    for prefetch in [False, True, True, False]:
        settle(prefetch)
        ed._finish_region()
    assert ed.region is None and not ed.review_queue and ed.at == 124000
    settle(False)
    ed.pan(-1)
    settle(True)
    ed.follow()
    settle(False)
    ed.player.prop.side_effect = {"eof-reached": "no", "pause": "yes"}.__getitem__
    ed.toggle_play()
    ed.update_view()
    settle(True)

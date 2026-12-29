"""Uninterrupted synthetic playback. Pixel timing does not measure device output."""

import sys
import time

import numpy as np
from io_meter import emit, sandbox, stats
from output_sync import generate

from kerkizo.editor.player import Player
from kerkizo.formats import digest


def play(root, intervals):
    media = root / "clock.mkv"
    srt = root / "clock.srt"
    emit(sha=digest(media), srt=digest(srt), intervals=intervals)
    player = Player(media, True)
    try:
        received = [[], []]
        lit = [False, False]
        player.stream(640, 360)
        start = time.monotonic()
        while not player.prop("duration") or player.prop("seeking") != "no":
            assert time.monotonic() - start < 10
            time.sleep(0.01)
        player.cmd("sub-add", srt, "select")
        start = last = time.monotonic()
        player.cmd("set", "pause", "no")
        frames = 0
        report = 60
        while True:
            raw = player.stream(640, 360)
            now = time.monotonic()
            elapsed = now - start
            if raw is not None:
                last = now
                frames += 1
                image = np.frombuffer(raw, dtype=np.uint8).reshape(360, 640, 4)
                signals = [
                    bool(image[64, 64, 0] > 170),
                    bool(np.any(image[180:, :, 0] > 170)),
                ]
                for i, active in enumerate(signals):
                    if lit[i] != active:
                        received[i].append(elapsed * 1000)
                        lit[i] = active
            if elapsed >= report:
                emit(
                    elapsed=elapsed,
                    frames=frames,
                    edges=list(map(len, received)),
                    drops=player.prop("frame-drop-count"),
                )
                report += 60
            if elapsed >= intervals * 10 + 2.5 and player.prop("eof-reached") == "yes":
                break
            assert now - last < 8 and elapsed < intervals * 10 + 15
            time.sleep(0.008)
        a, b = received
        emit(
            duration=elapsed,
            frames=frames,
            edges=[len(a), len(b)],
            vo_drops=player.prop("frame-drop-count"),
            decoder_drops=player.prop("decoder-frame-drop-count"),
        )
        assert len(a) == len(b) == 2 * (intervals + 1)
        for j, kind in enumerate(["on", "off"]):
            delta = stats(abs(x - y) for x, y in zip(a[j::2], b[j::2]))
            emit(
                edge=kind, signal_to_subtitle_ms=delta, signal_span_ms=a[-2 + j] - a[j]
            )
            assert delta["p95"] <= 40 and delta["maximum"] <= 80
    finally:
        player.close()


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 360
    with sandbox() as folder:
        root = folder / "target"
        generate(root, n)
        play(root, n)

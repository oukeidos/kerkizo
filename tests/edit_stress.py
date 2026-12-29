"""Bounded editor state and resource checks under repeated use."""

import gc
import threading
from pathlib import Path
from types import SimpleNamespace

from io_meter import sandbox, stats
from longform import emit, inputs, measure, setup

from kerkizo.editor.player import Player
from kerkizo.editor.session import Session
from kerkizo.formats import text


def sample():
    return dict(
        fd=len(list(Path("/proc/self/fd").iterdir())),
        rss_pages=int(Path("/proc/self/statm").read_text().split()[1]),
        threads=threading.active_count(),
    )


with sandbox() as root:
    u = setup(root, 3000, inputs(root, 3000))
    args = SimpleNamespace(unit=u, media=None, audio=0, desktop=True)
    s = Session(args)
    cues = s.state["tracks"][1]["cues"]
    index = s.cue_index(cues)
    for i in range(10000):
        j = i * 37 % len(cues)
        assert index.selected([cues[j]["cue_id"]]) == [cues[j]]
        assert list(index.intersect(j * 3000, j * 3000 + 1)) == [j]
    elapsed = []
    for i in range(1000):
        j = i % 3000
        key = cues[j]["cue_id"]

        def cycle():
            plan = s.prepare_edit(
                1, "edit", [key], f"변경{i}", 3000 * j, 3000 * j + 2000
            )
            s.apply_edit(*plan, persist=False)
            s.restore(False, persist=False)
            assert text(s.state["tracks"][1]["cues"][j]) == text(cues[j])
            s.restore(True, persist=False)
            assert text(s.state["tracks"][1]["cues"][j]) == f"변경{i}"

        elapsed.append(measure(cycle)[1])
        if i % 100 == 99:
            s.save()
            emit(cycles=i + 1, ms=stats(elapsed[-100:]), **sample())
    assert len(s.undo) == 100 and not s.redo
    s.lease.close()
    s = None
    start = sample()
    for i in range(100):
        s = Session(args)
        assert text(s.state["tracks"][1]["cues"][999]) == "변경999"
        p = Player(s.media, True)
        p.stream(320, 180)
        p.close()
        s.lease.close()
        p = s = None
        if i % 10 == 9:
            gc.collect()
            current = sample()
            emit(reopens=i + 1, **current)
            assert (
                current["fd"] <= start["fd"] + 2
                and current["threads"] == start["threads"]
            )

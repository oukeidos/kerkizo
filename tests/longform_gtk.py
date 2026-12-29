"""GTK timing and crash-safe draft serialization on a synthetic long unit."""

import json
import os
import statistics
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from longform import emit, inputs, measure, setup
from recovery import current

from kerkizo.api import core
from kerkizo.editor.app import Editor, GLib, put


class Trial(Editor):
    def smoke(self):
        return False


def pump(fn, t=20):
    end = time.monotonic() + t
    while not fn():
        GLib.MainContext.default().iteration(False)
        assert time.monotonic() < end
        time.sleep(0.001)


n = int(sys.argv[1])
with TemporaryDirectory() as folder:
    root = Path(folder)
    os.environ["XDG_CACHE_HOME"] = str(root / "cache")
    k = int(sys.argv[2]) if len(sys.argv) > 2 else 2
    assert k >= 2
    u = setup(root, n, inputs(root, n), candidates=k - 2)
    emit(n=n, tracks=k)
    e = Trial(SimpleNamespace(unit=u, media=None, audio=0, smoke=True))
    pump(lambda: e.ready and e.spec and e.canvas.get_width() > 0)
    e.track.set_active(1)
    e.list.select_row(e.list.get_row_at_index(0))
    e.flush()
    first = e.s.file.read_bytes()
    positions = []
    for i in range(12):
        e.at = 90000 + 500 * i
        e.track_time()
        positions.append(measure(e.flush, True)[1])
    assert first == e.s.file.read_bytes()
    emit(n=n, gtk_position=positions, median=statistics.median(positions))
    writes = []
    for i in range(8):
        put(e.note, f"내용 {i}")
        e.changed = True
        writes.append(measure(e.flush, True)[1])
        assert e.s.draft_job
        pump(lambda: e.s.draft_job is None)
        assert json.loads(e.s.file.read_bytes())["ui"]["note"] == f"내용 {i}"
    emit(n=n, gtk_draft=writes, median=statistics.median(writes))
    e.reset_note()
    key = e.current()["cues"][0]["cue_id"]
    plan = e.s.prepare_edit(1, "edit", [key], "새 대사", 0, 2000)
    _, elapsed = measure(e.apply_cues, plan)
    assert e.visible[0]["lines"][0]["text"] == "새 대사"
    pump(lambda: getattr(e, "_sub_job", None) is None)
    assert any("새 대사" in path.read_text() for path in e.subfiles)
    assert (
        e.list.get_row_at_index(0).get_child().get_last_child().get_text() == "새 대사"
    )
    done = []
    _, start = measure(e.commit, lambda: done.append(True))
    print("start", elapsed, start)
    assert e.committing and e.close()
    beats = []

    def beat():
        beats.append(time.monotonic())
        return e.committing

    GLib.timeout_add(10, beat)
    pump(lambda: not e.committing)
    assert done and len(beats) > 2, (done, len(beats), e.status.get_text())
    assert (
        core("open", u)["snapshot"]["tracks"][1]["cues"][0]["lines"][0]["text"]
        == "새 대사"
    )
    emit(
        n=n,
        gtk_apply=elapsed,
        gtk_dispatch=start,
        callbacks=len(beats),
        max_gap_ms=max(b - a for a, b in zip(beats, beats[1:])) * 1000,
    )
    next_key = e.current()["cues"][1]["cue_id"]
    e.apply_cues(e.s.prepare_edit(1, "edit", [next_key], "로컬 수정", 3000, 5000))
    external = core("open", u)["snapshot"]
    external["tracks"][1]["cues"][1]["lines"][0]["text"] = "외부 변경"
    core("apply", u, core("diff", current(u), external))
    e.toggle_play()
    pump(lambda: e.player.prop("pause") == "no")
    e.commit(lambda: done.append(False))
    assert e.committing and not e.hold_frame
    pump(lambda: not e.committing)
    assert done == [True] and e.s.dirty() and "저장 실패" in e.status.get_text()
    assert (
        core("open", u)["snapshot"]["tracks"][1]["cues"][1]["lines"][0]["text"]
        == "외부 변경"
    )
    assert "로컬 수정" in e.s.file.read_text()
    print("Concurrent update blocked and draft retained")
    e.win.close()

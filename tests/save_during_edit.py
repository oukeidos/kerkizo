"""Use real GTK callbacks while a held worker saves an older edit."""

import fcntl
import json
import threading
from unittest.mock import patch

from io_gtk import pump
from io_meter import sandbox
from recovery import make
from test_query_lock import delayed_query

from kerkizo.api import core
from kerkizo.editor.app import options, put, string
from kerkizo.editor.desktop import Desktop
from kerkizo.editor.save_job import SaveJob
from kerkizo.formats import text


def exercise(root):
    u = make(root)
    app = Desktop(options([]), background_open=True)
    assert app.register()
    app.activate()
    ready = []
    app.launch(options(["--unit", str(u), "--smoke"]), after=ready.append)
    pump(lambda: ready)
    e = ready.pop()
    e.smoke = lambda: False
    pump(lambda: e.ready)
    e.track.set_active(1)
    e.list.select_row(e.list.get_row_at_index(0))
    put(e.body, "첫 번째")
    gate = threading.Event()
    run = SaveJob.run

    def delayed(job):
        assert gate.wait(5)
        return run(job)

    with patch.object(SaveJob, "run", delayed):
        e.files.save()
        try:
            assert e.committing and e.close()
            put(e.body, "두 번째")
            e.guard(lambda: e.action("edit"))
            e.undo(False)
            e.undo(True)
            assert string(e.body) == "두 번째"
            put(e.note, "추가 입력")
            e.preedit = True
            prior = e.save_job.sequence
            e.flush(True)
            assert e.save_job.sequence == prior
            e.preedit = False
            pump(lambda: e.save_job.pending and e.save_job.pending.done())
            e.flush(True)
            pump(lambda: e.save_job.pending.done())
            e.save_job.pending.result()
            draft = json.loads(e.s.file.read_bytes())
            assert draft["ui"]["note"] == "추가 입력"
            assert text(draft["state"]["tracks"][1]["cues"][0]) == "두 번째"
            print("New cue and note persisted while blocked, preedit skipped")
            put(e.note, "")
        finally:
            gate.set()
        pump(lambda: not e.committing)

    def saved():
        return text(core("open", u)["snapshot"]["tracks"][1]["cues"][0])

    assert saved() == "첫 번째" and string(e.body) == "두 번째" and e.s.dirty()
    e.files.save()
    e.files.save()
    pump(lambda: not e.committing)
    assert saved() == "두 번째" and not e.s.dirty() and len(core("history", u)) == 2
    with delayed_query(u):
        put(e.body, "조회 중 저장")
        e.files.save()
        pump(lambda: not e.committing)
        assert saved() == "조회 중 저장"
    with (u / "state/subwork.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        put(e.body, "잠금 대기")
        e.files.save()
        pump(lambda: "기다리는 중" in e.save_state.get_text())
        put(e.body, "대기 중 추가 입력")
        e.flush(True)
        pump(lambda: e.save_job.pending and e.save_job.pending.done())
    pump(lambda: not e.committing)
    assert saved() == "잠금 대기" and string(e.body) == "대기 중 추가 입력"
    e.files.save()
    pump(lambda: not e.committing)
    assert saved() == "대기 중 추가 입력" and len(core("history", u)) == 5
    print(
        "Single save during another process read, bounded lock wait and further edits OK"
    )
    # Retyping the saved text after a concurrent edit must leave only a note
    # to submit, even though the in-flight snapshot had a different SRT hash.
    gate.clear()
    with patch.object(SaveJob, "run", delayed):
        put(e.body, "원복할 문구")
        e.files.save()
        try:
            assert e.committing
            put(e.body, "저장 중 변경")
            e.action("edit")
        finally:
            gate.set()
        pump(lambda: not e.committing)
    put(e.body, "원복할 문구")
    e.action("edit")
    assert not e.s.dirty()
    e.scope.set_active(0)
    put(e.note, "상대 자막 확인")
    e.addnote()
    e.files.save()
    e.files.save()
    pump(lambda: not e.committing)
    assert not e.s.dirty() and len(core("history", u)) == 6
    assert [n["memo"] for n in core("comments", u)] == ["상대 자막 확인"]
    print("Comment-only save after restoring text typed during a save OK")
    e.win.close()
    print("Project concurrent edits, undo, redo, close guard and repeat save OK")
    path = root / "single.srt"
    path.write_text("1\n00:00:00,000 --> 00:00:01,000\nA\n")
    app.launch(options(["--srt", "ko=" + str(path), "--smoke"]), after=ready.append)
    pump(lambda: ready)
    e = ready.pop()
    e.smoke = lambda: False
    e.list.select_row(e.list.get_row_at_index(0))
    e.files.confirmed = path
    put(e.body, "B")
    e.action("edit")
    e.files.save()
    put(e.body, "C")
    pump(lambda: not e.committing)
    assert "B" in path.read_text() and string(e.body) == "C" and e.s.dirty()
    e.action("edit")
    e.files.save()
    pump(lambda: not e.committing)
    assert "C" in path.read_text() and not e.s.dirty(), (
        path.read_text(),
        e.status.get_text(),
        e.s.dirty(),
        e.s.ui.get("pending"),
    )
    e.win.close()
    print("SRT save with subsequent text retained OK")


if __name__ == "__main__":
    with sandbox() as root:
        exercise(root)

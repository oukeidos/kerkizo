"""Long readers and a human save against one real temporary project."""

import fcntl
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from multiprocessing import get_context
from threading import Event
from unittest.mock import patch

import pytest
from recovery import current, make
from recovery import edit as external
from test_project_save import edit, session
from test_rounds import ask, reply

from kerkizo import store
from kerkizo.api import core
from kerkizo.editor.save_job import SaveJob
from kerkizo.formats import text


def reader(u, ready, release):
    original = store.read_context

    def pause(*args):
        result = original(*args)
        ready.set()
        assert release.wait(20)
        return result

    with patch.object(store, "read_context", pause):
        try:
            core("handoff", u, "--context")
        except ValueError as exc:
            assert str(exc) == store.stale_message()
        else:
            raise AssertionError("obsolete handoff returned")


@contextmanager
def delayed_query(u):
    ctx = get_context("spawn")
    ready, release = ctx.Event(), ctx.Event()
    task = ctx.Process(target=reader, args=(u, ready, release))
    task.start()
    try:
        assert ready.wait(15)
        yield
    finally:
        release.set()
        task.join(15)
        if task.is_alive():
            task.kill()
            task.join()
    assert task.exitcode == 0


@pytest.fixture
def unit(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return make(tmp_path)


def test_reader_does_not_block_save(unit):
    s = session(unit)
    edit(s)
    old = core("handoff", unit)
    job = SaveJob(s)
    with delayed_query(unit):
        assert job.run()
        job.merge(s, True)
        assert not s.dirty()
    new = core("handoff", unit)
    assert not (unit / "state/agent-checkpoint.json").exists()
    assert new["base"] != old["base"] and new["checkpoint"]["since"] == old["base"]
    assert len(core("history", unit)) == 1


def test_same_revision_mutations_and_replacements(unit):
    row = ask(unit)
    old = core("handoff", unit)
    qid = row["request"]["request_id"]
    original = store._locked

    def race(action):
        def change(*args, **kwargs):
            result = original(*args, **kwargs)
            if args[1] == unit and args[0] == "handoff":
                with ThreadPoolExecutor(1) as pool:
                    pool.submit(action).result(10)
            return result

        with (
            patch.object(store, "_locked", change),
            pytest.raises(ValueError, match="Refresh"),
        ):
            core("handoff", unit, "--context")

    race(lambda: core("notice", unit, dict(title="Notice", body="Check")))
    race(lambda: core("withdraw", unit, qid, "b", "Cancel"))
    race(lambda: core("acknowledge", unit, "--through", old["base"]["revision_id"]))
    race(lambda: reply(unit, row, "ans", {"a": "Answer"}))
    with pytest.raises(ValueError, match="refresh handoff"):
        core(
            "acknowledge",
            unit,
            "--through",
            old["base"]["revision_id"],
            "--token",
            old["checkpoint"]["token"],
        )
    for path in [
        unit / "state/current.txt",
        unit / "inputs/media.toml",
        unit / "inputs/manifest.md",
        unit.parent.parent / "project.toml",
        unit.parents[3] / "workspace.toml",
        unit.parents[3] / "samplemain.mkv",
        unit / "runs/r0/initial.json",
        current(unit),
        next((current(unit).parent / "tracks").glob("*.srt")),
        unit / "reviews" / qid / "responses/ans.json",
    ]:
        race(lambda: path.write_bytes(path.read_bytes()))
    new = core("handoff", unit, "--context")
    assert new["handoff"]["base"] == old["base"] and new["notices"]
    assert new["handoff"]["checkpoint"]["new_responses"]


def test_waiting_does_not_overwrite_another_writer(unit):
    s = session(unit)
    edit(s)
    job = SaveJob(s)
    other = external(unit, "Other author")
    busy = Event()
    job.on_busy = busy.set
    with ThreadPoolExecutor(1) as pool:
        with (unit / "state/subwork.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            work = pool.submit(job.run)
            assert busy.wait(5)
            store._locked("apply", unit, store.unit(unit), store.encode(other))
        with pytest.raises(ValueError, match="Base changed"):
            work.result(10)
    job.merge(s, False)
    assert (
        text(json.loads(s.file.read_bytes())["state"]["tracks"][1]["cues"][0])
        == "새 아침"
    )
    assert (
        text(core("open", unit)["snapshot"]["tracks"][1]["cues"][1]) == "Other author"
    )
    assert len(core("history", unit)) == 1


def test_timeout_keeps_draft(unit):
    s = session(unit)
    edit(s)
    job = SaveJob(s)
    with (unit / "state/subwork.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError, match="Keep the draft"):
            job.run()
    job.merge(s, False)
    assert s.dirty() and s.file.exists() and not core("history", unit)
    assert SaveJob(s).run()

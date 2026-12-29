"""One validated handoff, optional progress and cancellation boundaries."""

import json
import subprocess
import sys
from concurrent.futures import CancelledError
from pathlib import Path

import pytest
from recovery import make, run
from test_project_save import edit, note, record, request, session

from kerkizo import history_cache, inspection, store
from kerkizo.api import core

OPTIONS = ("--context", "--human-changes")


@pytest.fixture
def unit(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "seed-cache"))
    u = make(tmp_path)
    qid = request(u)
    s = session(u)
    edit(s)
    note(s)
    record(s, qid)
    s.set_lock(s.state["tracks"][1]["cues"][1]["cue_id"], "text", True)
    assert s.commit()
    core("notice", u, {"title": "Notice", "body": "Recheck"})
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "new-cache"))
    store.verified.cache_clear()
    store.probe_media.cache_clear()
    return u


def test_entry(unit, monkeypatch):
    prev = core("handoff", unit, "--context")
    assert set(prev) == {"handoff", "comments", "status", "notices"}
    expected = dict(
        prev, changes=core("changes", unit, "--since-last-handoff", "--actor", "human")
    )
    h = expected["handoff"]
    assert h["locks"] and h["answers"] and expected["changes"]["patches"]
    assert expected["comments"] and expected["notices"]
    assert core("handoff", unit, *OPTIONS) == expected
    assert not (unit / "state/agent-checkpoint.json").exists()
    command = [Path(sys.executable).with_name("kerkizo"), "handoff", unit, *OPTIONS]
    for flags in [[], ["--progress"]]:
        result = subprocess.run([*command, *flags], capture_output=True, check=True)
        assert json.loads(result.stdout) == expected
        stages = [json.loads(line)["progress"] for line in result.stderr.splitlines()]
        if flags:
            assert any("fingerprint" in x for x in stages)
            assert any("history" in x for x in stages)
            assert stages[-1] == "Check complete"
        else:
            assert not stages
    run("handoff", unit, "--human-changes", fail=2)
    run("handoff", unit, *OPTIONS, "--human-changes", fail=2)
    monkeypatch.setenv("KERKIZO_FULL_VERIFY", "1")
    assert run("handoff", unit, *OPTIONS) == expected
    core(
        "acknowledge",
        unit,
        "--through",
        h["base"]["revision_id"],
        "--token",
        h["checkpoint"]["token"],
    )
    result = core("handoff", unit, *OPTIONS)
    assert not result["changes"]["patches"] and result["handoff"]["locks"] == h["locks"]


@pytest.mark.parametrize(
    "stage",
    [
        "Checking fingerprint",
        "Checking history",
        "Checking requests",
        "Comparing edits",
        "Checking for version",
    ],
)
def test_cancel_and_retry(unit, stage, monkeypatch):
    monkeypatch.delenv("KERKIZO_FULL_VERIFY", raising=False)

    def cancel(message):
        if message.startswith(stage):
            task.cancel()

    task = inspection.Inspection(cancel)
    path = history_cache.location(unit)
    with inspection.tracking(task), pytest.raises(CancelledError):
        core("handoff", unit, *OPTIONS)
    assert task.cancelled and not task.finished
    assert not path.exists() and not path.with_suffix(".proof").exists()
    assert store.verified(unit)["prefix"] is None
    assert not (unit / "state/agent-checkpoint.json").exists()
    fresh = inspection.Inspection()
    with inspection.tracking(fresh):
        data = core("handoff", unit, *OPTIONS)
    assert fresh.finished and not fresh.cancelled
    assert data == run("handoff", unit, *OPTIONS)
    assert path.exists() and path.with_suffix(".proof").is_file()


def test_no_proofs_on_change(unit):
    def change(message):
        if message.startswith("Checking for version"):
            (unit / "inputs/manifest.md").touch()

    path = history_cache.location(unit)
    task = inspection.Inspection(change)
    with inspection.tracking(task), pytest.raises(ValueError, match="Refresh"):
        core("handoff", unit, *OPTIONS)
    assert (
        not task.finished
        and not path.exists()
        and not path.with_suffix(".proof").exists()
    )
    assert not store.verified(unit)["prefix"]


def test_interrupt_cli(unit):
    code = """
import sys, os, signal
from kerkizo import store, cli
def interrupt(*args, **kwargs):
    os.kill(os.getpid(), signal.SIGINT)
store.collect = interrupt
sys.exit(cli.main())
"""
    data = subprocess.run(
        [sys.executable, "-B", "-c", code, "handoff", unit, *OPTIONS, "--progress"],
        capture_output=True,
    )
    assert data.returncode == 130 and not data.stdout, data.stderr.decode()
    assert json.loads(data.stderr.splitlines()[-1]) == {"error": "Read canceled"}
    path = history_cache.location(unit)
    assert not path.exists() and not path.with_suffix(".proof").exists()


def test_mixed_history_new_and_reused_prefix(unit, tmp_path, monkeypatch):
    from recovery import current

    from kerkizo import rounds

    snap = current(unit)
    target = json.loads(snap.read_bytes())
    target["tracks"][1]["cues"][2]["lines"][0]["text"] = "Agent edit"
    core("apply", unit, core("diff", snap, target))
    s = session(unit)
    key = s.state["tracks"][1]["cues"][0]["cue_id"]
    for i in range(18):
        s.edit(1, "edit", [key], f"Follow-up edit {i}", 0, 890)
        assert s.commit()
    expected = core("changes", unit, "--since-last-handoff", "--actor", "human")
    assert len(expected["patches"]) == 19
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "empty"))
    store.verified.cache_clear()
    changes = rounds.changes

    def one_pass(s, base, past, cursor, opts, read, **kwargs):
        def forbidden(_):
            pytest.fail("cold comparison re-read a verified snapshot")

        return changes(s, base, past, cursor, opts, forbidden, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(rounds, "changes", one_pass)
        assert core("handoff", unit, *OPTIONS)["changes"] == expected
    assert run("handoff", unit, *OPTIONS)["changes"] == expected
    s.edit(1, "edit", [key], "Resume", 0, 890)
    assert s.commit()
    combined = run("handoff", unit, *OPTIONS)
    assert combined["changes"] == run("changes", unit, "--actor", "human")
    assert len(combined["changes"]["patches"]) == 20


def test_progress_never_blocks_writer(unit, monkeypatch):
    from kerkizo import cli

    messages = []

    def check_unlocked(message, **kwargs):
        with store.unit_lock(unit):
            messages.append(json.loads(message)["progress"])

    monkeypatch.setattr(cli, "print", check_unlocked, raising=False)
    result = cli.handoff_progress(["handoff", unit, *OPTIONS])
    assert result["changes"]["patches"] and messages[-1] == "Check complete"


def test_reuse_compared_events(unit, monkeypatch):
    # Compare both paths even when the outer test run requests a full audit.
    monkeypatch.delenv("KERKIZO_FULL_VERIFY", raising=False)
    # Repeatedly edit the same cue and another one, keeping a constant timeline.
    for i in range(6):
        s = session(unit)
        j = 0 if i % 2 == 0 else 2
        c = s.state["tracks"][1]["cues"][j]
        s.edit(
            1,
            "edit",
            [c["cue_id"]],
            f"Private test data {i}",
            c["display"]["start_ms"],
            c["display"]["end_ms"],
        )
        assert s.commit()
    expected = core("handoff", unit, *OPTIONS)
    assert len(expected["changes"]["patches"]) == 7
    calls = set()
    original = store.load

    def capture(u, rid, *args, **kw):
        calls.add(rid)
        return original(u, rid, *args, **kw)

    monkeypatch.setattr(store, "load", capture)
    assert core("handoff", unit, *OPTIONS) == expected
    assert len(calls) <= 3
    path = history_cache.location(unit).with_suffix(".proof")
    assert "Private test data".encode() not in path.read_bytes()
    path.write_bytes(b"damaged")
    assert core("handoff", unit, *OPTIONS) == expected
    calls.clear()
    monkeypatch.setenv("KERKIZO_FULL_VERIFY", "1")
    assert core("handoff", unit, *OPTIONS) == expected
    assert len(calls) == 1 + len(expected["changes"]["patches"])

"""Recovery and provenance across track registration and its restricted inverse."""

import json
import os
import subprocess
import sys
from copy import deepcopy

import pytest
from recovery import current, run
from test_finalization import register
from test_project_save import note, request, session
from test_query_lock import delayed_query
from test_registration import flags, transcript, translation
from test_rounds import judge

from kerkizo.api import core
from kerkizo.formats import tracks


@pytest.fixture
def unit(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "local"))
    return transcript(tmp_path)


def test_undo_and_retired_ids(unit):
    snap = core("open", unit)["snapshot"]
    register(unit, "ko")
    registered = current(unit)
    raw = registered.read_bytes()
    old = tracks(json.loads(raw))["ko"]
    inverse = run("reverse", unit)
    assert inverse["operation"] == "undo_track"
    assert run("preview", unit, inverse)["snapshot"] == dict(
        snap, revision_id=inverse["next_revision_id"]
    )
    run("apply", unit, inverse)
    assert registered.read_bytes() == raw
    assert core("changes", unit, "--track", "ko")["counts"] == {
        "add_track": 1,
        "undo_track": 1,
    }
    with pytest.raises(ValueError, match="latest registration"):
        core("reverse", unit)
    with pytest.raises(ValueError, match="already used"):
        core("add-track", unit, *flags("ko"))
    with pytest.raises(ValueError, match="cue ID"):
        core("add-track", unit, dict(old, track_id="new"))
    assert core("add-track", unit, translation(unit, "ko2"))
    inverse = core("reverse", unit)
    request(unit)
    for op in ("reverse", "apply"):
        with pytest.raises(ValueError, match="review exists"):
            core(op, unit, *([inverse] if op == "apply" else []))


def test_manual_and_review_history(unit, monkeypatch):
    s = session(unit)
    keys = [c["cue_id"] for c in s.state["tracks"][0]["cues"]]
    s.edit(0, "edit", [keys[0]], "朝だ", 0, 800)
    s.set_lock(keys[1], "timing", True)
    assert s.commit()
    register(unit, "ko")
    s = session(unit)
    note(s)
    assert s.commit()
    judge(unit, "defer")
    before = core("handoff", unit, "--context", "--human-changes")
    h = before["handoff"]
    ref = h["base"]
    token = h["checkpoint"]["token"]
    core("acknowledge", unit, "--through", ref["revision_id"], "--token", token)
    cursor = unit / "state/agent-checkpoint.json"
    previous = cursor.read_bytes()
    ver = current(unit)
    old = ver.read_bytes()
    with delayed_query(unit):
        register(unit, "en")
    assert cursor.read_bytes() == previous and ver.read_bytes() == old
    with pytest.raises(ValueError, match="stale revision"):
        core("acknowledge", unit, "--through", ref["revision_id"], "--token", token)
    after = core("handoff", unit, "--context", "--human-changes")
    assert after["handoff"]["checkpoint"]["since"] == ref
    assert after["handoff"]["checkpoint"]["token"] != token
    assert after["handoff"]["locks"] == h["locks"] == {keys[1]: ["timing"]}
    assert (
        before["comments"] == after["comments"]
        and before["comments"][0]["decision"] == "defer"
    )
    assert after["status"]["deferred"] == before["status"]["deferred"]
    assert [x for x in after["status"]["pending"] if x["track_id"] == "ko"] == before[
        "status"
    ]["pending"]
    state = core("open", unit)["snapshot"]
    assert state["links"][:3] == json.loads(old)["links"]
    for i, reason in [(0, "manual edit"), (1, "Locked cue")]:
        target = deepcopy(state)
        cue = target["tracks"][0]["cues"][i]
        if i:
            cue["display"]["start_ms"] += 50
        else:
            cue["lines"][0]["text"] = "書き換え"
        with pytest.raises(ValueError, match=reason):
            core("apply", unit, core("diff", current(unit), target))
    monkeypatch.setenv("KERKIZO_FULL_VERIFY", "1")
    assert run("handoff", unit, "--context", "--human-changes") == after
    assert run("open", unit)["snapshot"] == state


@pytest.mark.parametrize(
    "phase", ["patch", "snapshot", "tracks", "qa", "receipt", "pointer"]
)
def test_crash_at_publication(unit, phase):
    old = current(unit)
    p = run("add-track", unit, translation(unit), "--preview")
    run("apply", unit, p, fail=91, stop=phase)
    assert (current(unit) == old) == (phase != "pointer")
    r = run("apply", unit, p)
    assert run("apply", unit, p) == r
    assert len(core("history", unit)) == 1
    assert len(core("open", unit)["snapshot"]["tracks"]) == 2


def test_editor_crash_registration(tmp_path, unit):
    code = """
from types import SimpleNamespace
from pathlib import Path
import sys
from kerkizo.editor.session import Session
from kerkizo.editor.save_job import SaveJob
from kerkizo.api import core
u=Path(sys.argv[1])
s=Session(SimpleNamespace(unit=u,media=None,audio=0,desktop=True))
s.ui["note"]="Preserve memo"
job=SaveJob(s)
p=core("add-track",u,"--id","ko","--language","ko","--role","translation","--source","ja","--preview")
p["actor"]=dict(type="human",source="editor")
job.worker._track_patch=p
job.run()
"""
    assert (
        subprocess.run(
            [sys.executable, "-B", "-c", code, unit],
            env=dict(os.environ, KERKIZO_FAIL="pointer"),
        ).returncode
        == 91
    )
    from test_turn import window

    s = window(unit)
    assert s.ui["note"] == "Preserve memo" and not s.dirty() and not s.saving
    assert len(core("history", unit)) == 1
    assert not core("comments", unit)
    s.discard(explicit=True)
    s.lease.close()


def test_new_human_track_protected(unit):
    from kerkizo.editor.save_job import SaveJob

    s = session(unit)
    patch = core("add-track", unit, translation(unit), "--preview")
    patch["actor"] = dict(type="human", source="editor")
    job = SaveJob(s)
    job.worker._track_patch = patch
    assert job.run()
    job.merge(s, True)
    target = deepcopy(s.base)
    target["tracks"][1]["cues"][0]["lines"][0]["text"] = "고침"
    with pytest.raises(ValueError, match="manual edit"):
        core("apply", unit, core("diff", current(unit), target))
    assert (
        core("handoff", unit, "--context", "--human-changes")["changes"]["counts"][
            "add_track"
        ]
        == 1
    )


@pytest.mark.parametrize("mode", ["clone", "archive", "restore"])
@pytest.mark.parametrize(
    "phase", ["patch", "snapshot", "tracks", "qa", "receipt", "pointer"]
)
def test_catalog_interruption(unit, mode, phase, monkeypatch):
    cmd = (
        "add-track",
        unit,
        "--id",
        "copy",
        "--language",
        "ja",
        "--role",
        "candidate",
        "--clone",
        "ja",
    )
    if mode != "clone":
        core(*cmd)
        if mode == "restore":
            core("track-state", unit, "copy", "archive")
        cmd = ("track-state", unit, "copy", mode)
    p = core(*cmd, "--preview")
    target = core("preview", unit, p)["snapshot"]
    old = current(unit)
    run("apply", unit, p, fail=91, stop=phase)
    assert (old == current(unit)) == (phase != "pointer")
    assert run("apply", unit, p) == run("apply", unit, p)
    assert core("open", unit)["snapshot"] == target
    monkeypatch.setenv("KERKIZO_FULL_VERIFY", "1")
    assert run("open", unit)["snapshot"] == target


def test_visibility_race(unit):
    core("add-track", unit, *flags("ko"))
    p = core("track-state", unit, "ko", "archive", "--preview")
    with delayed_query(unit):
        core("add-track", unit, *flags("fr"))
    with pytest.raises(ValueError, match="stale"):
        core("apply", unit, p)

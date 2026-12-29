import pytest
from recovery import run
from test_registration import transcript

from kerkizo.api import core
from kerkizo.formats import tracks


@pytest.fixture
def unit(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return transcript(tmp_path)


def add(u, tid, role="candidate", *args):
    return core("add-track", u, "--id", tid, "--language", "ja", "--role", role, *args)


@pytest.mark.parametrize("role", ["transcript", "reference", "candidate", "other"])
def test_late_roles(unit, role):
    before = core("open", unit)["snapshot"]
    run(
        "add-track",
        unit,
        "--role",
        role,
        "--language",
        "ja",
        "--id",
        "new",
        "--srt",
        unit / "inputs/ja.srt",
        "--label",
        "Second",
        "--content",
        "lyrics",
    )
    snap = core("open", unit)["snapshot"]
    assert (
        snap["tracks"][:-1] == before["tracks"]
        and not snap["links"]
        and not snap["pending"]
    )
    assert tracks(snap)["new"]["label"] == "Second"
    assert core("handoff", unit)["tracks"][-1]["content"] == "lyrics"
    core("apply", unit, core("reverse", unit))
    assert core("open", unit)["snapshot"]["tracks"] == before["tracks"]


def test_empty_and_invalid(unit):
    add(unit, "c")
    for opts in [("--source", "ja"), ("--content", "bad"), ("--label", " ")]:
        with pytest.raises(ValueError):
            add(unit, "b", "candidate", *opts)
    assert not tracks(core("open", unit)["snapshot"])["c"]["cues"]


def test_clone_archive(unit):
    from copy import deepcopy

    from recovery import current

    raw = current(unit).read_bytes()
    add(unit, "copy", "reference", "--clone", "ja")
    ts = tracks(core("open", unit)["snapshot"])
    assert ts["ja"]["srt_sha256"] == ts["copy"]["srt_sha256"]
    assert set(c["cue_id"] for c in ts["ja"]["cues"]).isdisjoint(
        c["cue_id"] for c in ts["copy"]["cues"]
    )
    assert core("history", unit)[0]["clone_from"] == "ja"
    patch = run("track-state", unit, "copy", "archive", "--preview")
    assert run("apply", unit, patch) == run("apply", unit, patch)
    assert len(run("tracks", unit)["tracks"]) == 1
    assert len(run("tracks", unit, "--all")["tracks"]) == 2
    snap = deepcopy(core("open", unit)["snapshot"])
    snap["tracks"][1]["cues"].pop()
    with pytest.raises(ValueError, match="archived"):
        core("apply", unit, core("diff", current(unit), snap))
    core("apply", unit, core("reverse", unit))
    assert tracks(core("open", unit)["snapshot"]) == ts
    assert raw != current(unit).read_bytes()


def test_archive_reference_order(unit):
    add(unit, "ko", "translation", "--source", "ja")
    with pytest.raises(ValueError, match="active dependency"):
        core("track-state", unit, "ja", "archive")
    before = core("status", unit)
    core("track-state", unit, "ko", "archive")
    assert core("status", unit) == before
    with pytest.raises(ValueError, match="last active"):
        core("track-state", unit, "ja", "archive")
    core("track-state", unit, "ko", "restore")
    assert core("status", unit) == before


@pytest.mark.parametrize("role", ["candidate", "reference"])
def test_auxiliary_and_dependencies(unit, role):
    from test_finalization import approve, edit_source, register, require_blocked
    from test_project_save import session

    register(unit, "ko")
    approve(unit, "ko")
    final = core("final", unit, "ko")
    add(unit, "sample", role, "--clone", "ja")
    s = session(unit)
    s.edit(2, "edit", [s.state["tracks"][2]["cues"][0]["cue_id"]], "朝か", 0, 900)
    assert s.commit()
    require_blocked(unit, "sample", "ineligible")
    assert core("status", unit, "--track", "sample")["ineligible"] == [role]
    assert core("final", unit, "ko")["sha256"] == final["sha256"]
    core("track-state", unit, "ko", "archive")
    require_blocked(unit, "ko", "ineligible")
    edit_source(unit)
    assert len(core("status", unit, "--track", "ko")["pending"]) == 1
    with pytest.raises(ValueError, match="restore"):
        approve(unit, "ko")
    core("track-state", unit, "ko", "restore")
    require_blocked(unit, "ko", "pending")
    approve(unit, "ko")
    assert core("final", unit, "ko")["sha256"] == final["sha256"]

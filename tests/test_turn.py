"""One local writer per unit. The published snapshot stays readable."""

from types import SimpleNamespace

import pytest
from recovery import make, run
from test_project_save import request

from kerkizo.api import core
from kerkizo.editor.session import Session


@pytest.fixture
def unit(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.delenv("KERKIZO_TURN", raising=False)
    monkeypatch.delenv("SUBWORK_TURN", raising=False)
    return make(tmp_path)


def window(u):
    return Session(SimpleNamespace(unit=u, audio=0, media=None, desktop=True))


def test_published_view_and_other_unit(unit, tmp_path):
    other = make(tmp_path, unit="next")
    before = core("open", unit)
    s = window(unit)
    try:
        s.ui["note"] = "Unsubmitted memo"
        s.save()
        assert run("open", unit) == before
        assert request(other)
    finally:
        s.discard(explicit=True)
        s.lease.close()


def test_gui_blocks_cli_and_api(unit, tmp_path, monkeypatch):
    s = window(unit)
    try:
        with pytest.raises(ValueError, match="lock"):
            request(unit)
        run("ask", unit, [], fail=2)
        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "other"))
        with pytest.raises(ValueError, match="lock"):
            window(unit)
        s.ui["note"] = "Local only"
        s.save()
        assert not s.commit()
        run("ask", unit, [], fail=2)
    finally:
        s.discard(explicit=True)
        s.lease.close()
    assert request(unit)


def test_agent_across_processes(unit, monkeypatch):
    token = run("begin", unit)["token"]
    assert run("turn", unit)["owner"] == "agent"
    run("begin", unit, fail=2)
    with pytest.raises(ValueError, match="lock"):
        window(unit)
    run("ask", unit, [], fail=2)
    monkeypatch.setenv("KERKIZO_TURN", token)
    assert run("handoff", unit, "--brief")
    assert run("ask", unit, [])["request_id"]
    assert request(unit)
    assert run("finish", unit)["owner"] == "free"
    run("ask", unit, [], fail=2)
    monkeypatch.delenv("KERKIZO_TURN")
    assert len(core("open", unit)["reviews"]) == 2


def test_legacy_turn_and_conflicting_tokens(unit, monkeypatch):
    from kerkizo.production import session

    token = core("begin", unit)["token"]
    monkeypatch.setenv("SUBWORK_TURN", token)
    with pytest.raises(ValueError, match="existing turn"), session(unit):
        pytest.fail("a legacy turn must prevent a nested session")
    assert request(unit)
    monkeypatch.setenv("KERKIZO_TURN", "conflicting")
    with pytest.raises(ValueError, match="SUBWORK_TURN"):
        request(unit)
    with pytest.raises(ValueError, match="SUBWORK_TURN"):
        core("finish", unit)
    assert core("turn", unit)["owner"] == "agent"
    monkeypatch.setenv("KERKIZO_TURN", token)
    assert request(unit)
    monkeypatch.delenv("KERKIZO_TURN")
    assert core("finish", unit)["owner"] == "free"


def test_every_publication_goes_through_guard(unit):
    from test_project_save import edit

    from kerkizo.store import project

    s = window(unit)
    edit(s)
    assert s.commit()
    before = core("open", unit)
    assert run("turn", unit)["owner"] == "editor"
    for op in (
        "init apply editor-save offer withdraw compose acknowledge final "
        "notice ask conflicts draft submit correct"
    ).split():
        with pytest.raises(ValueError, match="lock"):
            project(op, unit)
    with pytest.raises(ValueError, match="outside the episode"):
        core("render", before["snapshot"]["tracks"][0], unit / "other.srt")
    assert not (unit / "other.srt").exists()
    assert before == core("open", unit)
    from kerkizo.formats import export

    path = unit / "runs/work.srt"
    track = s.state["tracks"][0]
    run("render", track, path, fail=2)
    assert not path.exists()
    assert export(track, path, editor_turn=s.turn) == track["srt_sha256"]
    s.lease.close()
    with pytest.raises(ValueError, match="lock"):
        s.save()


def test_race(unit):
    import subprocess

    from recovery import S

    children = [
        subprocess.Popen(
            [S, "begin", str(unit)], stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        for _ in range(5)
    ]
    for child in children:
        child.communicate(timeout=20)
    assert sorted(c.returncode for c in children) == [0, 2, 2, 2, 2]
    run("reclaim", unit, "--confirm", run("turn", unit)["id"])


def test_recovery_not_silently_released(unit, monkeypatch, tmp_path):
    s = window(unit)
    s.ui.update(note="Unsubmitted", reply_input={"a/b": {"memo": "Draft"}})
    s.save()
    s.release()
    assert core("turn", unit)["owner"] == "recovery"
    run("begin", unit, fail=2)
    with monkeypatch.context() as other:
        other.setenv("XDG_CACHE_HOME", str(tmp_path / "other"))
        with pytest.raises(ValueError, match="Recovery pending"):
            window(unit)
    recovered = window(unit)
    assert recovered.ui["note"] == "Unsubmitted"
    assert recovered.ui["reply_input"]["a/b"]["memo"] == "Draft"
    recovered.discard(explicit=True)
    recovered.release()
    assert run("turn", unit)["owner"] == "free"


def test_revoke_and_retry(unit, monkeypatch):
    old = run("begin", unit)
    run("reclaim", unit, "--confirm", "wrong", fail=2)
    monkeypatch.setenv("KERKIZO_TURN", old["token"])
    assert request(unit)
    run("reclaim", unit, "--confirm", old["id"])
    run("ask", unit, [], fail=2)
    new = run("begin", unit)
    run("finish", unit, fail=2)
    run("ask", unit, [], fail=2)
    monkeypatch.setenv("KERKIZO_TURN", new["token"])
    assert request(unit)
    run("finish", unit)


def test_replacement_blocks_publication(unit):
    from test_project_save import edit

    s = window(unit)
    edit(s)
    pointer = unit / "state/current.txt"
    tmp = pointer.with_suffix(".replacement")
    tmp.write_bytes(pointer.read_bytes())
    tmp.replace(pointer)
    with pytest.raises(ValueError, match="External change. Keep the draft"):
        s.commit()
    assert s.conflict and s.conflict.exists()
    assert not core("history", unit)
    s.discard(explicit=True)
    s.release()


def test_review_replacement_preserves_draft(unit):
    from test_project_save import edit

    msg = core("notice", unit, dict(title="Baseline", body="a"))
    s = window(unit)
    edit(s)
    path = unit / "state/notices" / (msg["notice_id"] + ".json")
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(path.read_bytes().replace(b'"body": "a"', b'"body": "b"'))
    tmp.replace(path)
    with pytest.raises(ValueError, match="External change. Keep the draft"):
        s.commit()
    assert s.conflict and "새 아침" in s.conflict.read_text()
    assert not core("history", unit)
    s.discard(explicit=True)
    s.release()


def test_agent_interrupted_at_pointer(unit, monkeypatch):
    from recovery import edit

    held = run("begin", unit)
    monkeypatch.setenv("KERKIZO_TURN", held["token"])
    patch = edit(unit, "Checkpoint")
    run("apply", unit, patch, fail=91, stop="pointer")
    assert run("turn", unit)["id"] == held["id"]
    assert run("open", unit)["base"]["revision_id"] == patch["next_revision_id"]
    run("finish", unit, fail=2)
    run("reclaim", unit, "--confirm", held["id"])
    new = run("begin", unit)
    run("apply", unit, patch, fail=2)
    monkeypatch.setenv("KERKIZO_TURN", new["token"])
    assert run("apply", unit, patch)["patch_id"] == patch["patch_id"]
    assert len(run("history", unit)) == 1
    run("finish", unit)

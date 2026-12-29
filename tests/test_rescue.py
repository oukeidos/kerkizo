"""Crash recovery in a copied synthetic unit. Never read the user's state."""

import json

import pytest
from io_meter import sandbox
from recovery import make, run
from test_followup import check_local, crash, options
from test_turn import window

from kerkizo import turns
from kerkizo.api import core
from kerkizo.editor import local, rescue
from kerkizo.editor.session import Session


@pytest.fixture
def u(tmp_path, monkeypatch):
    monkeypatch.delenv("KERKIZO_TURN", raising=False)
    with sandbox(tmp_path) as root:
        yield make(root)


def choose(u, ask, action):
    opt = options(u)
    opt.recovery_choice = (ask.proof, action)
    return Session(opt)


def prompt(u):
    before = core("turn", u)
    with pytest.raises(rescue.RecoveryRequired) as caught:
        window(u)
    assert core("turn", u) == before and before["owner"] == "recovery"
    return caught.value


def check_batch(u):
    view = core("open", u)
    assert len(core("history", u)) == len(view["comments"]) == 1
    assert (
        sum(len(r["head"]["response"]["answers"]) for r in view["reviews"] if r["head"])
        == 1
    )


@pytest.mark.parametrize(
    "damage", ["missing", "broken", "different", "other", "unavailable", "old"]
)
def test_durable_batch(u, damage, monkeypatch, tmp_path):
    crash(u, "pointer")
    ((file, _),) = local.drafts()
    raw = file.read_bytes()
    if damage == "missing":
        file.unlink()
    elif damage == "broken":
        file.write_bytes(b'{"base":')
    elif damage == "different":
        file.write_bytes(raw.replace("Another comment".encode(), b"stale"))
    elif damage == "old":
        previous = turns.read(u)
        previous.pop("journal")
        turns.put(u, previous)
        old = json.loads(raw)
        del old["journal"]
        file.write_text(json.dumps(old))
    else:
        new = tmp_path / "other"
        if damage == "unavailable":
            new.write_text("not a directory")
        monkeypatch.setenv("XDG_CACHE_HOME", str(new))
    if damage in ("missing", "old"):
        s = window(u)
    else:
        ask = prompt(u)
        assert ask.can_restore and "Replies 0" in str(ask)
        s = choose(u, ask, "restore")
        if damage in ("broken", "different"):
            assert list(s.cache.glob("conflict-*.json"))
    assert "Save resumed" in s.recovery_message
    check_batch(u)
    check_local(s, 1)
    assert s.ui["reply_input"] and s.ui["answers"]
    s.release()
    assert core("turn", u)["owner"] == "recovery"
    s = window(u)
    check_local(s, 1)
    s.discard(explicit=True)
    s.release()
    assert core("turn", u)["owner"] == "free"
    assert not rescue.journal_path(s.turn).exists()


def test_no_readable_record_requires_consent(u):
    crash(u, "pointer")
    ((file, _),) = local.drafts()
    file.write_bytes(b"broken")
    (snap,) = rescue.state_dir().glob("*.draft")
    snap.unlink()
    ask = prompt(u)
    assert not ask.can_restore and "missing" in str(ask)
    run("begin", u, fail=2)
    run("reclaim", u, "--confirm", core("turn", u)["id"], fail=2)
    s = choose(u, ask, "adopt")
    assert [p.read_bytes() for p in s.cache.glob("conflict-*.json")] == [b"broken"]
    assert len(core("history", u)) == 1 and not core("comments", u)
    s.release()
    assert core("turn", u)["owner"] == "free"
    with pytest.raises(ValueError):
        choose(u, ask, "adopt")
    assert core("turn", u)["owner"] == "free"


def test_stale_adoption_is_rejected(u, monkeypatch, tmp_path):
    s = window(u)
    s.ui["note"] = "Important"
    s.release()
    with monkeypatch.context() as m:
        m.setenv("XDG_CACHE_HOME", str(tmp_path / "elsewhere"))
        ask = prompt(u)
    s = window(u)
    with pytest.raises(ValueError):
        choose(u, ask, "adopt")
    s.release()
    new = core("turn", u)
    with pytest.raises(ValueError):
        choose(u, ask, "adopt")
    assert core("turn", u) == new
    s = window(u)
    assert s.ui["note"] == "Important"
    s.discard(explicit=True)
    s.release()
    agent = run("begin", u)
    with pytest.raises(ValueError):
        choose(u, ask, "adopt")
    assert core("turn", u)["id"] == agent["id"]
    monkeypatch.setenv("KERKIZO_TURN", agent["token"])
    assert run("finish", u)["owner"] == "free"


def test_recovery_rechecks_external_replacement_without_patch(u):
    msg = core("notice", u, dict(title="Existing", body="Handoff"))
    s = window(u)
    s.ui["note"] = "Check"
    s.release()
    path = u / "state/notices" / (msg["notice_id"] + ".json")
    replacement = path.with_suffix(".next")
    replacement.write_bytes(path.read_bytes())
    replacement.replace(path)
    ask = prompt(u)
    assert not ask.can_restore
    s = choose(u, ask, "adopt")
    assert any("Check" in p.read_text() for p in s.cache.glob("conflict-*.json"))
    s.release()


def test_old_note_survives_immediate_second_interruption(u):
    s = window(u)
    s.ui["note"] = "Legacy input"
    s.release()
    old = turns.read(u)
    del old["journal"]
    turns.put(u, old)
    raw = json.loads(s.file.read_bytes())
    del raw["journal"]
    s.file.write_text(json.dumps(raw))
    rescue.journal_path(s.turn).unlink()
    w = window(u)
    assert w.ui["note"] == "Legacy input"
    w.turn.detach()
    w.file.unlink()
    restored = window(u)
    assert restored.ui["note"] == "Legacy input"
    restored.discard(explicit=True)
    restored.release()


def test_draft_survives_cache_cleanup(u):
    import shutil

    s = window(u)
    s.ui["note"] = "Preserve"
    s.save()
    assert s.file.is_relative_to(local.draft_root())
    s.release()
    cache = local.legacy_root()
    if cache.exists():
        shutil.rmtree(cache)
    assert list(local.drafts())[0][0] == s.file
    resumed = window(u)
    assert resumed.ui["note"] == "Preserve"
    resumed.discard(explicit=True)
    resumed.release()


def test_old_project_draft(u, monkeypatch):
    with monkeypatch.context() as legacy:
        legacy.setattr(local, "draft_root", local.legacy_root)
        s = window(u)
        s.ui["note"] = "Old version"
        s.save()
        s.release()
    resumed = window(u)
    assert resumed.ui["note"] == "Old version"
    resumed.discard(explicit=True)
    resumed.release()
    migrated = window(u)
    assert migrated.file.is_relative_to(local.draft_root())
    assert migrated.file.exists()
    migrated.release()

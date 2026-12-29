"""Only stable identity and exact bytes may cross a writer boundary."""

import os
from unittest.mock import patch

import pytest
from recovery import current, run
from test_followup import check_local, crash
from test_project_save import edit, request
from test_rescue import check_batch, prompt
from test_rescue import u as u
from test_resume_save import interrupt, prepare
from test_turn import window

from kerkizo import store, turn_proof, turns
from kerkizo.api import core
from kerkizo.formats import encode, sha


def touch(path):
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1000000000))


def swap(path):
    other = path.with_suffix(".other")
    other.write_bytes(path.read_bytes())
    other.replace(path)


def metadata(u):
    for path in [*store.inventory(u), current(u)]:
        touch(path)
    ptr = u / "state/current.txt"
    ptr.chmod(ptr.stat().st_mode)


def test_turn_metadata(u, monkeypatch):
    request(u)
    monkeypatch.setenv("KERKIZO_TURN", run("begin", u)["token"])
    original = turns.basis(u)
    before = store.inventory(u)
    metadata(u)
    assert original == turns.basis(u)
    assert not store.unchanged(before)
    assert run("notice", u, dict(title="Check", body="Save"))
    metadata(u)
    assert run("finish", u)["owner"] == "free"
    monkeypatch.delenv("KERKIZO_TURN")
    s = window(u)
    edit(s)
    metadata(u)
    assert not s.outdated() and s.commit()
    metadata(u)
    assert not s.outdated()
    s.release()
    assert core("turn", u)["owner"] == "free"


@pytest.mark.parametrize(
    "kind", ["pointer", "snapshot", "dir", "add", "delete", "body", "response"]
)
def test_external_change(u, monkeypatch, kind):
    s = prepare(u)
    assert s.commit()
    s.release()
    before = (u / "state/current.txt").read_bytes()
    monkeypatch.setenv("KERKIZO_TURN", core("begin", u)["token"])
    row = turns.read(u)
    reply = next(
        p
        for p in (u / "reviews").glob("*/responses/*.json")
        if b'"hold"' in p.read_bytes()
    )
    if kind == "dir":
        # Replace the directory but retain every managed child inode.
        root = u / "reviews"
        old = u / "old"
        root.rename(old)
        root.mkdir()
        for path in old.iterdir():
            path.rename(root / path.name)
    elif kind == "add":
        (reply.parent / "extra.json").write_bytes(b"{}")
    elif kind == "delete":
        reply.unlink()
    elif kind == "body":
        st = reply.stat()
        raw = reply.read_bytes()
        reply.write_bytes(raw.replace(b'"hold"', b'"held"', 1))
        os.utime(reply, ns=(st.st_atime_ns, st.st_mtime_ns))
        assert reply.read_bytes() != raw and store.stamp(reply)[2:4] == (
            st.st_size,
            st.st_mtime_ns,
        )
    else:
        swap(
            {
                "pointer": u / "state/current.txt",
                "snapshot": current(u),
                "response": reply,
            }[kind]
        )
    for args in (("notice", u, dict(title="Failure", body="Failure")), ("finish", u)):
        with pytest.raises(ValueError, match="External change"):
            core(*args)
        assert turns.read(u) == row and (u / "state/current.txt").read_bytes() == before
        assert not (u / "state/notices").exists()


@pytest.mark.parametrize("stage", ["pointer", "write-2", "write-3", "after"])
def test_partial_metadata(u, stage):
    s = prepare(u)
    interrupt(s, stage)
    metadata(u)
    touch(u / "history/revisions/r0/snapshot.json")
    assert not s.outdated() and s.commit() and not s.commit()
    check_batch(u)
    s.release()
    assert core("turn", u)["owner"] == "free"


@pytest.mark.parametrize(
    "kind", ["attributes", "pointer", "snapshot", "response", "directory", "removed"]
)
def test_hard_exit(u, kind):
    crash(u, "editor-write")
    if kind == "attributes":
        metadata(u)
        s = window(u)
        check_batch(u)
        check_local(s, 1)
        s.release()
        return
    reply = next(
        p
        for p in (u / "reviews").glob("*/responses/*.json")
        if b'"hold"' in p.read_bytes()
    )
    if kind == "removed":
        reply.unlink()
    elif kind == "directory":
        folder = reply.parent
        folder.rename(u / "old")
        folder.mkdir()
        (u / "old" / reply.name).rename(reply)
    else:
        swap(
            {
                "pointer": u / "state/current.txt",
                "snapshot": current(u),
                "response": reply,
            }[kind]
        )
    assert not prompt(u).can_restore
    assert not core("comments", u)
    assert core("turn", u)["owner"] == "recovery"


@pytest.mark.parametrize("failure", ["access", "racing"])
def test_indeterminate(u, monkeypatch, failure):
    monkeypatch.setenv("KERKIZO_TURN", core("begin", u)["token"])
    row = turns.read(u)
    original = turn_proof.identity

    def race(path, key):
        if failure == "access":
            raise PermissionError("read")
        result = original(path, key)
        touch(path)
        return result

    with (
        patch.object(turn_proof, "identity", race),
        pytest.raises((PermissionError, ValueError)),
    ):
        core("finish", u)
    assert turns.read(u) == row


@pytest.mark.parametrize("changed", [True, False])
def test_unversioned_turn(u, monkeypatch, changed):
    monkeypatch.setenv("KERKIZO_TURN", core("begin", u)["token"])
    files = store.inventory(u)
    files[current(u)] = store.stamp(current(u))
    old = sha(encode(sorted((str(p.relative_to(u)), key) for p, key in files.items())))
    turns.put(u, dict(turns.read(u), base=old))
    if changed:
        touch(current(u))
        with pytest.raises(ValueError, match="External change"):
            core("finish", u)
        assert turns.read(u)["base"] == old
    else:
        assert core("notice", u, dict(title="Take over", body="Verify"))
        assert turns.read(u)["base"].startswith("v2:")
        assert core("finish", u)["owner"] == "free"


@pytest.mark.parametrize("mutation", ["time", "bytes", "extra"])
def test_one_read_race(u, monkeypatch, mutation):
    monkeypatch.setenv("KERKIZO_TURN", core("begin", u)["token"])
    initial = turns.read(u)
    original = turn_proof.identity
    count = 0

    def race(path, key):
        nonlocal count
        value = original(path, key)
        if path == current(u):
            count += 1
            if count == 1:
                if mutation == "time":
                    touch(path)
                elif mutation == "bytes":
                    raw = path.read_bytes()
                    path.write_bytes(raw.replace("아침".encode(), "저녁".encode(), 1))
                    assert raw != path.read_bytes()
                else:
                    (u / "reviews/extra").mkdir()
        return value

    with patch.object(turn_proof, "identity", race):
        if mutation == "time":
            assert core("finish", u)["owner"] == "free" and count == 2
        else:
            with pytest.raises(ValueError):
                core("finish", u)
            assert turns.read(u) == initial


def test_replacement_during_pin(u):
    s = prepare(u)
    ptr = u / "state/current.txt"
    original = s._save_draft
    replaced = []

    def save():
        original()
        if s.saving and s.saving["guard"]["pins"] and not replaced:
            swap(ptr)
            replaced.append(ptr.stat().st_ino)

    with (
        patch.object(s, "_save_draft", save),
        pytest.raises(ValueError, match="lock check"),
    ):
        s.commit()
    assert replaced == [ptr.stat().st_ino] and not core("history", u)
    assert s.saving and s.outdated()
    s.release()
    assert not prompt(u).can_restore


@pytest.mark.parametrize("operation", ["replace", "link"])
@pytest.mark.parametrize("reopen", [False, True])
def test_publication_syscall_failure(u, operation, reopen):
    s = prepare(u)
    original = getattr(os, operation)
    attempted = []

    def fail(src, dst, *args, **kwargs):
        if dst == u / "state/current.txt" or dst.is_relative_to(u / "reviews"):
            attempted.append(dst)
            raise OSError("publication failed")
        return original(src, dst, *args, **kwargs)

    with (
        patch.object(os, operation, fail),
        pytest.raises(OSError, match="publication failed"),
    ):
        s.commit()
    assert len(attempted) == 1 and not s.outdated()
    assert core("turn", u)["owner"] == "editor"
    assert len(core("history", u)) == int(operation == "link")
    assert not core("comments", u)
    if reopen:
        s.release()
        s = window(u)
    else:
        assert s.commit()
    assert not s.commit()
    check_batch(u)
    s.release()
    assert core("turn", u)["owner"] == "free"

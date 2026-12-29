"""Verified media reuse vs. registration-only reads and publication."""

import os
from concurrent.futures import CancelledError
from unittest.mock import Mock

import pytest
from recovery import current, make, run
from test_project_save import edit
from test_turn import window

from kerkizo import inspection, media_cache, store
from kerkizo.api import core
from kerkizo.editor.session import probe


@pytest.fixture
def sample(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("KERKIZO_FULL_VERIFY", raising=False)
    monkeypatch.delenv("KERKIZO_TURN", raising=False)
    u = make(tmp_path)
    movie = tmp_path / "samplemain.mkv"
    spy = Mock(wraps=store.digest)
    monkeypatch.setattr(store, "digest", spy)
    return u, movie, spy


def test_new_process_and_desktop_reuse(sample):
    u, movie, scan = sample
    # make initialized the unit through an independent CLI process.
    s = window(u)
    edit(s)
    assert s.commit()
    s.lease.close()
    assert run("turn", u)["owner"] == "free"
    assert run("open", u) == core("open", u)
    assert not scan.called
    assert probe(movie, 0)[0] == 6000
    assert not scan.called
    probe(movie, 0, reconnect=True)
    scan.assert_called_once_with(movie)


def test_reads_without_movie_and_no_publication(sample, monkeypatch):
    u, movie, scan = sample
    args = [("comments",), ("notices",), ("status",)]
    before = [core(op, u, *a) for op, *a in args]
    movie.unlink()
    token = core("begin", u)["token"]
    monkeypatch.setenv("KERKIZO_TURN", token)
    assert core("turn", u)["owner"] == "agent"
    assert [core(op, u, *a) for op, *a in args] == before
    for op, a in [
        ("open", []),
        ("handoff", ["--brief"]),
        ("notice", [dict(title="x", body="x")]),
        ("final", ["ja"]),
    ]:
        with pytest.raises(FileNotFoundError):
            core(op, u, *a)
    assert core("finish", u)["owner"] == "free"
    assert not scan.called
    monkeypatch.setenv("KERKIZO_FULL_VERIFY", "1")
    with pytest.raises(FileNotFoundError):
        core("comments", u)


def test_registration_and_snapshot_must_still_match(sample):
    u, _, scan = sample
    p = u / "inputs/media.toml"
    p.write_text(p.read_text().replace('edition_id="cut"', 'edition_id="different"'))
    with pytest.raises(ValueError, match="media identity"):
        core("handoff", u)
    (u / "inputs/manifest.md").write_text("missing")
    with pytest.raises(ValueError, match="manifest"):
        core("comments", u)
    assert not scan.called


@pytest.mark.parametrize(
    "case", ["ctime", "replace", "damaged", "permissions", "missing"]
)
def test_recheck_then_reuse(sample, case):
    u, movie, scan = sample
    proof = media_cache.location(movie, u.parent.parent)
    assert proof.stat().st_size == 129 and not proof.stat().st_mode & 0o077
    if case == "ctime":
        movie.chmod(0o400)
    elif case == "replace":
        tmp = movie.with_suffix(".tmp")
        tmp.write_bytes(movie.read_bytes())
        tmp.replace(movie)
    elif case == "damaged":
        proof.write_bytes(bytes(129))
    elif case == "permissions":
        proof.chmod(0o644)
    else:
        proof.unlink()
    core("turn", u)
    core("comments", u)
    assert not scan.called
    core("handoff", u)
    scan.assert_called_once_with(movie)
    core("open", u)
    scan.assert_called_once_with(movie)


def freeze_movie(monkeypatch, movie, key):
    original = store.stamp

    def frozen(p):
        return key if p == movie else original(p)

    monkeypatch.setattr(store, "stamp", frozen)
    monkeypatch.setattr(media_cache, "stamp", frozen)


def corrupt(movie, offset):
    old = movie.stat()
    with movie.open("r+b") as f:
        f.seek(offset)
        b = f.read(1)[0]
        f.seek(offset)
        f.write(bytes([b ^ 1]))
    os.utime(movie, ns=(old.st_atime_ns, old.st_mtime_ns))


@pytest.mark.parametrize("sampled", [True, False])
def test_changed_bytes_with_original_size_and_mtime(sample, monkeypatch, sampled):
    u, movie, scan = sample
    before = current(u)
    key = store.stamp(movie)
    corrupt(movie, key[2] // 2 if sampled else media_cache.BLOCK + 1)
    assert store.stamp(movie)[:4] == key[:4]
    if sampled:
        # Even with unchanged metadata, a different sample requires a scan.
        freeze_movie(monkeypatch, movie, key)
    with pytest.raises(ValueError, match="media digest"):
        window(u)
    scan.assert_called_once_with(movie)
    assert core("turn", u)["owner"] == "free"
    assert current(u) == before


def test_final_and_strict_ignore_even_matching_samples(sample, monkeypatch):
    u, movie, scan = sample
    old = store.stamp(movie)
    corrupt(movie, media_cache.BLOCK + 1)
    freeze_movie(monkeypatch, movie, old)
    with pytest.raises(ValueError, match="media digest"):
        core("final", u, "ja")
    monkeypatch.setenv("KERKIZO_FULL_VERIFY", "1")
    with pytest.raises(ValueError, match="media digest"):
        core("handoff", u)
    assert scan.call_count == 2 and not list((u / "final").glob("*.srt"))


def test_final_scans_once_and_rechecks_stamp(sample, monkeypatch):
    u, movie, scan = sample
    original = store.track_status

    def race(*args, **kwargs):
        status = original(*args, **kwargs)
        movie.touch()
        return status

    monkeypatch.setattr(store, "track_status", race)
    with pytest.raises(ValueError, match="concurrent edit"):
        core("final", u, "ja")
    scan.assert_called_once_with(movie)
    assert not list((u / "final").glob("*.srt"))


def test_interrupted_scan_and_changed_sample(sample, monkeypatch):
    u, movie, scan = sample
    path = media_cache.location(movie, u.parent.parent)
    path.unlink()

    def cancel(message):
        if message.startswith("Checking fingerprint"):
            task.cancel()

    task = inspection.Inspection(cancel)
    with inspection.tracking(task), pytest.raises(CancelledError):
        window(u)
    assert not path.exists() and core("turn", u)["owner"] == "free"
    core("open", u)
    raw = path.read_bytes()
    original = media_cache.sample

    def race(*args):
        result = original(*args)
        movie.touch()
        return result

    monkeypatch.setattr(media_cache, "sample", race)
    with pytest.raises(ValueError, match="File changed during media check"):
        core("open", u)
    assert path.read_bytes() == raw


def test_unavailable_cache_does_not_skip_check(sample, monkeypatch):
    u, movie, scan = sample
    monkeypatch.setenv("XDG_CACHE_HOME", str(u / "state"))
    assert core("open", u)["snapshot"]["identity"]
    scan.assert_called_once_with(movie)
    assert not (u / "state/subwork").exists()
    corrupt(movie, media_cache.BLOCK + 1)
    with pytest.raises(ValueError, match="media digest"):
        core("open", u)


def test_media_replaced_on_save_keeps_draft(sample):
    u, movie, _ = sample
    s = window(u)
    edit(s)
    before = current(u)
    corrupt(movie, media_cache.BLOCK + 1)
    with pytest.raises(ValueError, match="media digest"):
        s.commit()
    assert s.dirty() and core("turn", u)["owner"] == "editor"
    assert current(u) == before
    s.release()
    assert core("turn", u)["owner"] == "recovery"

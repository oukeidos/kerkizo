"""Exact-content proof reuse must agree with the original validators."""

import os

import pytest
from recovery import current, edit, make, run
from test_rounds import ask, reply

from kerkizo import history_cache as cache
from kerkizo import store
from kerkizo.api import core
from kerkizo.formats import document, encode, parse, sha


@pytest.fixture
def sample(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.delenv("KERKIZO_FULL_VERIFY", raising=False)
    u = make(tmp_path)
    q = ask(u)
    reply(u, q, "r1", {"a": "Quoted review text"})
    patch = edit(u, "Private edit")
    core("apply", u, patch)
    expected = core("handoff", u)
    path = cache.location(u).with_suffix(".proof")
    return u, path, expected


def fresh():
    store.verified.cache_clear()
    store.validated_snapshot.cache_clear()
    store._review_schema.cache_clear()


def test_query_uses_proofs_but_writes_and_full_verification_do_not(sample, monkeypatch):
    u, path, expected = sample
    raw = path.read_bytes()
    assert not path.stat().st_mode & 0o077
    assert "Quoted review text".encode() not in raw
    assert "Private edit".encode() not in raw
    assert run("handoff", u) == expected
    calls = []

    def trace(data, kind):
        calls.append(kind)
        return document(data, kind)

    monkeypatch.setattr(store, "document", trace)
    monkeypatch.setattr(cache, "document", trace)
    fresh()
    assert core("handoff", u) == expected
    assert not calls
    assert cache._proofs.get() is None
    fresh()
    core("open", u)
    assert set(calls) >= {"snapshot", "patch", "request", "response"}
    fresh()
    calls.clear()
    monkeypatch.setenv("KERKIZO_FULL_VERIFY", "1")
    assert core("handoff", u) == expected
    assert set(calls) >= {"snapshot", "patch", "request", "response"}
    assert path.read_bytes() == raw


def test_broken_index_fallback_and_no_failed_query_publication(sample, monkeypatch):
    u, path, expected = sample
    snapshot = current(u)
    fingerprint = sha(snapshot.read_bytes())
    raw = path.read_bytes()
    with cache.document_proofs(u, True):
        assert cache.matches("snapshot", fingerprint)
        assert not cache.matches("request", fingerprint)
    with monkeypatch.context() as ctx:
        ctx.setattr(cache, "VERSION", "a" * 64)
        with cache.document_proofs(u, True):
            assert not cache.matches("snapshot", fingerprint)
    with pytest.raises(LookupError):
        with cache.document_proofs(u, True):
            cache.confirmed("response", fingerprint)
            raise LookupError
    assert cache._proofs.get() is None
    assert path.read_bytes() == raw
    for damaged in (b"malformed", raw[:-1] + bytes([raw[-1] ^ 1])):
        path.write_bytes(damaged)
        assert run("handoff", u) == expected
        with cache.document_proofs(u, True):
            assert cache.matches("snapshot", fingerprint)
    path.chmod(0o644)
    with cache.document_proofs(u, True):
        assert not cache.matches("snapshot", fingerprint)
    path.unlink()
    other = path.with_suffix(".original")
    other.write_bytes(raw)
    other.chmod(0o600)
    path.symlink_to(other)
    with cache.document_proofs(u, True):
        assert not cache.matches("snapshot", fingerprint)
    assert run("handoff", u) == expected
    assert not path.is_symlink() and other.read_bytes() == raw


def test_exact_content_and_new_files_rechecked_in_cli(sample):
    u, path, expected = sample
    q = next((u / "reviews").glob("*/request.json"))
    answer = q.parent / "responses/r1.json"
    snapshot = current(u)
    patch = next((u / "history/patches").glob("*/patch.json"))
    for target in [q, answer, snapshot, patch, snapshot.parent / "tracks/ko.srt"]:
        st = target.stat()
        data = target.read_bytes()
        if target.suffix == ".json":
            # Keep size, timestamps and JSON syntax; corrupt required schema value.
            damaged = data.replace(b"subwork.", b"suxwork.", 1)
        else:
            damaged = b"!" + data[1:]
        assert len(data) == len(damaged) and data != damaged
        target.write_bytes(damaged)
        os.utime(target, ns=(st.st_atime_ns, st.st_mtime_ns))
        run("handoff", u, fail=2)
        target.write_bytes(data)
        assert run("handoff", u) == expected
    new = answer.with_name("extra.json")
    new.write_bytes(encode(dict(parse(answer.read_bytes()), response_id="extra")))
    run("handoff", u, fail=2)
    new.unlink()
    assert run("handoff", u) == expected


def test_index_limit_and_unwritable_cache(sample, monkeypatch):
    u, path, expected = sample
    monkeypatch.setattr(cache, "_LIMIT", 2)
    path.unlink()
    with cache.document_proofs(u, False):
        for digest in ("a", "b", "c"):
            cache.confirmed("patch", digest * 64)
    with cache.document_proofs(u, True):
        assert not cache.matches("patch", "a" * 64)
        assert cache.matches("patch", "c" * 64)

    def unavailable(*a):
        raise OSError("cache storage not available")

    monkeypatch.setattr(cache, "_replace", unavailable)
    fresh()
    assert core("handoff", u) == expected
    assert cache._proofs.get() is None


def test_pinned_headers_agree_with_standard_schema(monkeypatch):
    from kerkizo.formats import bulk_enabled, shape

    assert bulk_enabled
    identity = dict(
        project_id="film",
        unit_id="main",
        edition_id="v1",
        media_sha256="d" * 64,
        audio_index=0,
    )
    unusual = [
        True,
        False,
        -1,
        0,
        1,
        0.0,
        2**53 - 1,
        2**53,
        None,
        {},
        [],
        "",
        "a\n",
        "a\r",
        "abc",
        "A_B",
        "한글",
        "a" * 96,
        "a" * 97,
    ]
    cases = [("identity", identity), ("identity", dict(identity, extra=1))]
    for key in identity:
        cases.append(("identity", {k: v for k, v in identity.items() if k != key}))
        cases += [
            ("identity", dict(identity, **{key: v}))
            for v in unusual + ["A" * 64, "a" * 64 + "\n"]
        ]
    for value in unusual:
        cases += [(name, value) for name in ("identity", "ms", "id", "range")]
        cases += [("range", dict(start_ms=0, end_ms=value))]
    for kind, data in cases:
        outcomes = []
        for full in ("", "1"):
            monkeypatch.setenv("KERKIZO_FULL_VERIFY", full)
            try:
                assert shape(data, kind) is data
                outcomes.append("accepted")
            except ValueError as error:
                outcomes.append(str(error))
        assert outcomes[0] == outcomes[1], (kind, data)

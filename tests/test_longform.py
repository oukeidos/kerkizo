"""The fast and full verification paths must agree, including on damage."""

import os
from copy import deepcopy
from pathlib import Path

import pytest
from recovery import current, edit, make, run

from kerkizo import history_cache, store
from kerkizo.api import core
from kerkizo.formats import bulk_enabled, parse, validate


def test_bulk_shape(monkeypatch):
    assert bulk_enabled
    snap = parse(
        (Path(__file__).parent / "fixtures/v3/review/snapshot.json").read_bytes()
    )

    def cases():
        yield snap
        for field, value in [
            ("cue_id", "x\n"),
            ("cue_id", True),
            ("layout", "other"),
            ("speech", dict(start_ms=True, end_ms=50)),
            ("lines", []),
            ("lines", [dict(text="abc\n")]),
            ("origin", []),
            ("origin", [dict(source_sha256="g" * 64, locator="x")]),
            ("extra", False),
        ]:
            obj = deepcopy(snap)
            obj["tracks"][0]["cues"][0][field] = value
            yield obj
        for field, value in [
            ("links", [dict(source_ids=[], target_ids=[])]),
            ("links", [dict(source_ids=["x", "x"], target_ids=["y"])]),
            ("pending", [dict(track_id="ko", cue_id="x", flags=["invalid"])]),
        ]:
            yield dict(snap, **{field: value})

    for i, obj in enumerate(cases()):
        for full in (False, True):
            if full:
                monkeypatch.setenv("KERKIZO_FULL_VERIFY", "1")
            else:
                monkeypatch.delenv("KERKIZO_FULL_VERIFY", raising=False)
            if i:
                with pytest.raises(ValueError):
                    validate(obj, "snapshot")
            else:
                validate(obj, "snapshot")


def test_verified_prefix(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.delenv("KERKIZO_FULL_VERIFY", raising=False)
    u = make(tmp_path)
    initial = current(u)
    patch = edit(u, "한낮")
    core("apply", u, patch)
    reference = core("handoff", u)
    cache = history_cache.location(u)
    assert cache.is_file()
    assert history_cache.restore(u, store.unchanged)[2] == [patch]
    # Mutating a public result must not mutate the cached history.
    core("history", u)[0]["issues"].clear()
    assert core("history", u) == [patch]
    store.verified.cache_clear()
    assert core("handoff", u) == reference
    cache.write_bytes(b"bad index")
    store.verified.cache_clear()
    assert core("handoff", u) == reference
    assert run("handoff", u) == reference
    monkeypatch.setenv("KERKIZO_FULL_VERIFY", "1")
    assert core("handoff", u) == reference
    monkeypatch.delenv("KERKIZO_FULL_VERIFY")
    folder = u / "history/patches" / patch["patch_id"]
    media = Path(core("unit", u)["path"])
    for f in [
        initial,
        initial.parent / "tracks/ko.srt",
        initial.parent / "parent",
        u / "runs/r0/initial.json",
        folder / "qa.txt",
        folder / "patch.json",
        folder / "receipt.json",
        current(u),
        media,
    ]:
        old = f.read_bytes()
        st = f.stat()
        try:
            f.write_bytes((old[:-1] + b"!") if old else b"!")
            os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
            with pytest.raises((OSError, ValueError)):
                core("handoff", u)
            run("handoff", u, fail=2)
        finally:
            f.write_bytes(old)
        assert core("handoff", u) == reference


@pytest.mark.parametrize("mode", ["normal", "full", "eviction"])
def test_previous_history_changed_during_publish(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    if mode == "full":
        monkeypatch.setenv("KERKIZO_FULL_VERIFY", "1")
    else:
        monkeypatch.delenv("KERKIZO_FULL_VERIFY", raising=False)
    u = make(tmp_path)
    first = edit(u, "한낮")
    core("apply", u, first)
    previous = current(u)
    second = edit(u, "낮 시간")
    old = u / "history/patches" / first["patch_id"] / "qa.txt"
    before = old.read_bytes()

    def stop(at):
        if mode == "eviction" and at == "receipt":
            store.verified.cache_clear()
        if at == "receipt":
            old.write_bytes(before[:-1] + b"!")

    monkeypatch.setattr(store, "stop", stop)
    with pytest.raises(ValueError, match="concurrent edit"):
        core("apply", u, second)
    assert current(u) == previous


def test_recheck_prepared_snapshot_under_lock(tmp_path, monkeypatch):
    from test_project_save import edit, session

    from kerkizo.editor import project_save

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    s = session(u)
    edit(s)
    source = current(u)
    path = source.parent / "tracks/ko.srt"
    data = path.read_bytes()
    stat = path.stat()
    original = project_save.project

    def replace(*a, **kw):
        other = path.with_suffix(".tmp")
        other.write_bytes(data[:-1] + b"!")
        os.utime(other, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        os.replace(other, path)
        return original(*a, **kw)

    with monkeypatch.context() as m:
        m.setattr(project_save, "project", replace)
        with pytest.raises(ValueError, match="track file"):
            s.commit()
    assert current(u) == source and s.dirty()
    assert store._transaction.get() is None
    path.write_bytes(data)
    assert s.commit()
    assert store._transaction.get() is None


def test_large_project_draft_after_commit(tmp_path, monkeypatch):
    import json

    from longform import inputs, setup
    from test_project_save import session

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = setup(tmp_path, 300, inputs(tmp_path, 300))
    s = session(u)
    for i in (0, 128, 299):
        c = s.state["tracks"][1]["cues"][i]
        s.edit(1, "edit", [c["cue_id"]], f"수정 {i}", 3000 * i, 3000 * i + 2000)
        preview = json.loads(s.file.read_bytes())
        assert (
            preview["base"] == s.base
            and preview["state"] == s.state
            and s.base != s.state
        )
        assert s.commit()
        after = json.loads(s.file.read_bytes())
        assert after["base"] == s.base == core("open", u)["snapshot"]
        assert after["state"] == s.state
        assert session(u).state == s.state
    bad = deepcopy(s.base)
    bad["links"].append(dict(reversed(list(bad["links"][0].items()))))
    with pytest.raises(ValueError, match="duplicate link"):
        validate(bad, "snapshot")


def test_review_origin_is_private_and_revalidated(tmp_path, monkeypatch):
    from test_project_save import edit, note, session

    from kerkizo.formats import text

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.delenv("KERKIZO_FULL_VERIFY", raising=False)
    u = make(tmp_path)
    original = current(u)
    s = session(u)
    note(s)
    assert s.commit()
    edit(s)
    assert s.commit()
    assert len(s._review_basis) == 1
    before = text(s.submitted_notes[0]["quotes"][0])
    s.submitted_notes[0]["quotes"][0]["lines"][0]["text"] = "Contamination"

    def change(word):
        cue = s.state["tracks"][1]["cues"][0]
        s.edit(1, "edit", [cue["cue_id"]], word, 0, 890)

    change("Another edit")
    assert s.commit() and text(s.submitted_notes[0]["quotes"][0]) == before
    previous = current(u)
    change("Next edit")
    old = original.parent / "tracks/ko.srt"
    raw = old.read_bytes()
    st = old.stat()
    old.write_bytes(raw[:-1] + b"!")
    os.utime(old, ns=(st.st_atime_ns, st.st_mtime_ns))
    with pytest.raises(ValueError):
        s.commit()
    assert current(u) == previous and s.dirty()
    old.write_bytes(raw)
    assert s.commit()
    assert text(s.submitted_notes[0]["quotes"][0]) == before
    assert store._review_basis.get() is None

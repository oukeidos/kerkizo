import json
from types import SimpleNamespace

import pytest

from kerkizo import document
from kerkizo.editor.session import Session
from kerkizo.formats import render


def new(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    args = SimpleNamespace(unit=None, media=None, audio=0, srt=[], lang="ko")
    s = Session(args)
    s.edit(0, "add", [], "안녕 朝", 100, 900)
    return s, args, tmp_path / "demo.subwork"


def test_roundtrip(tmp_path, monkeypatch):
    s, args, path = new(tmp_path, monkeypatch)
    s.ui.update(at=110, zoom=152.5, bookmarks=[11], selection=[])
    s.notes = [
        dict(note_id="n1", memo="Review", at_ms=100, category="scope/gap", quotes=[])
    ]
    s.write(path)
    args.document = path
    other = Session(args)
    assert other.ui == s.ui and other.notes == s.notes
    assert render(other.state["tracks"][0]) == render(s.state["tracks"][0])
    with pytest.raises(ValueError):
        other.write(tmp_path / "a.srt")
    doc = json.loads(path.read_text())
    assert (doc["format"], doc["version"]) == ("subwork", 1)
    doc["tracks"][0]["cues"][0]["lines"][0]["text"] = "Change"
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="fingerprint"):
        document.read(path)
    doc["version"] = 2
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="Unsupported"):
        document.read(path)


def test_stale_write(tmp_path, monkeypatch):
    s, args, path = new(tmp_path, monkeypatch)
    s.write(path)
    with pytest.raises(FileExistsError):
        s.write(path)
    path.write_text("external")
    with pytest.raises(ValueError, match="External"):
        s.write(path, s.expected)
    assert path.read_text() == "external"
    target = tmp_path / "other.srt"
    s.write(target)
    assert target.read_bytes() == render(s.state["tracks"][0])


def test_missing_media_and_view(tmp_path, monkeypatch):
    s, args, path = new(tmp_path, monkeypatch)
    s.media = tmp_path / "missing.mkv"
    s.base["media_sha256"] = "0" * 64
    s.write(path)
    args.document = path
    reopened = Session(args)
    assert reopened.media is None and reopened.missing == s.media
    assert len(reopened.state["tracks"][0]["cues"]) == 1
    data = json.loads(path.read_bytes())
    assert data["media"]["path"] == "missing.mkv"
    data["view"]["pending"] = ["broken"]
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="draft"):
        Session(args)


def test_same_start_reorder_keeps_each_end(tmp_path, monkeypatch):
    s, _, _ = new(tmp_path, monkeypatch)
    s.edit(0, "add", [], "둘", 100, 1500)
    s.edit(0, "add", [], "셋", 100, 2300)
    original = s.state["tracks"][0]["cues"]
    s.edit(0, "slot", [original[0]["cue_id"]], l=2)
    assert s.state["tracks"][0]["cues"] == original[1:] + original[:1]
    s.restore(False)
    assert s.state["tracks"][0]["cues"] == original


@pytest.mark.parametrize("corruption", ["backwards", "anchor", "duplicate", "quotes"])
def test_malformed_comment_never_reaches_editor(tmp_path, monkeypatch, corruption):
    s, _, path = new(tmp_path, monkeypatch)
    s.write(path)
    doc = json.loads(path.read_bytes())
    note = dict(
        note_id="n",
        category="scope/range",
        quotes=[],
        cue_ids=[],
        memo="Memo",
        at_ms=50,
        window=dict(start_ms=50, end_ms=500),
    )
    doc["notes"] = [note]
    if corruption == "backwards":
        note["window"]["end_ms"] = 5
    elif corruption == "anchor":
        doc["view"]["anchor"] = {"category": "scope/range"}
    elif corruption == "duplicate":
        doc["notes"].append(note)
    else:
        note["quotes"] = [{}]
    path.write_text(json.dumps(doc))
    original = path.read_bytes()
    with pytest.raises(ValueError):
        document.read(path)
    assert path.read_bytes() == original


def test_position_sidecar(tmp_path, monkeypatch):
    s, args, path = new(tmp_path, monkeypatch)
    source = tmp_path / "sample.srt"
    source.write_bytes(render(s.state["tracks"][0]))
    args.srt = ["ko=" + str(source)]
    s = Session(args)
    s.save()
    before = s.file.read_bytes()
    s.ui["at"] = 540
    s.save_position()
    assert s.file.read_bytes() == before
    assert Session(args).ui["at"] == 540
    pos = s.cache / "position.json"
    stale = pos.read_bytes()
    s.ui.update(at=660, note="한글")
    s.save()
    pos.write_bytes(stale)
    assert Session(args).ui["at"] == 660
    pos.write_bytes(b"{")
    assert Session(args).ui["note"] == "한글"
    other = Session(args)
    s.ui["at"] = 700
    s.save()
    with pytest.raises(ValueError):
        other.save_position()
    assert other.conflict.exists()


def test_async_draft_then_edit(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    s, args, path = new(tmp_path, monkeypatch)
    key = s.state["tracks"][0]["cues"][0]["cue_id"]
    with ThreadPoolExecutor(max_workers=1) as worker:
        gate = Event()
        worker.submit(gate.wait, 3)
        s.ui["note"] = "Initial note"
        s.queue_draft(worker)
        s.ui["note"] = "Later"
        gate.set()
        s.finish_draft()
        assert json.loads(s.file.read_bytes())["ui"]["note"] == "Initial note"
        s.queue_draft(worker)
        s.edit(0, "edit", [key], "수정", 100, 900)
        assert not s.draft_job
        draft = json.loads(s.file.read_bytes())
        assert (
            draft["ui"]["note"] == "Later"
            and draft["state"]["tracks"][0]["cues"][0]["lines"][0]["text"] == "수정"
        )
        s.file.write_bytes(b"external")
        s.queue_draft(worker)
        with pytest.raises(ValueError):
            s.finish_draft()
        assert (
            s.save_blocked
            and s.conflict.exists()
            and s.file.read_bytes() == b"external"
        )


def test_position_proof_and_conflict(tmp_path, monkeypatch):
    import os

    from kerkizo.editor import session

    monkeypatch.delenv("KERKIZO_FULL_VERIFY", raising=False)
    s, _, _ = new(tmp_path, monkeypatch)
    s.save()
    before = s.file.read_bytes()
    original = session.digest
    reads = []

    def count(path):
        reads.append(path)
        return original(path)

    monkeypatch.setattr(session, "digest", count)
    for i in range(4):
        s.ui["at"] = i
        s.save_position()
    assert reads == [s.file]
    monkeypatch.setenv("KERKIZO_FULL_VERIFY", "1")
    s.save_position()
    assert len(reads) == 2
    monkeypatch.delenv("KERKIZO_FULL_VERIFY")
    changed = before.replace("안녕".encode(), "Change".encode())
    assert before != changed and len(changed) == len(before)
    times = s.file.stat()
    s.file.write_bytes(changed)
    os.utime(s.file, ns=(times.st_atime_ns, times.st_mtime_ns))
    with pytest.raises(ValueError, match="Draft changed"):
        s.save_position()
    assert s.file.read_bytes() == changed and s.conflict.exists()

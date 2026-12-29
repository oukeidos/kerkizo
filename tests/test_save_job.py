from types import SimpleNamespace

import pytest
from recovery import make
from test_project_save import edit, note, record, request, session
from test_turn import window

from kerkizo.api import core
from kerkizo.editor.save_job import SaveJob
from kerkizo.editor.session import Session
from kerkizo.editor.targets import capture
from kerkizo.formats import text


def change(s, t=1):
    c = s.state["tracks"][t]["cues"][0]
    s.apply_edit(
        *s.prepare_edit(t, "edit", [c["cue_id"]], "두 번째", 0, 890), persist=False
    )


def test_return_to_saved_text_after_background_edit(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    qid = request(u)
    s = window(u)
    edit(s)
    job = SaveJob(s)
    change(s)
    assert job.run()
    job.merge(s, True)
    assert s.dirty() and text(s.state["tracks"][1]["cues"][0]) == "두 번째"

    # Retype the published text, without using the undo snapshot.
    edit(s)
    assert not s.dirty()
    s.restore(False)
    assert s.dirty() and text(s.state["tracks"][1]["cues"][0]) == "두 번째"
    s.restore(True)
    assert not s.dirty() and not s.commit()
    note(s)
    record(s, qid)
    assert s.commit()
    s.release()
    assert len(core("history", u)) == len(core("comments", u)) == 1
    row = next(
        r for r in core("open", u)["reviews"] if r["request"]["request_id"] == qid
    )
    assert len(row["submissions"]) == 1
    assert core("turn", u)["owner"] == "free"


def test_reopen_draft_with_old_srt_digest(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    s = window(u)
    old = s.base["tracks"][1]["srt_sha256"]
    edit(s)
    assert s.commit()
    # Older versions carried this derived value over from the previous base.
    s.state["tracks"][1] = dict(s.state["tracks"][1], srt_sha256=old)
    note(s)
    s.release()
    s = window(u)
    assert s.dirty() and s.commit() and not s.dirty()
    s.release()
    assert len(core("history", u)) == len(core("comments", u)) == 1


@pytest.mark.parametrize("fail", [False, True])
def test_edit_during_save(tmp_path, monkeypatch, fail):
    from kerkizo import store

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    q = request(u)
    s = session(u)
    edit(s)
    note(s)
    record(s, q)
    task = SaveJob(s)
    change(s)
    s.restore(False, persist=False)
    s.restore(True, persist=False)
    s.ui["answers"][q] = dict(
        s.ui["answers"][q], b=dict(item_id="b", answer_id="more", outcome="hold")
    )
    s.notes.append(
        dict(
            capture(
                "gap", s.state["tracks"][1], [], 800, s.base["revision_id"], s.limit
            ),
            memo="Add",
        )
    )
    if fail:

        def stop(name):
            if name == "pointer":
                raise OSError("stop")

        with monkeypatch.context() as m:
            m.setattr(store, "stop", stop)
            with pytest.raises(OSError):
                task.run()
        task.merge(s, False)
        s.save()
        s = session(u)
    else:
        assert task.run()
        task.merge(s, True)
    assert s.dirty() and [n["memo"] for n in s.notes] == ["Add"]
    assert text(s.state["tracks"][1]["cues"][0]) == "두 번째"
    assert text(s.base["tracks"][1]["cues"][0]) == "새 아침"
    assert s.commit()
    result = core("open", u)
    assert len(result["comments"]) == 2
    assert len(core("history", u)) == 2
    assert not s.dirty()
    assert any(
        r["head"] and len(r["head"]["response"]["answers"]) == 2
        for r in result["reviews"]
    )


def test_independent_job(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    p = tmp_path / "sample.srt"
    p.write_text("1\n00:00:00,000 --> 00:00:00,890\n아침\n")
    s = Session(
        SimpleNamespace(unit=None, media=None, audio=0, lang="ko", srt=["ko=" + str(p)])
    )
    job = SaveJob(s, p, s.expected)
    change(s, 0)
    job.run()
    job.merge(s, True)
    assert s.dirty() and "두 번째" not in p.read_text()
    s.write(p, s.expected)
    assert not s.dirty() and "두 번째" in p.read_text()


@pytest.mark.parametrize("kind", ["srt", "subwork"])
def test_sync_replaced_while_pending(tmp_path, monkeypatch, kind):
    """A non-cooperating sync client replaces a destination preserving its mtime."""
    import os
    import shutil

    from kerkizo import document

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    p = tmp_path / f"sample.{kind}"
    s = Session(
        SimpleNamespace(unit=None, media=None, audio=0, lang="ko", srt=[], desktop=True)
    )
    try:
        s.edit(0, "add", [], "아침", 0, 890)
        s.write(p)
        reference = p.read_bytes()
        change(s, 0)
        job = SaveJob(s, p, s.expected)
        other = p.with_name("replacement." + kind)
        if kind == "srt":
            other.write_bytes(reference.replace("아침".encode(), "저녁".encode()))
        else:
            from kerkizo.formats import encode, render, sha

            doc, _ = document.read(p)
            t = doc["tracks"][0]
            t["cues"][0]["lines"][0]["text"] = "저녁"
            t["srt_sha256"] = sha(render(t))

            other.write_bytes(encode(doc))
            document.read(other)
        assert other.stat().st_size == len(reference)
        shutil.copystat(p, other)
        os.replace(other, p)
        foreign = p.read_bytes()
        with pytest.raises(ValueError, match="External change"):
            job.run()
        job.merge(s, False)
        assert s.dirty() and p.read_bytes() == foreign != reference
        s.save()
        assert "두 번째" in s.file.read_text()
        rescued = p.with_name("local." + kind)
        s.write(rescued)
        assert "두 번째" in rescued.read_text()
        assert p.read_bytes() == foreign and "저녁" in p.read_text()
    finally:
        s.lease.close()


def test_late_review_during_save(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "first"))
    u = make(tmp_path)
    q = request(u)
    local = session(u)
    edit(local)
    record(local, q)
    job = SaveJob(local)
    change(local)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "second"))
    incoming = session(u)
    record(incoming, q, "b")
    assert incoming.commit()
    with pytest.raises(ValueError, match="Another response"):
        job.run()
    job.merge(local, False)
    local.save()
    assert not core("history", u)
    assert local.dirty() and "a" in local.ui["answers"][q]
    assert text(local.state["tracks"][1]["cues"][0]) == "두 번째"
    assert (
        core("open", u)["reviews"][0]["head"]["response"]["answers"][0]["item_id"]
        == "b"
    )

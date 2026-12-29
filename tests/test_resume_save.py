"""Exact plan resumption after GTK worker publication failures."""

import errno
from unittest.mock import Mock, patch

import pytest
from test_project_save import edit, note, record, request
from test_rescue import check_batch, choose, prompt
from test_rescue import u as u
from test_save_job import change
from test_turn import window

from kerkizo import store
from kerkizo.api import core
from kerkizo.editor.save_job import SaveJob
from kerkizo.formats import text


def interrupt(s, at, *, newer=False):
    job = SaveJob(s)
    persist = store.persist
    count = 0

    def write(path, *a, **kw):
        nonlocal count
        if "reviews" in path.parts:
            count += 1
            if at == f"write-{count}":
                raise OSError("injected")
        result = persist(path, *a, **kw)
        if count == 3 and at == "after" and "responses" in path.parts:
            raise OSError("injected")
        return result

    def stop(stage):
        if stage == at:
            raise OSError("injected")

    if newer:
        change(s)
        s.ui["note"] = "Follow-up"
    with (
        patch.object(store, "persist", write),
        patch.object(store, "stop", stop),
        pytest.raises(OSError, match="injected"),
    ):
        job.run()
    job.merge(s, False)
    assert s.saving and core("turn", s.unit)["owner"] == "editor"


def prepare(u):
    qid = request(u)
    s = window(u)
    edit(s)
    note(s)
    record(s, qid)
    return s


@pytest.mark.parametrize(
    "at",
    [
        "patch",
        "snapshot",
        "tracks",
        "qa",
        "receipt",
        "pointer",
        "write-1",
        "write-2",
        "write-3",
        "after",
    ],
)
@pytest.mark.parametrize("reopen", [False, True])
def test_resume(u, at, reopen):
    s = prepare(u)
    interrupt(s, at)
    assert not s.outdated()
    if reopen:
        s.release()
        s = window(u)
    else:
        assert s.commit()
    check_batch(u)
    assert not s.dirty() and not s.commit()
    s.release()
    assert core("turn", u)["owner"] == "free"
    check_batch(u)


def fail_first_temp(s, stage, *, fail_marker=False):
    """Fail inside persist, before linking a first response or comment."""
    job = SaveJob(s)
    temporary = store.tempfile.NamedTemporaryFile
    attempted = []

    def create(*args, **kwargs):
        folder = kwargs["dir"]
        if fail_marker and attempted and folder == s.unit / "state":
            raise OSError(errno.ENOSPC, "disk full")
        if not folder.is_relative_to(s.unit / "reviews"):
            return temporary(*args, **kwargs)
        attempted.append(folder)
        error = OSError(errno.ENOSPC, "disk full")
        if stage == "create":
            raise error
        f = temporary(*args, **kwargs)
        f.write = Mock(side_effect=error)
        return f

    with (
        patch.object(store.tempfile, "NamedTemporaryFile", create),
        pytest.raises(OSError, match="disk full"),
    ):
        job.run()
    job.merge(s, False)
    assert s.saving and len(attempted) == 1
    return attempted[0]


@pytest.mark.parametrize("reopen", [False, True])
@pytest.mark.parametrize("stage", ["create", "write"])
def test_first_review_file_failure(u, stage, reopen):
    s = prepare(u)
    fail_first_temp(s, stage)
    assert not s.outdated()
    assert len(core("history", u)) == 1 and not core("comments", u)
    if reopen:
        s.turn.detach()  # No further draft write before restart.
        s = window(u)
    else:
        assert s.commit()
    check_batch(u)
    assert not s.dirty() and not s.commit()
    s.release()
    assert core("turn", u)["owner"] == "free"


def test_first_comment_file_failure(u):
    s = window(u)
    note(s)
    fail_first_temp(s, "create")
    assert not s.outdated() and not core("comments", u)
    s.turn.detach()
    s = window(u)
    assert len(core("comments", u)) == 1 and not core("history", u)
    assert not s.dirty() and not s.commit()
    s.release()


def test_retry_when_disk_full_also_prevents_marker_update(u):
    s = prepare(u)
    fail_first_temp(s, "create", fail_marker=True)
    assert not s.outdated() and s.commit()
    check_batch(u)
    s.release()
    assert core("turn", u)["owner"] == "free"


@pytest.mark.parametrize("fail_marker", [False, True])
def test_replaced_directory_after_failed_first_write(u, fail_marker):
    s = prepare(u)
    folder = fail_first_temp(s, "write", fail_marker=fail_marker)
    assert not s.outdated()
    folder.rename(u / "old")
    folder.mkdir()
    assert s.outdated()
    with pytest.raises(ValueError, match="External change"):
        s.commit()
    s.release()
    assert not prompt(u).can_restore
    assert not core("comments", u)


def test_later_input(u):
    s = prepare(u)
    interrupt(s, "write-1", newer=True)
    assert s.commit()
    assert s.dirty() and text(s.state["tracks"][1]["cues"][0]) == "두 번째"
    check_batch(u)
    s.release()
    s = window(u)
    assert s.ui["note"] == "Follow-up" and s.commit()
    assert len(core("history", u)) == 2 and len(core("comments", u)) == 1
    s.discard(explicit=True)
    s.release()


@pytest.mark.parametrize("kind", ["notice", "pointer", "response"])
def test_external_after_partial(u, kind):
    notice = core("notice", u, dict(title="Check input", body="Check input"))
    s = prepare(u)
    interrupt(s, "write-2")
    path = {
        "notice": u / "state/notices" / (notice["notice_id"] + ".json"),
        "pointer": u / "state/current.txt",
        "response": next((u / "reviews").glob("*/responses/*.json")),
    }[kind]
    copy = path.with_suffix(".tmp")
    copy.write_bytes(path.read_bytes())
    copy.replace(path)
    with pytest.raises(ValueError, match="External change. Keep the draft"):
        s.commit()
    assert s.outdated() and s.saving and not core("comments", u)
    s.release()
    ask = prompt(u)
    assert not ask.can_restore
    w = choose(u, ask, "adopt")
    assert not core("comments", u) and list(w.cache.glob("conflict-*.json"))
    w.release()


def test_retry_worker_keeps_followup_answers_and_comments(u):
    s = prepare(u)
    interrupt(s, "write-1", newer=True)
    qid = next(iter(s.ui["answers"]))
    record(s, qid, "b")
    # Keep the first answer in the later response as the editor does.
    first = s.saving["replies"][0]["answers"][0]
    s.ui["answers"][qid]["a"] = first
    note(s)
    task = SaveJob(s)
    assert task.run()
    task.merge(s, True)
    check_batch(u)
    assert s.dirty() and len(s.notes) == 1 and set(s.ui["answers"][qid]) == {"a", "b"}
    assert text(s.state["tracks"][1]["cues"][0]) == "두 번째"
    s.save()
    s.release()
    s = window(u)
    assert s.commit()
    view = core("open", u)
    item = next(r for r in view["reviews"] if r["request"]["request_id"] == qid)
    assert len(view["comments"]) == 2 and len(item["submissions"]) == 2
    assert len(item["head"]["response"]["answers"]) == 2
    s.discard(explicit=True)
    s.release()


def test_partial_reviews_without_caption_patch(u):
    qid = request(u)
    s = window(u)
    record(s, qid)
    note(s)
    interrupt(s, "write-2")
    assert not s.outdated() and s.commit()
    view = core("open", u)
    assert not core("history", u)
    assert len(view["comments"]) == 1 and len(view["reviews"]) == 2
    assert not s.commit()
    s.release()

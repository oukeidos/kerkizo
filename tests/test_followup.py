"""Child exits after a durable follow-up, including partial project publication."""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from recovery import make
from test_project_save import edit, note, record, request

from kerkizo import store
from kerkizo.api import core
from kerkizo.editor import local
from kerkizo.editor.save_job import SaveJob
from kerkizo.editor.session import Session
from kerkizo.formats import bounds, text


def options(unit=None, **kwargs):
    return SimpleNamespace(
        unit=unit, media=None, audio=0, desktop=True, lang="ko", **kwargs
    )


def newer(s, job, t, qid=None):
    first = s.state["tracks"][t]["cues"][0]["cue_id"]
    with ThreadPoolExecutor(max_workers=1) as drafts:
        s.ui["note"] = "Draft"
        job.follow(s, drafts).result(5)
        s.apply_edit(
            *s.prepare_edit(t, "edit", [first], "두 번째", 50, 850), persist=False
        )
        s.ui.update(
            note="Another comment", pending=["50", "850", "Unapplied text", False]
        )
        if qid:
            s.ui["answers"][qid] = dict(
                s.ui["answers"][qid],
                b=dict(answer_id="more", item_id="b", outcome="hold"),
            )
            s.ui["reply_input"] = {qid + "/b": dict(memo="Another reply", head=None)}
        job.follow(s, drafts).result(5)
    stored = json.loads(s.file.read_bytes())
    assert stored["followup"]["sequence"] == 2
    assert stored["followup"]["job"] == job.id


def interrupt(path, stage):
    if path.suffix == ".srt":
        s = Session(options(srt=["ko=" + str(path)]))
        s.edit(
            0, "edit", [s.state["tracks"][0]["cues"][0]["cue_id"]], "First save", 0, 890
        )
        job = SaveJob(s, path, s.expected)
        newer(s, job, 0)
        if stage == "before":
            os._exit(77)
        assert job.run()
        os._exit(77)
    qid = request(path)
    s = Session(options(path))
    edit(s)
    note(s)
    record(s, qid)
    job = SaveJob(s)
    original = store._save_editor

    def hold(*args):
        if stage != "late":
            newer(s, job, 1, qid)
        if stage == "before":
            os._exit(77)
        return original(*args)

    with patch.object(store, "_save_editor", hold):
        if stage in ("patch", "pointer", "editor-write"):
            os.environ["KERKIZO_FAIL"] = stage
        assert job.run()
        if stage == "late":
            newer(s, job, 1, qid)
        os._exit(77)


def crash(path, stage):
    code = subprocess.run(
        [sys.executable, "-B", __file__, str(path), stage], timeout=30
    ).returncode
    assert code == (91 if stage in ("patch", "pointer", "editor-write") else 77)


def check_local(s, t):
    first = s.state["tracks"][t]["cues"][0]
    assert (text(first), bounds(first)) == ("두 번째", (50, 850))
    assert s.ui["note"] == "Another comment"
    assert s.ui["pending"][2] == "Unapplied text"


@pytest.mark.parametrize(
    "stage", ["before", "patch", "pointer", "editor-write", "finished", "late"]
)
def test_project_followup(tmp_path, monkeypatch, stage):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    crash(u, stage)
    assert len(list(local.drafts())) == 1
    s = Session(options(u))
    check_local(s, 1)
    (qid,) = s.ui["answers"]
    assert s.ui["reply_input"][qid + "/b"]["memo"] == "Another reply"
    review = next(r for r in s.reviews if r["request"]["request_id"] == qid)
    if stage == "before":
        assert not review["head"] and not core("history", u)
        assert len(s.notes) == 1
    else:
        assert not s.notes and len(core("comments", u)) == 1
        assert len(core("history", u)) == 1
        assert text(s.base["tracks"][1]["cues"][0]) == "새 아침"
        assert len(review["submissions"]) == 1
        assert (
            s.ui["reply_input"][qid + "/b"]["head"]
            == review["head"]["response"]["response_id"]
        )
        assert s.commit()
        assert not s.commit()
        assert len(core("history", u)) == 2
        assert len(core("comments", u)) == 1
        review = next(r for r in s.reviews if r["request"]["request_id"] == qid)
        assert len(review["submissions"]) == 2
        assert "Another comment" not in str(core("handoff", u, "--context"))
        assert "followup" not in json.loads(s.file.read_bytes())
    s.lease.close()


@pytest.mark.parametrize("stage", ["before", "finished"])
def test_single_followup(tmp_path, monkeypatch, stage):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    path = tmp_path / "input.srt"
    path.write_text("1\n00:00:00,000 --> 00:00:00,890\n처음\n")
    crash(path, stage)
    ((draft, _),) = local.drafts()
    s = Session(options(srt=[], recover=draft))
    check_local(s, 0)
    assert ("처음" if stage == "before" else "First save") in path.read_text()
    s.lease.close()


if __name__ == "__main__":
    interrupt(Path(sys.argv[1]), sys.argv[2])


def test_other_writer_preserves_followup(tmp_path, monkeypatch):
    from recovery import edit as patch_text

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    crash(u, "before")
    with pytest.raises(ValueError, match="Recovery pending"):
        core("apply", u, patch_text(u, "External edit"))
    s = Session(options(u))
    check_local(s, 1)
    assert "External edit" not in str(s.state) and s.dirty()
    s.lease.close()


def test_failed_followup_keeps_last_complete_draft(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    s = Session(options(u))
    edit(s)
    w = SaveJob(s)
    s.ui["note"] = "First entry"
    with ThreadPoolExecutor(max_workers=1) as pool:
        w.follow(s, pool).result(5)
        good = s.file.read_bytes()
        s.ui["note"] = "Next entry"
        with patch("os.fsync", side_effect=OSError("disk full")):
            with pytest.raises(OSError, match="disk full"):
                w.follow(s, pool).result(5)
        assert good == s.file.read_bytes()
        w.follow(s, pool).result(5)
        assert w.run()
        w.merge(s, True)
        assert json.loads(s.file.read_bytes())["ui"]["note"] == "Next entry"
        s.save()
    s.lease.close()

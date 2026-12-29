from concurrent.futures import CancelledError

import pytest
from test_followup import options
from test_project_save import edit, request
from test_rescue import u as u
from test_turn import window

from kerkizo import inspection, turns
from kerkizo.api import core
from kerkizo.editor import local
from kerkizo.editor.session import Session


@pytest.mark.parametrize("case", ["first", "clean", "unfinished"])
def test_cancel_ownership(u, case):
    if case != "first":
        s = window(u)
        if case == "unfinished":
            s.ui["note"] = "Original memo"
        s.save()
        raw = s.file.read_bytes()
        s.release()
    before = core("turn", u)

    def cancel(_):
        if turns.marker(u).exists():
            task.cancel()

    task = inspection.Inspection(cancel)
    with pytest.raises(CancelledError), inspection.tracking(task):
        window(u)
    assert core("turn", u) == before
    if case != "first":
        assert s.file.read_bytes() == raw
    if case == "unfinished":
        s = window(u)
        assert s.ui["note"] == "Original memo"
        s.discard(explicit=True)
        s.release()
    assert core("turn", u)["owner"] == "free"


def test_candidates(u):
    s = window(u)
    edit(s)
    assert not list(local.drafts())
    s.release()
    assert [p for p, _ in local.drafts()] == [s.file]
    s.file.unlink()
    assert [i["unit"] for _, i in local.drafts()] == [str(u)]
    s = window(u)
    assert not list(local.drafts())
    s.discard(explicit=True)
    s.release()
    assert not list(local.drafts())
    independent = Session(options(srt=[]))
    independent.ui["note"] = "Standalone"
    independent.save()
    assert not list(local.drafts())
    independent.release()
    assert [p for p, _ in local.drafts()] == [independent.file]


def test_legacy_blank_draft(u):
    qid = request(u)
    s = window(u)
    s.ui["reply_input"] = {qid + "/a": dict(choice=[None, None], memo="   ", head=None)}
    s.release()
    s = window(u)
    assert not s.unfinished()
    s.release()
    assert core("turn", u)["owner"] == "free"


@pytest.mark.parametrize(
    "outcome,field,radio",
    [
        ("confirm", "memo", "confirm"),
        ("hold", "memo", None),
        ("partial", "heard", "partial"),
    ],
)
def test_return_to_saved_only_clears_one_question(outcome, field, radio):
    from kerkizo.editor import replies

    a = dict(item_id="a", outcome=outcome, **{field: "Record"})
    review = dict(
        request=dict(request_id="q", items=[{"item_id": "a"}, {"item_id": "b"}]),
        head={"response": dict(response_id="old", answers=[a])},
    )
    ui = dict(note="Unsubmitted memo")
    replies.update(ui, review, "b", ["confirm", None], "")
    replies.update(ui, review, "a", [radio, None], "Temporary")
    assert len(ui["reply_input"]) == 2
    replies.update(ui, review, "a", [radio, None], "  Record  ")
    assert list(ui["reply_input"]) == ["q/b"]
    assert ui["note"] == "Unsubmitted memo"
    replies.update(ui, review, "a", [radio, None], "")
    assert ui["reply_input"]["q/a"]["memo"] == ""
    ui.update(
        answers={"q": {"a": dict(a, **{field: "New entry"})}}, answer_heads={"q": "old"}
    )
    replies.update(ui, review, "a", [radio, None], "New entry")
    assert list(ui["reply_input"]) == ["q/b"]
    replies.update(ui, review, "b", [None, None], " \t")
    assert not ui["reply_input"]


def test_comment_content_and_spacing(u):
    s = window(u)
    s.ui["note"] = " \t\n　"
    assert not s.unfinished() and not s.recovery()
    s.release()
    assert core("turn", u)["owner"] == "free"
    value = "\n  Review\n  Content\t "
    s = window(u)
    s.ui["note"] = value
    s.release()
    assert core("turn", u)["owner"] == "recovery"
    s = window(u)
    assert s.ui["note"] == value and s.unfinished()
    s.discard(explicit=True)
    s.release()


@pytest.mark.parametrize("case", ["first", "clean", "unfinished"])
@pytest.mark.parametrize("failure", ["read", "lock"])
def test_failed_open_keeps_prior_turn(u, case, failure):
    from contextlib import ExitStack
    from unittest.mock import patch

    from kerkizo import store
    from kerkizo.editor import session

    if case != "first":
        s = window(u)
        if case == "unfinished":
            s.ui["note"] = "Unsubmitted"
        s.save()
        s.release()
        raw = s.file.read_bytes()
    before = core("turn", u)
    with ExitStack() as stack:
        held = False

        def contend(_):
            nonlocal held
            if not held and turns.marker(u).exists():
                stack.enter_context(store.unit_lock(u))
                held = True

        if failure == "lock":
            stack.enter_context(inspection.tracking(inspection.Inspection(contend)))
        else:
            stack.enter_context(
                patch.object(session, "core", side_effect=BlockingIOError)
            )
        with pytest.raises(BlockingIOError):
            window(u)
        if failure == "lock":
            assert held and turns.marker(u).is_file()
    assert core("turn", u) == before
    assert turns.marker(u).exists() == (case == "unfinished")
    if case != "first":
        assert s.file.read_bytes() == raw
    s = window(u)
    if case == "unfinished":
        assert s.ui["note"] == "Unsubmitted"
        s.discard(explicit=True)
    s.release()
    assert core("turn", u)["owner"] == "free"


def test_opening_reservation_never_reaps_a_live_window(u, tmp_path, monkeypatch):
    turn = turns.EditorTurn(u, tmp_path)
    try:
        before = turns.marker(u).read_bytes()
        assert core("turn", u)["owner"] == "editor"
        path = u / "runs" / "not-ready.srt"
        with pytest.raises(ValueError, match="lock"), turns.new_file(path, turn):
            pytest.fail("the opening reservation must not authorize a write")
        assert not path.exists()
        for attempt in (
            lambda: core("begin", u),
            lambda: request(u),
            lambda: window(u),
        ):
            with pytest.raises(ValueError, match="lock"):
                attempt()
            assert turns.marker(u).read_bytes() == before
    finally:
        turn.detach()
    token = core("begin", u)["token"]
    monkeypatch.setenv("KERKIZO_TURN", token)
    assert core("finish", u)["owner"] == "free"


@pytest.mark.parametrize("changed", [False, True])
@pytest.mark.parametrize("memo", ["", " \t\n　"])
def test_empty_auto_target_after_handoff(u, changed, memo):
    from recovery import edit as patch

    from kerkizo.editor.targets import capture

    s = window(u)
    track = s.state["tracks"][0]
    target = capture("cue", track, track["cues"][:1], 0, s.base["revision_id"], s.limit)
    s.ui.update(anchor=target, auto_anchor=target["note_id"], note=memo)
    s.save()
    copy = s.preserve()
    before = copy.read_bytes()
    s.release()
    if changed:
        core("apply", u, patch(u, "Other cue"))
    else:
        core("notice", u, dict(title="Notice", body="Review"))
    s = window(u)
    assert not s.ui.get("note") and not s.ui.get("anchor") and not s.conflict
    assert (
        list(s.cache.glob("conflict-*.json")) == [copy] and copy.read_bytes() == before
    )
    s.release()


@pytest.mark.parametrize("case", ["legacy", "manual", "note", "other_input"])
def test_preserve_comment_target(u, case):
    from kerkizo.editor.targets import capture

    s = window(u)
    track = s.state["tracks"][0]
    target = capture("cue", track, track["cues"][:1], 0, s.base["revision_id"], s.limit)
    s.ui.update(anchor=target, note="  Comment\n" if case == "note" else "")
    if case != "legacy":
        s.ui["auto_anchor"] = "different" if case == "manual" else target["note_id"]
    if case == "other_input":
        s.ui["reply_input"] = {"q/a": {"memo": "Draft"}}
    s.save()
    s.release()
    t = window(u)
    assert t.ui["anchor"] == target and t.ui["note"] == s.ui["note"]
    assert t.ui.get("reply_input") == s.ui.get("reply_input")
    t.discard(explicit=True)
    t.release()

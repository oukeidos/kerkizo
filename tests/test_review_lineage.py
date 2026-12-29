"""A later edit to a reviewed cue or its descendants must reopen the decision."""

import pytest
from recovery import current, make, run
from test_brief import mark
from test_finalization import approve, require_blocked
from test_project_save import note, session
from test_result_changes import refs, report

from kerkizo.api import core
from kerkizo.formats import bounds, names, text
from kerkizo.production import intake


@pytest.fixture
def unit(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return make(tmp_path)


def submit(u, *, answer=False):
    if answer:
        first = core("open", u)["snapshot"]["tracks"][1]["cues"][0]
        item = dict(
            item_id="a",
            kind="translation",
            prompt="Check wording",
            cue_ids=[first["cue_id"]],
            window=first["display"],
        )
        qid = core("ask", u, [item])["request_id"]
        s = session(u)
        reply = dict(item_id="a", answer_id="reply", outcome="suggest", memo="Revise")
        s.ui.update(answers={qid: {"a": reply}}, answer_heads={qid: None})
    else:
        s = session(u)
        note(s)
    s.commit()


def split(u, index=0):
    s = session(u)
    cue = s.state["tracks"][1]["cues"][index]
    start, end = bounds(cue)
    s.edit(1, "split", [cue["cue_id"]], text(cue), (start + end) // 2, cut=1)
    return s.state


def change(u, index, *, reassess=False, state=None):
    """Record the review decision, optionally in the split patch itself."""
    if state is None:
        state = core("open", u)["snapshot"]
    cues = state["tracks"][1]["cues"]
    cues[index]["lines"][0]["text"] = "Reviewed"
    cues[index + 1]["lines"][0]["text"] = "Other cue"
    patch = core("diff", current(u), state)
    (ref,) = refs(u)
    evidence = ref
    if reassess:
        evidence = dict(
            kind="agent",
            locator=f"reassess/{ref['response_id']}/{ref['entry_id']}",
            sha256=ref["response_sha256"],
        )
    patch["issues"][0].update(certainty="confirmed", evidence=[evidence])
    core("apply", u, patch)
    assert not intake(u)["recheck"]
    mark(u)
    return ref["entry_id"]


def edit(u, index, actor):
    s = session(u)
    cue = s.state["tracks"][1]["cues"][index]
    s.edit(1, "edit", [cue["cue_id"]], "Later edit", *bounds(cue))
    if actor == "human":
        s.commit()
    else:
        core("apply", u, core("diff", current(u), s.state))
    latest = core("history", u)[0]
    assert latest["actor"]["type"] == actor
    return latest["patch_id"]


def check(u, key, latest, *, queue="comments"):
    # Reopen in a fresh CLI process after acknowledging the original review.
    hand = run("handoff", u)
    decision = core("open", u)["reviews"][0]["decisions"][key]
    result = intake(u)
    assert not result["brief"]["opinions"]
    assert hand[queue] == result["brief"]["handoff"][queue] == result["recheck"]
    todo = core("status", u, "--track", "ko")["unprocessed"]
    assert not core("status", u, "--track", "ja")["unprocessed"]
    if latest is None:
        assert decision["decision"] == "change" and "affected_by" not in decision
        assert not hand[queue] and not todo
        return
    assert decision["decision"] == "recheck" and decision["previous"] == "change"
    assert decision["affected_by"] == latest
    (item,) = hand[queue]
    assert item["entry_id"] == key and item["recheck"]
    (pending,) = todo
    assert pending["recheck"] and key in (
        pending["entry"].get("note_id"),
        pending["entry"].get("answer_id"),
    )


@pytest.mark.parametrize("actor", ["human", "agent"])
def test_original_cue(unit, actor):
    submit(unit)
    key = change(unit, 0)
    check(unit, key, edit(unit, 0, actor))


@pytest.mark.parametrize("actor", ["human", "agent"])
def test_child_after_reassessment(unit, actor):
    submit(unit)
    core("apply", unit, core("diff", current(unit), split(unit)))
    key = change(unit, 1, reassess=True)
    check(unit, key, edit(unit, 1, actor))
    result = report(unit, core("comments", unit)[0])
    assert [e["after"]["text"] for e in result["related"]] == ["Reviewed"]
    approve(unit, "ko")
    require_blocked(unit, "ko", "unprocessed")


def test_unrelated_cue_in_same_decision_patch(unit):
    submit(unit)
    core("apply", unit, core("diff", current(unit), split(unit)))
    key = change(unit, 1, reassess=True)
    edit(unit, 2, "human")
    check(unit, key, None)


def test_merged_cue(unit):
    submit(unit)
    s = session(unit)
    s.edit(1, "merge", names(s.state["tracks"][1]["cues"])[:2], "Morning and noon")
    core("apply", unit, core("diff", current(unit), s.state))
    key = change(unit, 0, reassess=True)
    check(unit, key, edit(unit, 0, "agent"))


def test_split_in_decision_patch(unit):
    submit(unit)
    key = change(unit, 1, state=split(unit))
    check(unit, key, edit(unit, 1, "human"))


def test_answer_before_split(unit):
    submit(unit, answer=True)
    core("apply", unit, core("diff", current(unit), split(unit)))
    key = change(unit, 1, reassess=True)
    check(unit, key, edit(unit, 1, "agent"), queue="answers")


def test_reassessment_without_split(unit):
    submit(unit)
    edit(unit, 2, "agent")
    key = change(unit, 0, reassess=True)
    check(unit, key, edit(unit, 0, "agent"))


def test_latest_child_edit_after_split_reopened_decision(unit):
    submit(unit)
    key = change(unit, 0)
    patch = core("diff", current(unit), split(unit))
    core("apply", unit, patch)
    check(unit, key, patch["patch_id"])
    check(unit, key, edit(unit, 1, "agent"))

    # A newer unrelated edit must not hide the edit to the grandchild.
    core("apply", unit, core("diff", current(unit), split(unit, 1)))
    latest = edit(unit, 2, "human")
    edit(unit, 3, "agent")
    check(unit, key, latest)

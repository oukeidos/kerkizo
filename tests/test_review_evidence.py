"""Historic review evidence, explicit reassessment and scoped holds."""

import pytest
from recovery import current, make, run
from test_finalization import approve, require_blocked
from test_presentation import install
from test_project_save import note, session
from test_result_changes import report
from test_review_lineage import change, edit, split, submit
from test_rounds import judge

from kerkizo.api import core


@pytest.fixture
def unit(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return make(tmp_path)


def test_missing_reassessment_cannot_clear_recheck(unit, monkeypatch):
    submit(unit)
    core("apply", unit, core("diff", current(unit), split(unit)))
    change(unit, 1, reassess=True)
    edit(unit, 1, "human")
    approve(unit, "ko")
    require_blocked(unit, "ko", "unprocessed")
    path = next((unit / "reviews").glob("*/responses/*.json"))
    raw = path.read_bytes()
    for full in ("", "1"):
        monkeypatch.setenv("KERKIZO_FULL_VERIFY", full)
        path.unlink()
        for op in ("open", "handoff", "status"):
            with pytest.raises(
                ValueError, match="missing or modified historical response"
            ):
                core(op, unit)
        require_blocked(unit, "ko", "missing or modified historical response")
        path.write_bytes(raw + b" ")
        require_blocked(unit, "ko", "missing or modified historical response")
        path.write_bytes(raw)
        require_blocked(unit, "ko", "unprocessed")
        assert core("handoff", unit)["comments"][0]["recheck"]


def test_corrected_answer_retains_original_hold_scope(unit):
    approve(unit, "ko")
    submit(unit, answer=True)
    judge(unit, "defer")
    assert not core("status", unit, "--track", "ja")["deferred"]
    s = session(unit)
    (row,) = s.reviews
    qid = row["request"]["request_id"]
    previous = row["head"]["response"]
    reply = dict(previous["answers"][0], answer_id="updated", memo="New wording")
    s.ui.update(
        answers={qid: {"a": reply}}, answer_heads={qid: previous["response_id"]}
    )
    assert s.commit()
    assert core("final", unit, "ja")
    report = core("status", unit, "--track", "ko")
    assert len(report["deferred"]) == 1
    assert report["unprocessed"][0]["entry"] == reply
    require_blocked(unit, "ko", "deferred")


def test_reassessed_format_hold_survives_correction(unit):
    approve(unit, "ko")
    install(unit)
    s = session(unit)
    note(s)
    s.notes[0]["output_format"] = "ass"
    s.commit()
    # Move to a new revision before deferring the ASS-only comment.
    edit(unit, 2, "agent")
    approve(unit, "ko")
    data = core("open", unit)
    head = data["reviews"][0]["head"]
    response = head["response"]
    rid = response["response_id"]
    key = response["notes"][0]["note_id"]
    issue = dict(
        issue_id="hold",
        decision="defer",
        reason="Check placement",
        certainty="confirmed",
        evidence=[
            dict(kind="agent", locator=f"reassess/{rid}/{key}", sha256=head["sha256"])
        ],
    )
    spec = dict(base=data["base"], issues=[issue])
    core("apply", unit, core("decide", current(unit), spec))
    response.update(response_id="corrected", supersedes=rid)
    response["notes"][0]["memo"] = "Check the upper corner"
    core("correct", unit, response)
    profile = ("--profile", "main", "--format")
    ass = core("status", unit, *profile, "ass")
    assert ass["deferred"] and ass["unprocessed"]
    assert not any(core("status", unit, *profile, "srt").values())
    assert core("final", unit, *profile, "srt")


@pytest.mark.parametrize("action", ["keep", "replace"])
def test_inspect_reassess_and_publish(unit, action):
    submit(unit)
    change(unit, 0)
    edit(unit, 0, "human")
    data = run("produce", unit, dict(operation="inspect"))
    assert data["recheck"][0]["requires_reassessment"]
    (ref,) = data["opinion_refs"]
    key = core("open", unit)["snapshot"]["tracks"][1]["cues"][0]["cue_id"]
    item = dict(action=action, cue_id=key, reason="Compared both cuts", opinion=ref)
    if action == "replace":
        item["text"] = "Updated"
    spec = dict(
        operation="edit",
        base=data["base"],
        run="revision",
        args=dict(track="ko", actions=[item]),
    )
    with pytest.raises(ValueError, match="reassess=true"):
        core("produce", unit, spec)
    item["reassess"] = 1
    with pytest.raises(ValueError, match="reassess=true"):
        core("produce", unit, spec)
    item["reassess"] = True
    plan = run("produce", unit, spec)
    assert (
        dict(
            kind="agent",
            locator=f"reassess/{ref['response_id']}/{ref['entry_id']}",
            sha256=ref["response_sha256"],
        )
        in plan["patch"]["issues"][0]["evidence"]
    )
    publish = dict(
        operation="publish", run=spec["run"], approved_sha256=plan["plan_sha256"]
    )
    run("produce", unit, publish)
    assert not core("status", unit)["unprocessed"]
    if action == "replace":
        row = core("comments", unit)[0]
        assert report(unit, row)["effect"]["entry"] == ref
    spec.update(base=core("open", unit)["base"], run="duplicate")
    with pytest.raises(ValueError, match="stale opinion"):
        core("produce", unit, spec)
    assert core("turn", unit)["owner"] == "free"


def test_inspect_fresh_answer_and_stale_plan(unit):
    submit(unit, answer=True)
    inspect = dict(operation="inspect")
    fresh = core("produce", unit, inspect)
    assert not fresh["opinions"][0]["requires_reassessment"]
    direct = dict(
        action="keep",
        cue_id=fresh["opinions"][0]["question"]["cue_ids"][0],
        reason="Already current",
        opinion=fresh["opinion_refs"][0],
        reassess=True,
    )
    with pytest.raises(ValueError, match="requires an earlier opinion"):
        core(
            "produce",
            unit,
            dict(
                operation="edit",
                base=fresh["base"],
                run="current",
                args=dict(track="ko", actions=[direct]),
            ),
        )
    core("apply", unit, core("diff", current(unit), split(unit)))
    data = core("produce", unit, inspect)
    assert data["opinions"][0]["requires_reassessment"]
    key = core("open", unit)["snapshot"]["tracks"][1]["cues"][1]["cue_id"]
    item = dict(
        action="keep",
        cue_id=key,
        reason="Compared split cue",
        opinion=data["opinion_refs"][0],
        reassess=True,
    )
    spec = dict(
        operation="edit",
        run="split",
        base=data["base"],
        args=dict(track="ko", actions=[item]),
    )
    plan = core("produce", unit, spec)
    previous = core("open", unit)["reviews"][0]["head"]["response"]
    previous["answers"][0]["memo"] = "Correction"
    previous.update(supersedes=previous["response_id"], response_id="corrected")
    core("correct", unit, previous)
    publish = dict(
        operation="publish", run="split", approved_sha256=plan["plan_sha256"]
    )
    with pytest.raises(ValueError, match="stale review"):
        core("produce", unit, publish)
    with pytest.raises(ValueError, match="stale opinion"):
        core("produce", unit, dict(spec, run="stale"))
    assert core("open", unit)["base"] == data["base"]


def test_hold_uses_the_original_target_after_retargeting(unit):
    approve(unit, "ko")
    submit(unit)
    judge(unit, "defer")
    data = core("open", unit)
    original = data["reviews"][0]["head"]["response"]
    original.update(supersedes=original["response_id"], response_id="on-source")
    source = data["snapshot"]["tracks"][0]["cues"][0]
    original["notes"][0].update(check_tracks=["ja"], cue_ids=[source["cue_id"]])
    core("correct", unit, original)
    # The corrected comment affects the transcript, while the previous hold
    # remains confined to the translation it originally cited.
    ja = core("status", unit, "--track", "ja")
    assert ja["unprocessed"] and not ja["deferred"]
    assert core("status", unit, "--track", "ko")["deferred"]

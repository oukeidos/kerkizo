import hashlib
import json
import tempfile
from pathlib import Path

from recovery import current, edit, make, run

with tempfile.TemporaryDirectory() as tmp:
    u = make(Path(tmp))
    p = edit(u, "낮입니다")
    stale = edit(u, "old")
    run("apply", u, p)
    run("apply", u, stale, fail=2)
    run("apply", u, dict(p, next_revision_id="fork"), fail=2)
    f = current(u)
    s = json.loads(f.read_bytes())
    report = run("compare", f, "ko", u / "inputs/ko.srt")
    assert report["unchanged"] == 2 and len(report["unresolved"]) == 1
    assert report == run("compare", f, "ko", u / "inputs/ko.srt")
    assert len(run("history", u)) == 1
    q = run("ask", u, [])
    folder = u / "reviews" / q["request_id"]
    r = dict(
        schema="subwork.response.v3",
        identity=s["identity"],
        request_id=q["request_id"],
        request_sha256=hashlib.sha256(
            (folder / "request.json").read_bytes()
        ).hexdigest(),
        response_id="first",
        answers=[],
        notes=[
            dict(
                note_id="note",
                category="scope/gap",
                at_ms=4000,
                memo="check gap",
                cue_ids=[],
            )
        ],
        status="submitted",
    )
    run("draft", u, dict(r, status="draft"))
    run("submit", u, r)
    run("submit", u, r, fail=2)
    head = run("status", u)["unprocessed"][0]

    def decide(h, decision="keep"):
        e = dict(
            kind="review",
            response_id=h["response_id"],
            entry_id="note",
            response_sha256=h["sha256"],
        )
        return run(
            "decide",
            current(u),
            dict(
                base=run("open", u)["base"],
                issues=[
                    dict(
                        issue_id="case",
                        decision=decision,
                        evidence=[e],
                        reason="synthetic gap checked",
                        certainty="confirmed",
                    )
                ],
            ),
        )

    assert run("comments", u)[0]["decision"] == "pending"
    outdated = decide(head)
    r2 = dict(r, response_id="second", supersedes="first")
    run("submit", u, r2)
    run("submit", u, dict(r2, response_id="third"), fail=2)
    run("apply", u, outdated, fail=2)
    h = run("status", u)["unprocessed"][0]
    run("apply", u, decide(h, "defer"))
    state = run("status", u)
    assert state["deferred"] and not state["unprocessed"]
    run("submit", u, dict(r2, response_id="stale", supersedes="second"), fail=2)
    notes = run("comments", u)
    assert (
        notes[0]["decision"] == "defer"
        and not notes[0]["superseded"]
        and notes[1]["superseded"]
    )
    close = run(
        "decide",
        current(u),
        dict(
            base=run("open", u)["base"],
            issues=[
                dict(
                    issue_id="case",
                    decision="keep",
                    certainty="confirmed",
                    reason="replayed silence",
                    evidence=[dict(kind="agent", locator="test")],
                )
            ],
            close=[dict(origin=state["deferred"][0], issue_id="case")],
        ),
    )
    run("apply", u, close)
    assert not run("status", u)["deferred"]
    assert run("comments", u)[0]["decision"] == "resolved"
    key = s["tracks"][1]["cues"][1]["cue_id"]
    assert run("trace", u, key)["events"][0]["patch_id"] == p["patch_id"]
    print(
        "stale, collision, repeat comparison, draft, supersession, branch, defer, close and trace OK"
    )
    correction = dict(r2, response_id="later", supersedes="second")
    correction["notes"][0]["memo"] = "reassess at current revision"
    run("correct", u, correction)
    (late,) = run("status", u)["unprocessed"]
    assert late["response_id"] == "later"
    reject = decide(late)
    run("apply", u, reject, fail=2)
    issue = reject["issues"][0]
    issue.update(
        reason="new independent check at current base",
        evidence=[
            dict(kind="agent", locator="reassess/later/note", sha256=late["sha256"])
        ],
    )
    run("apply", u, reject)
    assert not run("status", u)["unprocessed"]
    history = run("comments", u)
    assert (
        len(history) == 3
        and history[0]["decision"] == "keep"
        and history[0]["reason"] == "new independent check at current base"
    )
    old = folder / "responses/second.json"
    old.write_bytes(old.read_bytes() + b" ")
    run("status", u, fail=2)
    print("archived correction, reassessment and historical hash OK")

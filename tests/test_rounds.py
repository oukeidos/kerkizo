"""Repeated human and agent turns on a synthetic unit."""

import pytest
from recovery import current, make

from kerkizo.api import core


@pytest.fixture
def unit(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return make(tmp_path)


def ask(u):
    core(
        "ask",
        u,
        [
            dict(
                item_id=k,
                kind="translation",
                prompt=k,
                cue_ids=[],
                window=dict(start_ms=0, end_ms=800),
            )
            for k in ("a", "b")
        ],
    )
    return core("open", u)["reviews"][0]


def reply(u, row, rid, answers, prev=None):
    q = row["request"]
    obj = dict(
        schema="subwork.response.v3",
        identity=q["identity"],
        request_id=q["request_id"],
        request_sha256=row["sha256"],
        response_id=rid,
        status="submitted",
        answers=[
            dict(item_id=k, answer_id=rid + k, outcome="suggest", memo=v)
            for k, v in answers.items()
        ],
        notes=[],
    )
    if len(answers) == 1:
        obj["unanswered_ids"] = ["b"]
    if prev:
        obj["supersedes"] = prev
    return core("correct" if prev else "submit", u, obj)


def judge(u, choice="keep"):
    entry = next(x for x in core("status", u)["unprocessed"] if "entry" in x)
    target = entry["entry"]
    ev = dict(
        kind="review",
        response_id=entry["response_id"],
        entry_id=target.get("answer_id", target.get("note_id")),
        response_sha256=entry["sha256"],
    )
    p = core(
        "decide",
        current(u),
        dict(
            base=core("open", u)["base"],
            issues=[
                dict(
                    issue_id="i",
                    decision=choice,
                    reason="Sample decision",
                    certainty="confirmed",
                    evidence=[ev],
                )
            ],
        ),
    )
    return core("apply", u, p)


def test_incremental(unit):
    row = ask(unit)
    reply(unit, row, "r1", dict(a="First reply"))
    judge(unit)
    reply(unit, row, "r2", dict(a="First reply", b="Second reply"), "r1")

    def todo():
        return [x["item_id"] for x in core("handoff", unit)["answers"]]

    assert todo() == ["b"]
    reply(unit, row, "r3", dict(a="Correction", b="Second reply"), "r2")
    assert todo() == ["a", "b"]
    reply(unit, row, "r4", dict(a="First reply", b="Second reply"), "r3")
    assert todo() == ["a", "b"]


def human(u, word="아침이야"):
    from types import SimpleNamespace

    from kerkizo.editor.session import Session

    s = Session(SimpleNamespace(unit=u, media=None, audio=0))
    key = s.state["tracks"][1]["cues"][0]["cue_id"]
    s.edit(1, "edit", [key], word, 0, 900)
    s.commit()
    return key


def test_actor(unit):
    from recovery import edit

    from kerkizo.edit import actor_of

    human(unit)
    p = core("history", unit)[0]
    assert p["actor"] == dict(type="human", source="editor")
    p.pop("actor")
    assert actor_of(p)["type"] == "unknown"
    agent = edit(unit, "대낮")
    assert agent["actor"] == dict(type="agent", source="cli")
    assert agent["issues"][0]["evidence"][0]["kind"] == "agent"
    core("apply", unit, agent)
    assert core("handoff", unit)["latest_patch"]["actor"] == agent["actor"]
    assert core("reverse", unit)["operation"] == "reverse"


def test_checkpoint(unit):
    row = ask(unit)
    human(unit)
    human(unit, "새 아침")
    report = core("changes", unit, "--actor", "human", "--track", "ko")
    assert report["counts"] == {"timing": 1, "text": 2}
    assert report["patches"][0]["events"][0]["before"]["text"] == "아침"
    assert not core("changes", unit, "--actor", "agent")["patches"]
    assert len(core("changes", unit, "--summary")["patches"]) == 2
    with pytest.raises(ValueError):
        core("acknowledge", unit, "--through", "r0")
    with pytest.raises(ValueError):
        core("changes", unit, "--since", "unknown")
    rid = report["base"]["revision_id"]
    core("acknowledge", unit, "--through", rid, "--name", "First review")
    assert not core("changes", unit)["patches"]
    assert len(core("changes", unit, "--since", "r0")["patches"]) == 2
    assert row["head"] is None


def test_same_revision_response(unit):
    row = ask(unit)
    first = core("handoff", unit)
    reply(unit, row, "r1", dict(a="First reply"))
    with pytest.raises(ValueError):
        core(
            "acknowledge",
            unit,
            "--through",
            "r0",
            "--token",
            first["checkpoint"]["token"],
        )
    h = core("handoff", unit)
    assert h["checkpoint"]["new_responses"]
    core("acknowledge", unit, "--through", "r0", "--token", h["checkpoint"]["token"])
    reply(unit, row, "r2", dict(a="First reply", b="Next reply"), "r1")
    assert core("handoff", unit)["checkpoint"]["new_responses"]
    assert len(core("status", unit)["unprocessed"]) == 2


def test_state_and_withdrawal(unit):
    row = ask(unit)
    qid = row["request"]["request_id"]
    reply(unit, row, "r1", dict(a="Suggestion"))
    with pytest.raises(ValueError):
        core("withdraw", unit, qid, "a", "Answered")
    core("withdraw", unit, qid, "b", "Already checked")
    with pytest.raises(ValueError):
        reply(unit, row, "r2", dict(a="Suggestion", b="Reply"), "r1")
    judge(unit)
    assert not core("status", unit)["unprocessed"]
    human(unit)
    assert core("status", unit)["unprocessed"][0]["recheck"]
    assert core("open", unit)["reviews"][0]["decisions"]["r1a"]["decision"] == "recheck"


def change_first(u, word=None, end=None):
    target = core("open", u)["snapshot"]
    cue = target["tracks"][1]["cues"][0]
    if word:
        cue["lines"][0]["text"] = word
    if end:
        cue["display"]["end_ms"] = end
    return core("diff", current(u), target)


def test_protection(unit):
    from types import SimpleNamespace

    from kerkizo.editor.session import Session

    args = SimpleNamespace(unit=unit, media=None, audio=0)
    s = Session(args)
    key = s.state["tracks"][1]["cues"][0]["cue_id"]
    s.set_lock(key, "text", True)
    assert s.dirty()
    s.commit()
    assert core("handoff", unit)["locks"] == {key: ["text"]}
    assert core("changes", unit, "--track", "ko")["patches"][-1]["protection"] == [
        dict(cue_id=key, fields=["text"])
    ]
    assert not core("changes", unit, "--track", "ja")["patches"]
    p = change_first(unit, word="수정")
    for cmd in ["preview", "apply"]:
        with pytest.raises(ValueError, match="[Ll]ocked"):
            core(cmd, unit, p)
    with pytest.raises(ValueError, match="[Ll]ocked"):
        s.edit(1, "delete", [key])
    core("apply", unit, change_first(unit, end=880))
    s = Session(args)
    s.set_lock(key, "text", False)
    s.set_lock(key, "timing", True)
    s.commit()
    core("apply", unit, change_first(unit, word="Body"))
    with pytest.raises(ValueError, match="[Ll]ocked"):
        core("apply", unit, change_first(unit, end=985))


def test_manual_conflict(unit):
    key = human(unit)
    p = change_first(unit, "Replace")
    with pytest.raises(ValueError, match="manual edit"):
        core("apply", unit, p)
    question = core("ask", unit, "--conflicts", p)
    assert question["items"][0]["cue_ids"] == [key]
    assert "Replace" in question["items"][0]["context"]
    p["actor"] = dict(type="human", source="editor")
    with pytest.raises(ValueError, match="editor"):
        core("apply", unit, p)
    p["actor"] = dict(type="agent", source="cli")
    p["issues"][0].update(
        reason="Explicit evidence",
        certainty="confirmed",
        evidence=[dict(kind="agent", locator="audio/check")],
    )
    core("preview", unit, p)


def test_three_turns(unit):
    """Exercise real editor storage, not a handcrafted human patch, with installed CLI."""
    from types import SimpleNamespace

    from recovery import run

    from kerkizo.editor.session import Session
    from kerkizo.editor.targets import capture
    from kerkizo.formats import text

    args = SimpleNamespace(unit=unit, media=None, audio=0)
    row = ask(unit)
    qid = row["request"]["request_id"]
    s = Session(args)

    def record(s, key, memo):
        r = next(r for r in s.reviews if r["request"]["request_id"] == qid)
        h = r["head"]
        answers = {a["item_id"]: a for a in h["response"]["answers"]} if h else {}
        answers[key] = dict(
            item_id=key, answer_id="answer" + key, outcome="suggest", memo=memo
        )
        s.ui.update(
            answers={qid: answers},
            answer_heads={qid: h["response"]["response_id"] if h else None},
        )
        s.save()
        assert s.commit()

    def mark():
        report = run("handoff", unit)
        run(
            "acknowledge",
            unit,
            "--through",
            report["base"]["revision_id"],
            "--token",
            report["checkpoint"]["token"],
        )

    record(s, "a", "아침")
    judge(unit)
    mark()
    # Same question batch, new answer, distinct manual edit and new comment.
    s = Session(args)
    track = s.state["tracks"][1]
    key = track["cues"][1]["cue_id"]
    s.edit(1, "edit", [key], "한낮", 1050, 1950)
    s.set_lock(key, "text", True)
    s.notes.append(
        dict(
            capture("gap", track, [], 4100, s.base["revision_id"], s.limit),
            memo="Margin",
        )
    )
    record(s, "b", "Second answer")
    h = run("handoff", unit)
    assert [a["item_id"] for a in h["answers"]] == ["b"]
    assert len(h["comments"]) == 1 and h["locks"][key] == ["text"]
    assert not h["comments"][0]["recheck"] and not h["answers"][0]["recheck"]
    diff = run("changes", unit, "--actor", "human")
    assert diff["counts"] == {"text": 1, "timing": 1}
    assert diff["patches"][0]["events"][0]["after"]["text"] == "한낮"
    mark()

    def resolve():
        report = run("open", unit)
        evidence = []
        for delta in run("status", unit)["unprocessed"]:
            entry = delta["entry"]
            k = entry.get("answer_id", entry.get("note_id"))
            if delta["base"] == report["base"]:
                evidence.append(
                    dict(
                        kind="review",
                        entry_id=k,
                        response_id=delta["response_id"],
                        response_sha256=delta["sha256"],
                    )
                )
            else:
                evidence.append(
                    dict(
                        kind="agent",
                        locator=f"reassess/{delta['response_id']}/{k}",
                        sha256=delta["sha256"],
                    )
                )
        patch = run(
            "decide",
            current(unit),
            dict(
                base=report["base"],
                issues=[
                    dict(
                        issue_id="check",
                        reason="Recheck sample source and timing",
                        decision="keep",
                        certainty="confirmed",
                        evidence=evidence,
                    )
                ],
            ),
        )
        run("preview", unit, patch)
        run("apply", unit, patch)

    resolve()
    assert not run("status", unit)["unprocessed"]
    s = Session(args)
    assert s.submitted_notes[0]["decision"] == "keep"
    assert s.locks[key] == ["text"]
    key0 = s.state["tracks"][1]["cues"][0]["cue_id"]
    s.edit(1, "edit", [key0], "아침", 0, 850)
    assert s.commit()
    reopened = run("handoff", unit)["answers"]
    assert len(reopened) == 2 and all(x["recheck"] for x in reopened)
    todo = run("status", unit)["unprocessed"]
    assert {x["entry"]["item_id"] for x in todo} == {"a", "b"} and all(
        x["recheck"] for x in todo
    )
    resolve()
    assert not run("status", unit)["unprocessed"]
    mark()
    s = Session(args)
    assert text(s.state["tracks"][1]["cues"][1]) == "한낮"
    assert not run("changes", unit)["patches"]


def test_views_survive_agent_save(unit):
    from types import SimpleNamespace

    from kerkizo.editor.session import Session

    args = SimpleNamespace(unit=unit, media=None, audio=0)
    s = Session(args)
    prefs = dict(
        pinned=["a"],
        seen_results={"b": "id"},
        archived=["c"],
        note_state_filter=2,
        mail_filter=3,
        read_notices=["d"],
        marker_visibility={"notes": False},
        bookmarks=[500],
    )
    s.ui.update(**prefs, selection=["outdated"])
    s.save()
    core("apply", unit, change_first(unit, "바뀐 글"))
    s = Session(args)
    assert not s.conflict and s.ui == prefs
    s.ui["note"] = "Draft"
    s.save()
    core("apply", unit, change_first(unit, "Another edit"))
    s = Session(args)
    assert "Draft" in s.conflict.read_text() and s.ui == prefs


def test_poll_sees_external_replacement(unit):
    import os

    from kerkizo.store import inventory as fingerprint

    note = core("notice", unit, dict(title="Title", body="a"))
    path = unit / "state/notices" / (note["notice_id"] + ".json")
    before = fingerprint(unit)
    st = path.stat()
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(path.read_bytes().replace(b'"body": "a"', b'"body": "b"'))
    assert tmp.stat().st_size == st.st_size
    os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
    tmp.replace(path)
    assert before != fingerprint(unit)
    assert core("notices", unit)[0]["message"]["body"] == "b"


def test_review_cache_rechecks_bytes_and_targets(unit, monkeypatch):
    from kerkizo import store
    from kerkizo.formats import encode, parse

    row = ask(unit)
    reply(unit, row, "r1", {"a": "First answer"})
    qid = row["request"]["request_id"]
    path = unit / "reviews" / qid / "responses" / "r1.json"
    raw = path.read_bytes()
    standard = core("open", unit)
    copy = core("open", unit)
    copy["reviews"][0]["head"]["response"]["answers"].clear()
    assert core("open", unit) == standard
    for key, value in [
        ("extra", True),
        ("unanswered_ids", ["a"]),
        ("request_sha256", "0" * 64),
    ]:
        path.write_bytes(encode(dict(parse(raw), **{key: value})))
        for _ in range(2):
            with pytest.raises(ValueError):
                core("open", unit)
    path.write_bytes(raw)
    assert core("open", unit) == standard
    monkeypatch.setenv("KERKIZO_FULL_VERIFY", "1")
    hits = store._review_schema.cache_info()
    assert core("open", unit) == standard
    assert store._review_schema.cache_info() == hits

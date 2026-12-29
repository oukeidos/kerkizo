"""Authored synthetic production workflows. Inputs, edits and outputs stay separate."""

import json

import pytest
from alignment_cases import timed
from recovery import current, run
from test_finalization import require_blocked
from test_multilingual import check_export
from test_project_save import session
from test_registration import transcript
from test_rounds import judge

from kerkizo.api import core
from kerkizo.editor.targets import capture
from kerkizo.formats import bounds, text, tracks


@pytest.fixture
def u(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return transcript(tmp_path)


def cue(u, tid, word, start):
    (row,) = [
        c
        for c in tracks(core("open", u)["snapshot"])[tid]["cues"]
        if bounds(c)[0] == start and text(c) == word
    ]
    return row["cue_id"]


def adopt(u, dst, src, a, b, **extra):
    spec = dict(
        base=core("open", u)["base"],
        target=dst,
        source=src,
        target_ids=[a],
        source_ids=[b],
        fields=["text"],
        reason="Replay sample interval",
    )
    spec.update(extra)
    p = core("adopt", u, spec)
    core("apply", u, p)
    ev = core("history", u)[0]["issues"][0]["evidence"][0]
    assert json.loads(ev["locator"].removeprefix("adopt/v1/")) == spec


def test_transcripts(u):
    for t in [
        timed("split", "ja", [(0, 500, "朝"), (500, 1000, "だ"), (2000, 3000, "夜")]),
        timed("alt", "ja", [(0, 1000, "今朝"), (1000, 3000, "昼と夜")]),
    ]:
        core("add-track", u, t)
    for k, expected in [
        ("unmatched", [(1000, 1, 0)]),
        ("structure", [(0, 1, 2), (1000, 1, 0)]),
    ]:
        rows = run("compare-tracks", u, "ja", "split", "--kind", k)["items"]
        assert [
            (r["start_ms"], len(r["left"]), len(r["right"])) for r in rows
        ] == expected
    adopt(u, "ja", "alt", cue(u, "ja", "朝", 0), cue(u, "alt", "今朝", 0))
    s = session(u)
    s.edit(0, "edit", [cue(u, "ja", "昼", 1000)], "お昼", 1000, 2000)
    track = s.state["tracks"][0]
    n = capture("cue", track, track["cues"][-1:], 2000, s.base["revision_id"], s.limit)
    s.notes.append(dict(n, memo="夜 Check"))
    s.commit()
    judge(u, "defer")
    require_blocked(u, "ja", "deferred")
    snap = run("open", u)
    (held,) = snap["snapshot"]["deferred"]
    issue = dict(
        issue_id="done",
        decision="keep",
        reason="Confirmed night",
        certainty="confirmed",
        evidence=[dict(kind="agent", locator="synthetic/night")],
    )
    spec = dict(
        base=snap["base"], issues=[issue], close=[dict(origin=held, issue_id="done")]
    )
    core("apply", u, core("decide", current(u), spec))
    assert [text(c) for c in session(u).base["tracks"][0]["cues"]] == [
        "今朝",
        "お昼",
        "夜",
    ]
    check_export(u, "ja", {})


def test_korean(u):
    from test_finalization import approve, edit_source, register

    register(u, "ko")
    for tid, phrases in (
        ("a", ["새벽", "낮", "밤"]),
        ("b", ["이른", "한낮", "깊은"]),
        ("c", ["아침이야", "정오", "한밤"]),
    ):
        core(
            "add-track",
            u,
            timed(
                tid,
                "ko",
                [(i * 1000, i * 1000 + 1000, v) for i, v in enumerate(phrases)],
            ),
        )
    first = cue(u, "ko", "아침", 0)
    adopt(u, "ko", "a", first, cue(u, "a", "새벽", 0))
    adopt(u, "ko", "b", cue(u, "ko", "낮", 1000), cue(u, "b", "한낮", 1000))
    other = cue(u, "c", "아침이야", 0)
    adopt(
        u,
        "ko",
        "c",
        first,
        other,
        fields=["fragments"],
        pieces=[
            dict(cue_id=first, start=0, end=2, quote="새벽"),
            dict(cue_id=other, start=2, end=4, quote="이야"),
        ],
    )
    approve(u, "ko")
    files = {}
    original = check_export(u, "ko", files)
    patch = core("open", u)["snapshot"]
    tracks(patch)["a"]["cues"][0]["lines"][0]["text"] = "아침"
    core("apply", u, core("diff", current(u), patch))
    assert check_export(u, "ko", files) == original
    assert cue(u, "ko", "새벽이야", 0) == first
    edit_source(u)
    (row,) = core("status", u, "--track", "ko")["pending"]
    assert row["cue_id"] == first and "source_changed" in row["flags"]
    require_blocked(u, "ko", "pending")
    approve(u, "ko")
    assert check_export(u, "ko", files) == original


def test_division(u):
    from test_proposals import inspect_offer, plan, propose, split_proposal

    jobs = [
        propose(u, "明朝"),
        propose(u, None, when=980),
        split_proposal(u),
        propose(u, "午後", 1),
    ]
    assert all(j["base"] == jobs[0]["base"] for j in jobs)
    s = session(u)
    s.edit(0, "edit", [cue(u, "ja", "朝", 0)], "今朝", 0, 1000)
    s.commit()
    expected = ["human", "clean", "lineage_conflict", "clean"]
    assert [inspect_offer(u, j)[0]["status"] for j in jobs] == expected
    for j, k in zip(jobs, expected, strict=True):
        if k != "clean":
            with pytest.raises(ValueError):
                plan(u, j)
        core("apply", u, plan(u, j, "accept" if k == "clean" else "hold"))
    snap = session(u).base
    assert [(bounds(c), text(c)) for c in snap["tracks"][0]["cues"]] == [
        ((0, 980), "今朝"),
        ((1000, 2000), "午後"),
        ((2000, 3000), "夜"),
    ]
    assert sorted(x["state"] for x in core("handoff", u, "--brief")["proposals"]) == [
        "accept",
        "accept",
        "hold",
        "hold",
    ]


def test_revision(u):
    from kerkizo.formats import sha

    files = {}
    first = check_export(u, "ja", files)
    original = next(iter(files))
    x = core("open", u)["snapshot"]
    a, b, _ = x["tracks"][0]["cues"]
    a["lines"][0]["text"] = "今朝"
    b["lines"][0]["text"] = "昼間"
    core("apply", u, core("diff", current(u), x))
    core(
        "add-track",
        u,
        "--id",
        "published",
        "--language",
        "ja",
        "--role",
        "reference",
        "--srt",
        original,
    )
    assert core("compare-tracks", u, "ja", "published")["total"] == 2
    adopt(u, "ja", "published", cue(u, "ja", "今朝", 0), cue(u, "published", "朝", 0))
    core("track-state", u, "published", "archive")
    assert check_export(u, "ja", files) != first
    assert sha(original.read_bytes()) == first
    assert [text(c) for c in session(u).base["tracks"][0]["cues"]] == [
        "朝",
        "昼間",
        "夜",
    ]
    ev = run("history", u)[1]["issues"][0]["evidence"][0]
    assert ev["sha256"] == first and "published" in ev["locator"]


def test_compose(u, tmp_path):
    from pathlib import Path

    from kerkizo.formats import import_srt, sha

    specs = []
    originals = {}
    for tid, kind, words in [
        ("ja", "speech", None),
        ("song", "lyrics", "歌"),
        ("screen", "signs", "看板"),
    ]:
        if words:
            t = timed(tid, "ja", [(1000, 2000, words)], "other")
            core("add-track", u, dict(t, content=kind))
        result = core("final", u, tid)
        path = Path(result["file"])
        originals[path] = path.read_bytes()
        specs.append(
            dict(
                track_id=tid,
                revision_id=core("open", u)["base"]["revision_id"],
                sha256=result["sha256"],
            )
        )
    out = tmp_path / "out.srt"
    manifest = dict(tracks=specs)
    with pytest.raises(ValueError, match="overlap"):
        core("compose", u, manifest, out)
    assert not out.exists()
    manifest["overlap"] = "keep"
    report = run("compose", u, manifest, out)
    assert report["overlaps"] == 2 and report["cues"] == 5
    assert report["sha256"] == sha(out.read_bytes())
    rows = import_srt(out.read_bytes(), "done", "ja", "other")["cues"]
    assert [text(c) for c in rows] == ["朝", "昼", "歌", "看板", "夜"]
    with pytest.raises(FileExistsError):
        core("compose", u, manifest, out)
    other = tmp_path / "copy.srt"
    assert core("compose", u, report["manifest"], other) == report
    assert all(p.read_bytes() == b for p, b in originals.items())
    for bad in (specs + [specs[0]], [dict(specs[0], sha256="0" * 64), specs[1]]):
        with pytest.raises(ValueError):
            core("compose", u, dict(manifest, tracks=bad), tmp_path / "bad.srt")
    next(iter(originals)).write_bytes(b"changed")
    with pytest.raises(ValueError):
        core("compose", u, manifest, tmp_path / "bad.srt")
    assert not (tmp_path / "bad.srt").exists()

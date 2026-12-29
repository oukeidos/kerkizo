"""One unit, three languages, two source corrections and immutable deliveries."""

from pathlib import Path

from recovery import current, run
from test_brief import mark
from test_finalization import approve, require_blocked
from test_project_save import session
from test_registration import flags, transcript
from test_rounds import judge

from kerkizo.api import core
from kerkizo.formats import bounds, names, render, sha, text, tracks

PAIRS = [
    ((0, 1000), "朝だ", "아침", "Morning"),
    ((1000, 2000), "昼", "낮", "Noon"),
    ((2000, 3000), "夜", "밤", "Night"),
]


def correspondences(ja, translation):
    def index(track):
        return {(bounds(c), text(c)): c["cue_id"] for c in track["cues"]}

    src, dst = index(ja), index(translation)
    assert len(src) == len(dst) == len(PAIRS)
    return [
        dict(
            source_ids=[src[time, original]],
            target_ids=[dst[time, ko if translation["language"] == "ko" else en]],
        )
        for time, original, ko, en in PAIRS
    ]


def check_export(u, tid, files):
    t = tracks(core("open", u)["snapshot"])[tid]
    result = run("final", u, tid)
    path = Path(result["file"])
    assert path not in files
    assert path.read_bytes() == render(t)
    assert result["sha256"] == sha(path.read_bytes()) == t["srt_sha256"]
    files[path] = result["sha256"]
    src = [t["source_track_id"]] if "source_track_id" in t else []
    other = run("import", path, tid, t["language"], t["role"], *src)
    assert other["srt_sha256"] == t["srt_sha256"]
    assert set(names(t["cues"])).isdisjoint(names(other["cues"]))
    assert [(bounds(c), text(c)) for c in other["cues"]] == [
        (bounds(c), text(c)) for c in t["cues"]
    ]
    return result["sha256"]


def review_source(u, key):
    item = dict(
        item_id="listen",
        kind="listening",
        prompt="Check first cue",
        cue_ids=[key],
        window=dict(start_ms=0, end_ms=1000),
    )
    qid = core("ask", u, [item])["request_id"]
    s = session(u)
    answer = dict(
        answer_id="heard", item_id="listen", outcome="suggest", memo="朝だ Check"
    )
    s.ui.update(answers={qid: {"listen": answer}}, answer_heads={qid: None})
    s.commit()
    require_blocked(u, "ja", "unprocessed")
    judge(u)


def reassess_source(u):
    (row,) = core("status", u)["unprocessed"]
    assert row["recheck"] and row["entry"]["answer_id"] == "heard"
    ev = dict(
        kind="agent",
        locator=f"reassess/{row['response_id']}/heard",
        sha256=row["sha256"],
    )
    issue = dict(
        issue_id="again",
        decision="keep",
        certainty="confirmed",
        reason="Check sample transcript edit",
        evidence=[ev],
    )
    data = dict(base=core("open", u)["base"], issues=[issue])
    core("apply", u, core("decide", current(u), data))


def test_transcript_through_three_deliveries(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = transcript(tmp_path)
    files = {p: sha(p.read_bytes()) for p in (u / "inputs").glob("*.srt")}
    s = session(u)
    key, locked, _ = names(s.state["tracks"][0]["cues"])
    s.edit(0, "edit", [key], "朝だ", 0, 1000)
    s.set_lock(locked, "timing", True)
    assert s.commit()
    review_source(u, key)
    ja = check_export(u, "ja", files)
    mark(u)

    snap = core("open", u)["snapshot"]
    ko = run("import", u / "inputs/ko.srt", "ko", "ko", "translation", "ja")
    links = correspondences(tracks(snap)["ja"], ko)
    patch = run(
        "add-track",
        u,
        ko,
        "--links",
        links,
        "--base",
        snap["revision_id"],
        "--reason",
        "Check Korean line and timing",
        "--preview",
    )
    run("apply", u, patch)
    require_blocked(u, "ko", "pending")
    approve(u, "ko")
    korean = check_export(u, "ko", files)

    run("add-track", u, *flags("en"))
    pending = run("pending", u, "--track", "en")
    assert len(pending["items"]) == 3
    assert all("untranslated" in r["flags"] for r in pending["items"])
    assert check_export(u, "ja", files) == ja
    assert check_export(u, "ko", files) == korean
    target = core("open", u)["snapshot"]
    path = tmp_path / "english.srt"
    path.write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nMorning\n\n"
        "2\n00:00:01,000 --> 00:00:02,000\nNoon\n\n"
        "3\n00:00:02,000 --> 00:00:03,000\nNight\n"
    )
    files[path] = sha(path.read_bytes())
    en = run("import", path, "en", "en", "translation", "ja")
    target["tracks"][-1] = en
    target["links"].extend(correspondences(tracks(target)["ja"], en))
    run("apply", u, run("diff", current(u), target))
    approve(u, "en")
    english = check_export(u, "en", files)
    mark(u)

    s = session(u)
    s.edit(0, "edit", [key], "朝です", 0, 1000)
    assert s.commit()
    require_blocked(u, "ja", "unprocessed")
    reassess_source(u)
    for track in (ko, en):
        tid = track["track_id"]
        (item,) = run("pending", u, "--track", tid)["items"]
        assert item["cue_id"] == track["cues"][0]["cue_id"]
        assert item["flags"] == ["source_changed"]
        require_blocked(u, tid, "pending")
    corrected = check_export(u, "ja", files)
    assert corrected != ja
    approve(u, "en")
    assert check_export(u, "en", files) == english
    require_blocked(u, "ko", "pending")
    approve(u, "ko")
    for tid, digest in [("ja", corrected), ("ko", korean), ("en", english)]:
        assert check_export(u, tid, files) == digest
        require_blocked(u, tid, "final exists")
    assert all(sha(p.read_bytes()) == fingerprint for p, fingerprint in files.items())
    brief = run("handoff", u, "--brief")
    assert brief["handoff"]["locks"] == {locked: ["timing"]}
    assert len(brief["manual"]["patches"]) == 1
    assert not run("status", u)["pending"]
    monkeypatch.setenv("KERKIZO_FULL_VERIFY", "1")
    assert run("handoff", u, "--brief") == brief

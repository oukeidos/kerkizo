"""A translation is a dependent deliverable, not a global finalization gate."""

from pathlib import Path

import pytest
from recovery import current, make, run
from test_project_save import note, request, session
from test_registration import flags, paired, transcript, translation
from test_rounds import judge

from kerkizo.api import core
from kerkizo.formats import import_srt, sha, tracks


@pytest.fixture
def unit(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return transcript(tmp_path)


def register(u, tid):
    t = translation(u, tid)
    ja = core("open", u)["snapshot"]["tracks"][0]
    return core(
        "add-track",
        u,
        t,
        "--links",
        paired(ja, t),
        "--reason",
        "Manually compare timing and text",
    )


def approve(u, tid):
    rows = core("status", u, "--track", tid)["pending"]
    assert rows and all(r["track_id"] == tid for r in rows)
    assert all("untranslated" not in r["flags"] for r in rows)
    issue = dict(
        issue_id="approved",
        decision="keep",
        reason="Check sample lines and timing",
        certainty="confirmed",
        evidence=[dict(kind="agent", locator="synthetic/checked")],
    )
    data = dict(
        base=core("open", u)["base"],
        issues=[issue],
        resolutions=[dict(r, issue_id="approved", action="reviewed") for r in rows],
    )
    return core("apply", u, core("decide", current(u), data))


def edit_source(u):
    s = session(u)
    first = s.state["tracks"][0]["cues"][0]
    s.edit(0, "edit", [first["cue_id"]], "朝だ", 0, 900)
    assert s.commit()


def test_independent_final_and_source_correction(unit):
    orig = core("final", unit, "ja")
    register(unit, "ko")
    require_blocked(unit, "ko", "pending")
    assert run("final", unit, "ja")["sha256"] == orig["sha256"]
    approve(unit, "ko")
    register(unit, "en")
    assert len(run("status", unit, "--track", "en")["pending"]) == 3
    assert not run("status", unit, "--track", "ko")["pending"]
    assert core("final", unit, "ko")
    require_blocked(unit, "en", "pending")
    approve(unit, "en")
    edit_source(unit)
    for tid in ("ko", "en"):
        rows = core("status", unit, "--track", tid)["pending"]
        assert len(rows) == 1 and "source_changed" in rows[0]["flags"]
        require_blocked(unit, tid, "pending")
    assert core("final", unit, "ja")["sha256"] != orig["sha256"]
    approve(unit, "en")
    assert core("final", unit, "en")
    require_blocked(unit, "ko", "pending")
    approve(unit, "ko")
    assert core("final", unit, "ko")
    assert sha(Path(orig["file"]).read_bytes()) == orig["sha256"]
    require_blocked(unit, "ko", "final exists")


def require_blocked(u, tid, why):
    with pytest.raises(ValueError, match=why):
        core("final", u, tid)


def test_untranslated_and_unmapped_never_block_ja(unit):
    core("add-track", unit, *flags("ko"))
    assert len(core("status", unit)["pending"]) == 3
    assert core("final", unit, "ja")
    require_blocked(unit, "ko", "pending")
    core("add-track", unit, translation(unit, "en"))
    assert len(core("status", unit, "--track", "en")["pending"]) == 6
    assert core("final", unit, "ja")


def test_question_scope_deferred_and_common(unit):
    for tid in ("ko", "en"):
        register(unit, tid)
        approve(unit, tid)
    s = session(unit)
    note(s)
    s.commit()
    require_blocked(unit, "ko", "unprocessed")
    assert not core("status", unit, "--track", "en")["unprocessed"]
    judge(unit, "defer")
    require_blocked(unit, "ko", "deferred")
    assert core("final", unit, "ja") and core("final", unit, "en")
    request(unit)
    for tid in ("en", "ja", "ko"):
        assert core("status", unit, "--track", tid)["unprocessed"]


def test_local_questions_and_warnings(unit):
    register(unit, "ko")
    register(unit, "en")
    t = tracks(core("open", unit)["snapshot"])
    items = [
        dict(
            item_id=tid,
            kind="translation",
            window=dict(start_ms=0, end_ms=900),
            cue_ids=[t[tid]["cues"][0]["cue_id"]],
            prompt="Check",
        )
        for tid in ("ko", "en")
    ]
    core("ask", unit, items)
    assert core("final", unit, "ja")
    for tid in ("ko", "en"):
        report = core("status", unit, "--track", tid)
        assert report["unprocessed"][0]["unanswered_ids"] == [tid]
    s = session(unit)
    key = t["ko"]["cues"][1]["cue_id"]
    s.edit(1, "edit", [key], "짧음", 1000, 1200)
    s.commit()
    require_blocked(unit, "ko", "warnings")
    assert core("final", unit, "ja")
    assert not core("status", unit, "--track", "en")["warnings"]
    core("ask", unit, [dict(items[0], cue_ids=[t["ja"]["cues"][0]["cue_id"]])])
    for tid in ("ja", "ko", "en"):
        assert core("status", unit, "--track", tid)["unprocessed"][-1]


def test_initial_empty_or_unpaired(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    for i in range(2):
        u = make(tmp_path, pid="test" + str(i), initialize=False)
        ja = core("import", u / "inputs/ja.srt", "ja", "ja", "transcript")
        ko = translation(u) if i else import_srt(b"", "ko", "ko", "translation", "ja")
        core("start", u, ja, ko)
        assert len(core("status", u)["pending"]) == [3, 6][i]
        assert core("final", u, "ja")["sha256"] == ja["srt_sha256"]
        require_blocked(u, "ko", "pending")
        request(u)
        assert core("status", u, "--track", "ja")["unprocessed"]


def test_global_hold_and_corruption(unit):
    register(unit, "ko")
    approve(unit, "ko")
    p = core(
        "decide",
        current(unit),
        dict(
            base=core("open", unit)["base"],
            issues=[
                dict(
                    issue_id="global",
                    decision="defer",
                    reason="Check range",
                    evidence=[dict(kind="agent", locator="check")],
                )
            ],
        ),
    )
    core("apply", unit, p)
    for tid in ("ja", "ko"):
        require_blocked(unit, tid, "deferred")
    (current(unit).parent / "tracks/ko.srt").write_bytes(b"bad")
    require_blocked(unit, "ja", "track file")

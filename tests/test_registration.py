"""Append translations to an edited transcription without rebuilding the unit."""

from copy import deepcopy

import pytest
from recovery import current, make, run
from test_project_save import session

from kerkizo.api import core
from kerkizo.formats import import_srt, names, sha, tracks


def transcript(root):
    u = make(root, initialize=False)
    track = core("import", u / "inputs/ja.srt", "ja", "ja", "transcript")
    core("start", u, track)
    return u


@pytest.fixture
def unit(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return transcript(tmp_path)


def translation(u, tid="ko"):
    return import_srt((u / "inputs/ko.srt").read_bytes(), tid, tid, "translation", "ja")


def paired(ja, ko):
    # The three known synthetic pairs are explicitly supplied by the test author.
    a, b, c = names(ja["cues"])
    x, y, z = names(ko["cues"])
    return [
        dict(source_ids=[src], target_ids=[dst])
        for src, dst in [(a, x), (b, y), (c, z)]
    ]


def flags(tid):
    return ("--id", tid, "--language", tid, "--role", "translation", "--source", "ja")


def test_append_and_retry(unit):
    s = session(unit)
    first = s.state["tracks"][0]["cues"][0]
    s.edit(0, "edit", [first["cue_id"]], "朝だ", 0, 850)
    assert s.commit()
    old = current(unit)
    before = old.read_bytes()
    ja = s.base["tracks"][0]
    ko = translation(unit)
    links = paired(ja, ko)
    p = run(
        "add-track",
        unit,
        ko,
        "--links",
        links,
        "--base",
        s.base["revision_id"],
        "--reason",
        "Compare with translated file",
        "--preview",
    )
    assert (
        current(unit) == old
        and p["issues"][0]["reason"] == "Compare with translated file"
    )
    receipt = run("apply", unit, p)
    assert run("apply", unit, p) == receipt
    snap = core("open", unit)["snapshot"]
    assert snap["tracks"] == [ja, ko] and snap["links"] == links
    assert len(snap["pending"]) == 3 and all(
        "review_required" in r["flags"] for r in snap["pending"]
    )
    assert core("trace", unit, ko["cues"][0]["cue_id"])["events"]
    run("add-track", unit, *flags("en"))
    en = core("open", unit)["snapshot"]
    assert en["tracks"][-1]["cues"] == [] and len(en["pending"]) == 6
    assert [r for r in en["pending"] if r["track_id"] == "ko"] == snap["pending"]
    assert all(
        r["flags"] == ["untranslated"] for r in en["pending"] if r["track_id"] == "en"
    )
    assert core("changes", unit, "--track", "en")["counts"] == {"add_track": 1}
    assert old.read_bytes() == before and len(core("history", unit)) == 3


def test_unlinked_and_duplicate(unit):
    src = unit / "inputs/ko.srt"
    raw = src.read_bytes()
    run("add-track", unit, *flags("ko"), "--srt", src)
    snap = core("open", unit)["snapshot"]
    assert len(snap["pending"]) == 6 and not snap["links"]
    assert src.read_bytes() == raw and tracks(snap)["ko"]["srt_sha256"] == sha(raw)
    for args in [
        flags("ko"),
        (*flags("de"), "--id", "en"),
        (*flags("en")[:-1], "ko"),
        (*flags("en")[:-1], "missing"),
        (*flags("en"), "--base", "bad"),
        (*flags("en"), "--links", paired(*snap["tracks"])),
    ]:
        with pytest.raises(ValueError):
            core("add-track", unit, *args)
    assert core("open", unit)["snapshot"] == snap


def test_bad_patch_and_stale_preview(unit):
    p = core("add-track", unit, translation(unit), "--preview")
    for mode in ("hash", "mix", "cue", "evidence"):
        q = deepcopy(p)
        if mode == "hash":
            q["registration"]["srt_sha256"] = "0" * 64
        if mode == "mix":
            q["operation"] = "edit"
        if mode == "cue":
            q["registration"]["cues"][0]["cue_id"] = core("open", unit)["snapshot"][
                "tracks"
            ][0]["cues"][0]["cue_id"]
        if mode == "evidence":
            q["issues"][0]["evidence"][0]["locator"] = "unrelated"
        with pytest.raises(ValueError):
            core("apply", unit, q)
    assert not core("history", unit)
    core("add-track", unit, *flags("en"))
    with pytest.raises(ValueError, match="stale"):
        core("apply", unit, p)
    assert len(core("history", unit)) == 1


def test_distinct_track_ids_can_share_a_language(unit):
    """Track identity controls pending work, irrespective of language defaults."""
    original = tracks(core("open", unit)["snapshot"])["ja"]
    languages = {"ko_a": "ko", "ko_b": "ko", "fr_main": "fr"}
    for tid, lang in languages.items():
        run(
            "add-track",
            unit,
            "--id",
            tid,
            "--language",
            lang,
            "--role",
            "translation",
            "--source",
            "ja",
        )
    snap = core("open", unit)["snapshot"]
    catalog = tracks(snap)
    assert catalog["ja"] == original
    assert {k: t["language"] for k, t in catalog.items() if k != "ja"} == languages
    assert len(snap["pending"]) == len(languages) * len(original["cues"])
    for tid in languages:
        rows = run("pending", unit, "--track", tid)["items"]
        assert {row["cue_id"] for row in rows} == set(names(original["cues"]))
        assert all(
            row["track_id"] == tid and row["flags"] == ["untranslated"] for row in rows
        )
    assert run("final", unit, "ja")["sha256"] == original["srt_sha256"]


def test_registration_shape_equivalence(unit, monkeypatch):
    from kerkizo.formats import shape

    original = core("add-track", unit, translation(unit), "--preview")
    for name, value in [
        ("cue_id", "../oops"),
        ("display", {"start_ms": False, "end_ms": 900}),
        ("lines", []),
        ("origin", []),
        ("layout", "plain"),
        ("layout", "bad"),
    ]:
        patch = deepcopy(original)
        patch["registration"]["cues"][0][name] = value
        accepted = []
        for flag in ("", "1"):
            monkeypatch.setenv("KERKIZO_FULL_VERIFY", flag)
            try:
                shape(patch, "patch")
            except ValueError:
                accepted.append(False)
            else:
                accepted.append(True)
        assert accepted == [value == "plain"] * 2

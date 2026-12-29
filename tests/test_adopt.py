from copy import deepcopy

import pytest
from recovery import run
from test_registration import transcript

from kerkizo.adoption import FIELDS, copy_fields
from kerkizo.api import core
from kerkizo.formats import text


@pytest.fixture
def sample(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = transcript(tmp_path)
    alt = tmp_path / "alt.srt"
    alt.write_text("1\n00:00:00,100 --> 00:00:00,900\n朝だ\n")
    core(
        "add-track",
        u,
        "--id",
        "b",
        "--language",
        "ja",
        "--role",
        "candidate",
        "--srt",
        alt,
    )
    view = core("open", u)
    a, b = view["snapshot"]["tracks"]
    spec = dict(
        base=view["base"],
        target="ja",
        source="b",
        target_ids=[a["cues"][0]["cue_id"]],
        source_ids=[b["cues"][0]["cue_id"]],
        fields=["text"],
        reason="Compare first phrase",
    )
    return u, spec


@pytest.mark.parametrize(
    "fields", [["text"], ["timing"], ["display"], [k for k in FIELDS if k != "display"]]
)
def test_selected_fields(sample, fields):
    u, spec = sample
    old = core("open", u)["snapshot"]
    p = run("adopt", u, dict(spec, fields=fields))
    assert core("open", u)["snapshot"] == old
    target = core("preview", u, p)["snapshot"]
    core("apply", u, p)
    assert core("open", u)["snapshot"] == target
    assert target["tracks"][1] == old["tracks"][1]
    cue = target["tracks"][0]["cues"][0]
    assert text(cue) == ("朝だ" if "text" in fields else "朝")
    assert cue["display"]["start_ms"] == (
        100 if {"timing", "display"}.intersection(fields) else 0
    )


def test_speaker_breaks():
    left = dict(lines=[dict(text="abc", speaker_id="m")], layout="plain")
    right = dict(
        lines=[dict(text="a"), dict(text="bc", speaker_id="s")], layout="dialogue"
    )
    with pytest.raises(ValueError):
        copy_fields(deepcopy(left), right, ["breaks"])
    copy_fields(left, right, ["speaker", "breaks"])
    assert left == right
    copy_fields(left, dict(lines=[{}, {}]), ["speaker"])
    assert text(left) == "a\nbc" and not any("speaker_id" in v for v in left["lines"])


def test_combined_fragments(sample):
    u, spec = sample
    a = spec["target_ids"][0]
    b = spec["source_ids"][0]
    pieces = [
        dict(cue_id=a, start=0, end=1, quote="朝"),
        dict(cue_id=b, start=1, end=2, quote="だ"),
    ]
    spec.update(fields=["fragments"], pieces=pieces)
    patch = core("adopt", u, spec)
    assert text(patch["edits"][0]["put"][0]) == "朝だ"
    pieces[-1]["quote"] = "?"
    with pytest.raises(ValueError, match="span"):
        core("adopt", u, spec)


def test_split_and_merge(tmp_path, monkeypatch):
    from alignment_cases import corpus
    from recovery import make

    from kerkizo.formats import names

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path, initialize=False)
    a, b = corpus("ja")
    a["role"] = "transcript"
    core("start", u, a, b)
    for l, r in [(["work0"], ["alt0", "alt1"]), (["work1", "work2"], ["alt2"])]:
        spec = dict(
            base=core("open", u)["base"],
            target="work",
            source="alt",
            target_ids=l,
            source_ids=r,
            fields=["structure"],
            parents={k: l for k in r},
            remove_links=[],
            reason="Check structure",
        )
        with pytest.raises(ValueError):
            core("adopt", u, dict(spec, parents={}))
        p = core("adopt", u, spec)
        assert len(p["edits"][0]["lineage"]) == 2
        core("apply", u, p)
        snap = core("open", u)["snapshot"]
        assert not set(l + r).intersection(names(snap["tracks"][0]["cues"]))
        assert b == snap["tracks"][1]


def test_proof_reverse_and_archive(sample):
    import json

    from kerkizo.adoption import PREFIX

    u, spec = sample
    p = core("adopt", u, spec)
    forged = deepcopy(p)
    forged["edits"][0]["put"][0]["lines"][0]["text"] = "wrong"
    with pytest.raises(ValueError, match="provenance"):
        core("apply", u, forged)
    assert core("apply", u, p) == core("apply", u, p)
    core("apply", u, core("reverse", u))
    assert text(core("open", u)["snapshot"]["tracks"][0]["cues"][0]) == "朝"
    core("track-state", u, "b", "archive")
    ev = core("history", u)[2]["issues"][0]["evidence"][0]
    assert json.loads(ev["locator"].removeprefix(PREFIX)) == spec


def test_stale_and_lost_links(sample):
    u, spec = sample
    p = core("adopt", u, spec)
    core("track-state", u, "b", "archive")
    with pytest.raises(ValueError, match="stale"):
        core("apply", u, p)


@pytest.mark.parametrize("phase", ["snapshot", "pointer"])
def test_adopt_recovery_and_export(sample, phase):
    from test_multilingual import check_export

    u, spec = sample
    p = run("adopt", u, spec)
    preview = core("preview", u, p)["snapshot"]
    run("apply", u, p, fail=91, stop=phase)
    run("apply", u, p)
    assert run("open", u)["snapshot"] == preview
    check_export(u, "ja", {})


def test_adoption_kind(sample):
    u, spec = sample
    p = core("adopt", u, spec)
    p["issues"][0]["evidence"][0]["kind"] = "agent"
    with pytest.raises(ValueError, match="adoption provenance"):
        core("preview", u, p)


@pytest.fixture
def spoken(tmp_path, monkeypatch):
    from recovery import make

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path, initialize=False)
    a = core("import", u / "inputs/ja.srt", "ja", "ja", "transcript")
    b = core("import", u / "inputs/ko.srt", "b", "ja", "candidate")
    a["cues"][0]["speech"] = dict(start_ms=30, end_ms=870)
    from kerkizo.formats import render, sha

    b["cues"][0]["display"]["start_ms"] = 120
    b["srt_sha256"] = sha(render(b))
    core("start", u, a, b)
    return u, dict(
        base=core("open", u)["base"],
        target="ja",
        source="b",
        target_ids=[a["cues"][0]["cue_id"]],
        source_ids=[b["cues"][0]["cue_id"]],
        fields=["timing"],
        reason="Review timing",
    )


def test_speech_and_display(spoken):
    from kerkizo.adoption import build, verify
    from kerkizo.store import load

    u, spec = spoken
    s, raw = load(u, spec["base"]["revision_id"])
    historical = build(s, raw, spec, historical=True)
    verify(s, raw, historical, historical=True)
    with pytest.raises(ValueError, match="allow_drop_speech"):
        core("preview", u, historical)
    for extra in ({}, {"allow_drop_speech": 1}, {"fields": ["display", "timing"]}):
        with pytest.raises(ValueError):
            core("adopt", u, spec | extra)
    p = core("adopt", u, spec | dict(allow_drop_speech=True))
    assert "speech" not in core("preview", u, p)["snapshot"]["tracks"][0]["cues"][0]
    patch = core("adopt", u, spec | dict(fields=["display"]))
    core("apply", u, patch)
    c = core("open", u)["snapshot"]["tracks"][0]["cues"][0]
    assert c["display"]["start_ms"] == 120 and c["speech"] == dict(
        start_ms=30, end_ms=870
    )
    other = dict(lines=[], display=c["display"], speech=dict(start_ms=200, end_ms=900))
    copy_fields(c, other, ["display"])
    assert c["speech"]["start_ms"] == 30
    copy_fields(c, other, ["timing"])
    assert c["speech"]["start_ms"] == 200


def test_drop_structure_and_locked_display(spoken):
    from test_project_save import session

    u, spec = spoken
    change = spec | dict(
        fields=["structure"],
        parents={spec["source_ids"][0]: spec["target_ids"]},
        remove_links=[],
    )
    with pytest.raises(ValueError, match="allow_drop_speech"):
        core("adopt", u, change)
    assert core("adopt", u, change | dict(allow_drop_speech=True))
    s = session(u)
    s.set_lock(spec["target_ids"][0], "timing", True)
    s.commit()
    spec["base"] = core("open", u)["base"]
    for extra in (dict(fields=["display"]), dict(allow_drop_speech=True)):
        with pytest.raises(ValueError, match="[Ll]ocked"):
            core("adopt", u, spec | extra)

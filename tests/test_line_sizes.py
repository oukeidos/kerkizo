"""Sizing hard lines is a presentation edit. Keep cue text and SRT independent."""

from copy import deepcopy
from pathlib import Path

import pytest
from recovery import make, run
from test_document import new
from test_finalization import approve
from test_project_save import session
from test_projection import sample

from kerkizo import ass, document, output_review, presentation, projection
from kerkizo.api import core
from kerkizo.editor.session import Session
from kerkizo.formats import displayed, render
from kerkizo.protection import check_fields

TITLE = "East Bay"
DETAIL = "One flash per 15 s"
NOTE = TITLE + "\n" + DETAIL


def test_validation():
    s = sample()
    p = s["presentation"]
    for invalid in (
        48,
        None,
        [],
        [None, None],
        [48],
        [48, 36, None],
        [True, 1],
        [0, 10],
        [1, 1000],
        [-1, None],
        [1.0, 1],
        ["36", None],
        ["48}가", 1],
    ):
        p["events"]["labels5"] = dict(line_sizes=invalid)
        with pytest.raises(ValueError, match="line_sizes"):
            presentation.validate(s)
    p["events"]["labels5"] = dict(line_sizes=[1, 999])
    presentation.validate(s)


@pytest.mark.parametrize("mode", ["solo", "join", "omit"])
def test_srt_loss_and_review_scope(mode):
    s = sample()
    p = s["presentation"]
    if mode == "solo":
        p["rules"]["labels5"] = dict(
            mode="solo", reason="Gap", window_ms=[14800, 15500]
        )
    elif mode == "omit":
        p["rules"]["labels5"] = dict(mode="omit", reason="Overlap")
    old, meta = projection.project(s, "srt")
    assert "line_sizes" not in meta["loss"][-1]["dropped"]
    assert ("북쪽 지점\n안내원" in old.decode()) == (mode == "solo")
    assert ("안내원\n편지 8" in old.decode()) == (mode == "join")
    s["presentation_approvals"] = output_review.pending(s)
    updated = deepcopy(s)
    updated["presentation"]["events"]["labels5"] = dict(line_sizes=[48, 36])
    output_review.transition(s, updated, {})
    assert set(output_review.pending(updated)) == {
        "ass/labels5",
        *(f"ass/ko{i}" for i in range(5, 10)),
    }
    with pytest.raises(ValueError, match="[Ll]ocked"):
        check_fields(s, updated, {"labels5": ["presentation"]})
    raw, meta = projection.project(updated, "srt")
    assert (
        raw == old
        and b"\\fs" not in raw
        and "line_sizes" in meta["loss"][-1]["dropped"]
    )
    assert updated["tracks"] == s["tracks"]


def sized_session(tmp_path, monkeypatch):
    s, args, path = new(tmp_path, monkeypatch)
    key = s.state["tracks"][0]["cues"][0]["cue_id"]
    p = presentation.new("t0")
    s.edit(0, "edit", [key], NOTE, 100, 900)
    p["events"][key] = dict(line_sizes=[48, 36], pos=[800, 80])
    s.apply_edit(dict(s.state, presentation=p), [key])
    return s, args, path, key


def test_editing_and_recovery(tmp_path, monkeypatch):
    s, args, path, key = sized_session(tmp_path, monkeypatch)

    def check(sizes, text):
        presentation.validate(s.state)
        a = s.state["presentation"]["events"][key]
        assert a.get("line_sizes") == sizes and a["pos"] == [800, 80]
        assert displayed(s.state["tracks"][0]["cues"][0]) == text
        assert b"\\fs" not in render(s.state["tracks"][0])

    for value, sizes in [
        (TITLE + "\nEdited", [48, 36]),
        ("First\n" + TITLE + "\nEdited", [None, 48, 36]),
        (TITLE + "\nMiddle\nEdited", [None, 48, 36]),
    ]:
        s.edit(0, "edit", [key], value, 100, 900)
        check(sizes, value)
    s.restore(False)
    s.restore(False)
    check([48, 36], TITLE + "\nEdited")
    s.edit(0, "edit", [key], TITLE + "\nAdded\nEdited", 100, 950)
    check([48, None, 36], TITLE + "\nAdded\nEdited")
    s.write(path)
    args.document = path
    s = Session(args)
    check([48, None, 36], TITLE + "\nAdded\nEdited")
    s.edit(0, "edit", [key], "Added\nEdited", 100, 950)
    check([None, 36], "Added\nEdited")
    s.edit(0, "edit", [key], "Added", 100, 950)
    check(None, "Added")
    s.restore(False)
    check([None, 36], "Added\nEdited")
    s.restore(True)
    check(None, "Added")
    d, _ = document.read(path)
    d["presentation"]["events"][key]["line_sizes"][0] = 42
    with pytest.raises(ValueError, match="fingerprint"):
        document.validate(d)


def test_split_merge_and_move(tmp_path, monkeypatch):
    s, _, _, key = sized_session(tmp_path, monkeypatch)
    original = deepcopy(s.state["presentation"]["events"][key])
    s.edit(0, "move", [key], l=100)
    assert b"0:00:00.20,0:00:01.00" in projection.project(s.state, "ass")[0]
    left, right = s.edit(0, "split", [key], NOTE, l=550, cut=len(TITLE))
    presentation.validate(s.state)
    events = s.state["presentation"]["events"]
    assert events[left] == dict(pos=[800, 80], line_sizes=[48])
    assert events[right] == dict(pos=[800, 80], line_sizes=[36])
    (merged,) = s.edit(0, "merge", [right, left], NOTE)
    presentation.validate(s.state)
    assert s.state["presentation"]["events"] == {merged: original}
    s.edit(0, "delete", [merged])
    assert s.state["presentation"]["events"] == {}
    s.restore(False)
    assert s.state["presentation"]["events"] == {merged: original}


def test_production_and_reapproval(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path, target="en")
    assert "line_sizes" in run("capabilities")["features"]
    core(
        "add-track",
        u,
        "--id",
        "notes",
        "--role",
        "other",
        "--language",
        "en",
        "--content",
        "signs",
    )
    e = session(u)
    (first,) = e.edit(2, "add", [], NOTE, 0, 2000)
    (second,) = e.edit(2, "add", [], "Star\nSky", 3000, 5200)
    body = [c["cue_id"] for c in e.state["tracks"][1]["cues"]]
    p = presentation.new("en", "notes")
    p["rules"][first] = dict(
        mode="join", body_cue_id=body[0], short_text="Bay", reason="Short form"
    )
    p["rules"][second] = dict(mode="solo", reason="Standalone")
    p["evidence"] = {k: "observed/synthetic" for k in [first, second]}
    p["events"][first] = dict(pos=[950, 100], an=8)
    e.apply_edit(dict(e.state, presentation=p), [first])
    e.commit()
    for tid in ["en", "notes"]:
        if core("status", u, "--track", tid)["pending"]:
            approve(u, tid)

    def plan(name, op="presentation", **args):
        return core(
            "produce",
            u,
            dict(operation=op, base=core("open", u)["base"], run=name, args=args),
        )

    def publish(name, data):
        core(
            "produce",
            u,
            dict(operation="publish", run=name, approved_sha256=data["plan_sha256"]),
        )
        return core("open", u)["snapshot"]

    def review(name):
        pending = core("produce", u, dict(operation="inspect"))["presentation_pending"]
        return publish(
            name,
            plan(
                name,
                "presentation-review",
                decisions=pending,
                evidence="synthetic/example",
                reason="Checked the sample frame",
            ),
        )

    old = review("initial")
    expected = projection.project(old, "srt")[0]
    values = {first: [48, 36], second: [48, 36]}
    with pytest.raises(ValueError, match="manual layout"):
        plan("no-proof", line_sizes=values, reason="Change")
    proof = dict(
        reason="Distinguish heading and definition", evidence="synthetic/layout"
    )
    data = plan("size", line_sizes=values, **proof)
    assert not data["patch"]["edits"]
    assert set(data["presentation_pending"]) == {
        "ass/" + k for k in [first, second, *body[:2]]
    }
    assert core("open", u)["snapshot"] == old
    assert (u / "runs/size-files/preview.srt").read_bytes() == expected
    updated = publish("size", data)
    assert updated["tracks"] == old["tracks"] and updated["links"] == old["links"]
    assert updated["presentation"]["events"][first] == dict(
        p["events"][first], line_sizes=[48, 36]
    )
    assert updated["presentation"]["rules"] == p["rules"]
    assert not core("status", u, "--profile", "main", "--format", "srt")[
        "presentation_pending"
    ]
    with pytest.raises(ValueError, match="presentation_pending"):
        core("final", u, "--profile", "main", "--format", "ass")
    srt = Path(core("final", u, "--profile", "main", "--format", "srt")["file"])
    assert srt.read_bytes() == expected
    review("confirm")
    raw = Path(
        core("final", u, "--profile", "main", "--format", "ass")["file"]
    ).read_bytes()
    assert raw == (u / "runs/size-files/preview.ass").read_bytes()
    assert displayed(ass.read(raw)["tracks"][1]["cues"][0]) == NOTE
    action = dict(
        action="replace", cue_id=second, text="Added\nStar\nSky", reason="Add a line"
    )
    edit = plan("extra", "edit", actions=[action], track="notes")
    result = publish("extra", edit)
    assert result["presentation"]["events"][second]["line_sizes"] == [None, 48, 36]
    reset = publish(
        "restore",
        plan("restore", line_sizes={first: None, second: [None, 48, None]}, **proof),
    )
    assert reset["presentation"]["events"][first] == p["events"][first]
    assert reset["presentation"]["events"][second]["line_sizes"] == [None, 48, None]
    assert srt.read_bytes() == expected
    assert core("turn", u)["owner"] == "free"


def test_adopt_breaks(tmp_path, monkeypatch):
    from kerkizo.edit import diff
    from kerkizo.formats import encode

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    alt = tmp_path / "alt.srt"
    alt.write_text("1\n00:00:00,000 --> 00:00:01,000\n아\n침\n")
    core(
        "add-track",
        u,
        "--id",
        "alt",
        "--language",
        "ko",
        "--role",
        "candidate",
        "--srt",
        alt,
    )
    s = core("open", u)["snapshot"]
    target, source = (t["cues"][0]["cue_id"] for t in s["tracks"][1:])
    p = presentation.new("ko")
    p["events"][target] = dict(line_sizes=[48])
    core("apply", u, diff(s, encode(s), dict(s, presentation=p)))
    spec = dict(
        base=core("open", u)["base"],
        target="ko",
        source="alt",
        target_ids=[target],
        source_ids=[source],
        fields=["breaks"],
        reason="Sample line break",
    )
    patch = core("adopt", u, spec)
    core("apply", u, patch)
    after = core("open", u)["snapshot"]
    assert after["presentation"]["events"][target]["line_sizes"] == [48, None]
    core("apply", u, core("reverse", u))
    assert core("open", u)["snapshot"]["presentation"] == p


def test_adopt_split(tmp_path, monkeypatch):
    from alignment_cases import corpus

    from kerkizo.edit import diff
    from kerkizo.formats import encode

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path, initialize=False)
    base, alt = corpus("ja")
    base["role"] = "transcript"
    core("start", u, base, alt)
    s = core("open", u)["snapshot"]
    p = presentation.new("work")
    p["events"]["work0"] = dict(line_sizes=[48], an=8)
    core("apply", u, diff(s, encode(s), dict(s, presentation=p)))
    spec = dict(
        base=core("open", u)["base"],
        target="work",
        source="alt",
        target_ids=["work0"],
        source_ids=["alt0", "alt1"],
        fields=["structure"],
        parents={"alt0": ["work0"], "alt1": ["work0"]},
        remove_links=[],
        reason="Sample split",
    )
    core("apply", u, core("adopt", u, spec))
    after = core("open", u)["snapshot"]
    first, second = after["tracks"][0]["cues"][:2]
    attrs = after["presentation"]["events"]
    assert attrs[first["cue_id"]] == dict(line_sizes=[48], an=8)
    assert attrs[second["cue_id"]] == dict(an=8)
    assert "work0" not in attrs


def test_offer_conflict(tmp_path, monkeypatch):
    from recovery import current
    from test_proposals import plan

    from kerkizo.edit import diff
    from kerkizo.formats import encode

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    s = core("open", u)["snapshot"]
    target = deepcopy(s)
    c = target["tracks"][1]["cues"][0]
    c["lines"].append(dict(text="Extra"))
    patch = core("diff", current(u), target)
    offer = core("propose", current(u), patch, "Synthetic")
    core("offer", u, offer)
    assert core("proposals", u, offer["offer_id"])["events"][0]["status"] == "clean"
    p = presentation.new("ko")
    p["events"][c["cue_id"]] = dict(line_sizes=[48])
    core("apply", u, diff(s, encode(s), dict(s, presentation=p)))
    assert (
        core("proposals", u, offer["offer_id"])["events"][0]["status"]
        == "line_size_conflict"
    )
    with pytest.raises(ValueError, match="proposal conflict"):
        plan(u, offer)
    assert core("open", u)["snapshot"]["presentation"] == p

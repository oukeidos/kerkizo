"""Registered copies require separate plans and per-format output approvals."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from recovery import make
from test_finalization import approve
from test_project_save import session

from kerkizo import inline, presentation, projection
from kerkizo.api import core
from kerkizo.formats import index

PROOF = dict(reason="Checked synthetic notes", evidence="synthetic/notes")


def unit(tmp, name):
    u = make(tmp, pid=name, target="en")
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
    b = e.state["tracks"][1]["cues"][0]["cue_id"]
    e.edit(1, "edit", [b], "F15 ahead.", 0, 1000)
    (first,) = e.edit(2, "add", [], "F15(East light)\nbeacon", 0, 1300)
    (second,) = e.edit(2, "add", [], "G02(West mark)\nbuoy", 3000, 4900)
    p = presentation.new("en", "notes")
    p["rules"][first] = dict(mode="omit", reason="Sample baseline")
    p["rules"][second] = dict(mode="solo", reason="Sample standalone note")
    p["evidence"] = {k: "observed/synthetic" for k in (first, second)}
    p["events"][first] = dict(an=8, pos=[960, 120])
    e.apply_edit(dict(e.state, presentation=p), [first])
    e.commit()
    for track in ["en", "notes"]:
        if core("status", u, "--track", track)["pending"]:
            approve(u, track)
    return u, b, first, second


def view(u):
    return core("produce", u, dict(operation="inspect"))


def snapshot(u):
    return core("open", u)["snapshot"]


def plan(u, run, operation="presentation", **args):
    return core(
        "produce",
        u,
        dict(
            operation=operation,
            base=view(u)["base"],
            run=run,
            args=dict(**PROOF, **args),
        ),
    )


def publish(u, run, plan):
    core(
        "produce",
        u,
        dict(operation="publish", run=run, approved_sha256=plan["plan_sha256"]),
    )
    return snapshot(u)


def review(u, run):
    return publish(
        u,
        run,
        plan(u, run, "presentation-review", decisions=view(u)["presentation_pending"]),
    )


def finish(u, fmt):
    return Path(
        core("final", u, "--profile", "main", "--format", fmt)["file"]
    ).read_bytes()


def test_together(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u, b, k, j = unit(tmp_path, "trial")
    initial = review(u, "baseline")
    before = projection.project(initial, "srt")[0]
    styles = plan(
        u,
        "shared",
        line_styles={"Notes": [48, 36]},
        line_links={k: "Notes", j: "Notes"},
    )
    assert styles["line_style_changes"]["Notes"]["after"]["count"] == 2
    assert snapshot(u) == initial
    publish(u, "shared", styles)
    assert finish(u, "srt") == before
    with pytest.raises(ValueError, match="presentation_pending"):
        finish(u, "ass")
    shared = review(u, "linked")
    raw = projection.project(shared, "ass")[0]
    assert raw.count(rb"{\fs48}") == 2
    cues = index(shared)
    rule = inline.make_rule(cues[b], cues[k], 0, 0, "F15", "(beacon)", "First mention")
    proposal = plan(u, "gloss", inline={k: rule})
    assert set(proposal["presentation_pending"]) == {"srt/" + k}
    assert (u / "runs/gloss-files/preview.ass").read_bytes() == raw
    inserted = publish(u, "gloss", proposal)
    assert finish(u, "ass") == raw
    assert inserted["tracks"] == initial["tracks"]
    with pytest.raises(ValueError, match="presentation_pending"):
        finish(u, "srt")
    review(u, "verified")
    shown = finish(u, "srt")
    assert (
        shown.decode().count("F15(beacon) ahead.") == 1
        and "East light" not in shown.decode()
    )
    updated = plan(u, "larger", line_styles={"Notes": [52, 40]})
    assert (u / "runs/larger-files/preview.srt").read_bytes() == shown
    assert (
        updated["line_style_changes"]["Notes"]["before"]
        == view(u)["line_styles"]["Notes"]
    )
    assert all(t.startswith("ass/") for t in updated["presentation_pending"])
    publish(u, "larger", updated)
    assert finish(u, "srt") == shown
    review(u, "larger-ok")
    assert finish(u, "ass").count(rb"{\fs52}") == 2
    editor = session(u)
    editor.edit(1, "edit", [b], "F15\nahead.", 0, 1000)
    editor.commit()
    stale = snapshot(u)
    assert projection.project(stale, "ass")[0]
    with pytest.raises(ValueError, match="Recheck"):
        projection.project(stale, "srt")
    with pytest.raises(ValueError, match="Recheck"):
        plan(u, "stale", inline={k: rule})
    with pytest.raises(ValueError, match="Recheck"):
        review(u, "stale-approve")
    c = index(stale)
    fresh = inline.make_rule(c[b], c[k], 0, 0, "F15", "(beacon)", "Reviewed line break")
    assert fresh != rule
    publish(u, "restore", plan(u, "restore", inline={k: fresh}))
    assert "F15(beacon)\nahead." in projection.project(snapshot(u), "srt")[0].decode()
    assert core("turn", u)["owner"] == "free"


def test_plan_two_copies_without_publication(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    script = Path(__file__).resolve().parents[1] / "examples/plan_note_styles.py"
    units = [unit(tmp_path, name) for name in ("w01", "w26")]
    rows = [
        dict(
            unit=str(u),
            base=view(u)["base"],
            expected=None,
            link=[a, b],
            run="first",
            evidence="synthetic/notes",
        )
        for u, _, a, b in units
    ]
    spec = dict(name="Terms", sizes=[48, 36], units=rows, reason="Sample heading")
    path = tmp_path / "batch.json"

    def invoke():
        path.write_text(json.dumps(spec))
        result = subprocess.run(
            [sys.executable, "-B", script, path], capture_output=True, check=True
        )
        return [json.loads(line) for line in result.stdout.splitlines()]

    planned = invoke()
    for data, (u, *_), row in zip(planned, units, rows, strict=True):
        assert view(u)["base"] == row["base"]
        assert data["line_style_changes"]["Terms"]["after"]["count"] == 2
        publish(u, "first", data)
        check = view(u)
        row.update(
            base=check["base"], expected=check["line_styles"]["Terms"], run="update"
        )
        row.pop("link")
    assert all(x["unchanged"] for x in invoke())
    spec["sizes"] = [52, 40]
    revised = invoke()
    for (u, *_), row in zip(units, rows, strict=True):
        assert view(u)["base"] == row["base"]
        assert core("turn", u)["owner"] == "free"
    publish(units[0][0], "update", revised[0])
    assert view(units[1][0])["base"] == rows[1]["base"]
    with pytest.raises(subprocess.CalledProcessError):
        invoke()
    assert view(units[1][0])["base"] == rows[1]["base"]

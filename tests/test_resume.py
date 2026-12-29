"""Two human/agent passes. Restart each preparation, approval and recovery in a blank home."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from recovery import make
from test_production import finish, turn
from test_project_save import note, session
from test_result_changes import refs

from kerkizo.api import core
from kerkizo.effects import attach
from kerkizo.formats import digest, encode, parse, render
from kerkizo.production import context, intake, pending_details, reviewed_decision


def restart(u, name, *opts):
    tools = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as home:
        env = dict(
            HOME=home,
            PATH=os.environ["PATH"],
            PYTHONDONTWRITEBYTECODE="1",
            PYTHONPATH=str(tools / "src"),
            KERKIZO_TURN=os.environ["KERKIZO_TURN"],
        )
        return subprocess.check_output(
            [sys.executable, "-B", tools / "examples/approved.py", u, name, *opts],
            env=env,
            cwd=home,
            text=True,
        )


def publish(u, name, p, mp):
    path = u / "runs" / (name + ".json")
    with path.open("xb") as f:
        f.write(encode(p))
    output = restart(u, name, "--patch", path, "--input", "inputs/media.toml")
    h = output.splitlines()[-1]
    finish(u, mp)
    plan = u / "runs" / name / "plan.json"
    assert digest(plan) == h and parse(plan.read_bytes())["patch"] == p
    assert core("turn", u)["owner"] == "free"
    turn(u, mp)
    for _ in range(2):
        restart(u, name, "--approved", h)
    assert core("history", u)[0]["patch_id"] == p["patch_id"]


def acknowledge(u, mp, name):
    h = core("handoff", u)
    core(
        "acknowledge",
        u,
        "--through",
        h["base"]["revision_id"],
        "--token",
        h["checkpoint"]["token"],
        "--name",
        name,
    )
    finish(u, mp)


def test_production_roundtrip(tmp_path, monkeypatch):
    u = make(tmp_path)
    s = session(u)
    last = s.state["tracks"][0]["cues"][-1]["cue_id"]
    s.edit(0, "edit", [last], "夜だ", 2000, 3000)
    assert s.commit()
    s = session(u)
    note(s)
    assert s.commit()
    turn(u, monkeypatch)
    first = intake(u)
    assert first["brief"]["manual"]["patches"]
    (opinion,) = first["brief"]["opinions"]
    assert not context(u, opinion["base"], opinion["entry"])["changed"]
    hand = first["brief"]["handoff"]
    old = u / hand["snapshot_file"]
    guide = Path(__file__).parents[1] / "docs/review-api.md"
    code = (
        guide.read_text()
        .split("### Inspect a saved review")[1]
        .split("```python")[1]
        .split("```")[0]
    )
    monkeypatch.setenv("UNIT", str(u))
    exec(code, {})
    target = parse(old.read_bytes())
    c = target["tracks"][1]["cues"][0]
    c["lines"][0]["text"] = "이른 아침"
    target_file = tmp_path / "target.json"
    target_file.write_bytes(encode(target))
    restart(
        u,
        "target-preview",
        "--target",
        target_file,
        "--base-sha256",
        hand["base"]["snapshot_sha256"],
    )
    p = core("diff", old, target)
    (ref,) = refs(u)
    p["issues"][0].update(reason="Edit sample wording", evidence=[ref])
    p = attach(
        u,
        "locations",
        p,
        [
            dict(
                issue=p["issues"][0]["issue_id"],
                entry=ref,
                changes=[["ko", c["cue_id"], c["cue_id"]]],
            )
        ],
    )
    publish(u, "pass1", p, monkeypatch)
    assert core("handoff", u)["blockers"]["pending"]
    acknowledge(u, monkeypatch, "pass1")
    s = session(u)
    assert s.state["tracks"][0]["cues"][2]["lines"][0]["text"] == "夜だ"
    assert s.state["tracks"][1]["cues"][0]["lines"][0]["text"] == "이른 아침"
    turn(u, monkeypatch)
    second = intake(u)
    assert not second["brief"]["opinions"] and not second["brief"]["manual"]["patches"]
    page = pending_details(u, second["brief"]["handoff"]["base"])
    assert page["total"] == len(page["items"]) and page["next_offset"] is None
    assert page["total"] == 3
    observed = {
        "이른 아침": "Verify the first edit",
        "낮": "Check remaining links and the midday translation",
        "밤": "Check revised source and timing",
    }
    selected = {}
    for row in page["evidence"]:
        value = row["cue"]["lines"][0]["text"]
        assert value in observed
        selected[row["track_id"], row["cue_id"]] = dict(
            action="reviewed",
            reason=observed[value],
            evidence=[dict(kind="agent", locator="synthetic/inspection")],
        )
    partial = reviewed_decision(u, page, dict([next(iter(selected.items()))]))
    assert len(core("preview", u, partial)["snapshot"]["pending"]) == 2
    p = reviewed_decision(u, page, selected)
    decisions = tmp_path / "decisions.json"
    decisions.write_bytes(encode({k: p[k] for k in ("issues", "base", "resolutions")}))
    restart(u, "decision-preview", "--decision", decisions)
    publish(u, "pass2", p, monkeypatch)
    assert len(core("history", u)) == 3
    assert not any(core("handoff", u)["blockers"].values())
    for t in core("open", u)["snapshot"]["tracks"]:
        out = core("final", u, t["track_id"])
        assert Path(out["file"]).read_bytes() == render(t)
    acknowledge(u, monkeypatch, "pass2")
    assert core("turn", u)["owner"] == "free"

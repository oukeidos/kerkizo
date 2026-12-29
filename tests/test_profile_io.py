from pathlib import Path

import pytest
from recovery import make, run
from test_finalization import approve

from kerkizo.api import core
from kerkizo.formats import digest


def test_profile_flow(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    approve(u, "ko")

    def inspect():
        return core("produce", u, dict(operation="inspect"))

    def apply(op, name, args):
        plan = core(
            "produce",
            u,
            dict(operation=op, base=inspect()["base"], args=args, run=name),
        )
        pub = dict(operation="publish", run=name, approved_sha256=plan["plan_sha256"])
        core("produce", u, pub)
        core("produce", u, pub)
        return plan

    first = apply(
        "presentation", "layout", dict(create=dict(body="ko"), reason="Synthetic")
    )

    def profile(cmd, fmt):
        return core(cmd, u, "--profile", "main", "--format", fmt)

    assert profile("status", "ass")["presentation_pending"]
    with pytest.raises(ValueError):
        core("final", u, "ko")
    with pytest.raises(ValueError):
        profile("final", "ass")
    apply(
        "presentation-review",
        "check",
        dict(
            decisions=inspect()["presentation_pending"],
            reason="Synthetic",
            evidence="Check display",
        ),
    )
    for fmt in ("ass", "srt"):
        result = profile("final", fmt)
        assert digest(Path(result["file"])) == first["outputs"][fmt]["sha256"]
        with pytest.raises(ValueError):
            profile("final", fmt)
    assert run("turn", u)["owner"] == "free"


def test_both_tracks_and_review_after_source_change(tmp_path, monkeypatch):
    from copy import deepcopy

    from test_finalization import edit_source
    from test_project_save import session

    from kerkizo import ass, presentation
    from kerkizo.formats import displayed, import_srt

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    core(
        "add-track",
        u,
        "--id",
        "signs",
        "--role",
        "other",
        "--language",
        "ko",
        "--content",
        "signs",
    )
    e = session(u)
    e.edit(2, "add", [], "가을", 0, 3000)
    k = e.state["tracks"][2]["cues"][0]["cue_id"]
    p = presentation.new("ko", "signs")
    p["rules"][k] = dict(
        mode="join",
        reason="First line",
        body_cue_id=e.state["tracks"][1]["cues"][0]["cue_id"],
        short_text="가",
    )
    p["evidence"][k] = "observed/synthetic"
    e.apply_edit(dict(e.state, presentation=p), [k])
    e.commit()

    def produce(op, name, **args):
        spec = dict(operation=op, run=name, base=core("open", u)["base"], args=args)
        return core("produce", u, spec)

    def check(name):
        items = core("produce", u, dict(operation="inspect"))["presentation_pending"]
        plan = produce(
            "presentation-review",
            name,
            decisions=items,
            reason="Synthetic",
            evidence="Check input",
        )
        core(
            "produce",
            u,
            dict(operation="publish", run=name, approved_sha256=plan["plan_sha256"]),
        )
        return items

    def ready():
        for tid in ["ja", "ko", "signs"]:
            if core("status", u, "--track", tid)["pending"]:
                approve(u, tid)

    ready()
    assert len(check("initial")) == 5
    assert not produce("render-check", "regions", track="ko", output_format="ass")[
        "missing"
    ]
    assert not produce("render-check", "merged", track="ko", output_format="srt")[
        "missing"
    ]
    broken = deepcopy(p)
    broken["styles"]["Label"].update(MarginV="450")
    plan = produce(
        "presentation",
        "hidden",
        profile=broken,
        reason="Missing case",
        evidence="synthetic/test",
    )
    assert produce(
        "render-check",
        "lost",
        track="ko",
        output_format="ass",
        plan="hidden",
        plan_sha256=plan["plan_sha256"],
    )["missing"] == [k]
    edit_source(u)
    with pytest.raises(ValueError):
        core("final", u, "--profile", "main", "--format", "srt")
    ready()
    changed = check("recheck")
    assert len(changed) == 3 and "srt/" + k in changed
    for fmt in ["ass", "srt"]:
        result = core("final", u, "--profile", "main", "--format", fmt)
        payload = Path(result["file"]).read_bytes()
        if fmt == "ass":
            assert len(ass.read(payload)["tracks"][1]["cues"]) == 1
        else:
            rows = import_srt(payload, "t", "ko", "other")["cues"]
            assert len(rows) == 3 and displayed(rows[0]) == "가\n아침"
    assert core("turn", u)["owner"] == "free"


def test_edit_profile_previews(tmp_path, monkeypatch):
    from test_presentation import install

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    s = install(u)
    key = s["tracks"][1]["cues"][0]["cue_id"]
    edit = dict(
        operation="edit",
        run="line",
        base=core("open", u)["base"],
        args=dict(
            track="ko",
            actions=[
                dict(action="replace", cue_id=key, text="이른 아침", reason="Synthetic")
            ],
        ),
    )
    plan = core("produce", u, edit)
    path = u / "runs/line-files"
    for fmt in ["ass", "srt"]:
        assert digest(path / ("profile." + fmt)) == plan["outputs"][fmt]["sha256"]
    publish = dict(operation="publish", run="line", approved_sha256=plan["plan_sha256"])
    preview = path / "profile.ass"
    raw = preview.read_bytes()
    preview.write_bytes(raw + b"; changed")
    with pytest.raises(ValueError, match="input changed"):
        core("produce", u, publish)
    preview.write_bytes(raw)
    core("produce", u, publish)
    assert core("turn", u)["owner"] == "free"

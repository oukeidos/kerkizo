from copy import deepcopy

import pytest
from test_projection import sample

from kerkizo import ass, projection
from kerkizo import output_review as rev
from kerkizo.formats import tracks


def imported():
    s = sample()
    raw = projection.project(s, "ass")[0]
    state = ass.read(raw)
    matches = {
        c["origin"][0]["locator"]: c["cue_id"]
        for t in state["tracks"]
        for c in t["cues"]
    }
    return state, raw, matches


def test_swap_and_confirm():
    state, raw, m = imported()
    state.pop("presentation")
    a, b = [c["origin"][0]["locator"] for c in state["tracks"][0]["cues"][:2]]
    m[a], m[b] = m[b], m[a]
    args = state, raw, "body", "signs", ["Label"], m
    with pytest.raises(ValueError, match="mapping"):
        ass.attach(*args)
    issues = ass.mapping_issues(state, ass.inspect(raw), "body", "signs", ["Label"], m)
    assert set(issues) == {a, b}
    assert set(issues[a]["warnings"]) == {"time", "text", "order"}
    confirm = {k: v["token"] for k, v in issues.items()}
    ass.attach(*args, confirmations=confirm)
    state["tracks"][0]["cues"][0]["lines"][0]["text"] = "다른 문장"
    with pytest.raises(ValueError):
        ass.attach(*args, confirmations=confirm)


def test_delete_and_relative_order():
    s, _, _ = imported()
    before = rev.dependencies(s)
    t = deepcopy(s)
    gone = tracks(t)["body"]["cues"].pop(18)["cue_id"]
    rev.adjust(s, t, [])
    assert rev.dependencies(t) == {
        k: v for k, v in before.items() if k != "ass/" + gone
    }
    t = deepcopy(s)
    order = t["presentation"]["order"]
    a, b = [tr["cues"][1]["cue_id"] for tr in s["tracks"]]
    i, j = order.index(a), order.index(b)
    order[i], order[j] = order[j], order[i]
    assert {k for k, v in rev.dependencies(t).items() if before[k] != v} == {
        "ass/" + a,
        "ass/" + b,
    }


def test_previous_approval():
    s, _, _ = imported()
    s["presentation_approvals"] = rev.dependencies(s, legacy=True)
    assert not rev.pending(s)
    t = deepcopy(s)
    tracks(t)["body"]["cues"].pop(18)
    rev.adjust(s, t, [])
    rev.transition(s, t, {})
    assert not rev.pending(t)
    assert len(t["presentation_approvals"]) == 223


def test_migrate(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from recovery import make

    from kerkizo import document, presentation
    from kerkizo.api import core
    from kerkizo.formats import import_srt

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    core(
        "add-track",
        u,
        "--id",
        "signs",
        "--role",
        "other",
        "--content",
        "signs",
        "--language",
        "ko",
    )
    s = core("open", u)["snapshot"]
    b = tracks(s)["ko"]
    t = import_srt(
        "1\n00:00:00,000 --> 00:00:03,000\n하늘\n".encode(), "t1", "ko-intro", "other"
    )
    split = dict(tracks=[dict(b, role="other"), t], links=[])
    split["tracks"][0].pop("source_track_id")
    src = u / "inputs/pair.subwork"
    src.write_bytes(
        document.serialize(
            SimpleNamespace(
                state=split, notes=[], ui=dict(zoom=12.5), media=None, missing=None
            ),
            src,
        )
    )
    p = presentation.new("ko", "t1")
    p["rules"][t["cues"][0]["cue_id"]] = dict(
        mode="join", body_cue_id=b["cues"][0]["cue_id"], reason="Synthetic"
    )
    target = dict(
        split,
        presentation=p,
        tracks=[split["tracks"][0], dict(t, language="ko", content="signs")],
    )
    for fmt in ("ass", "srt"):
        (u / ("inputs/one." + fmt)).write_bytes(projection.project(target, fmt)[0])
    args = dict(
        file="inputs/one.ass",
        merged="inputs/one.srt",
        split="inputs/pair.subwork",
        body="ko",
        screen="signs",
        reason="Switch",
    )
    op = dict(
        operation="convert-profile",
        args=args,
        run="convert",
        base=core("open", u)["base"],
    )
    result = core("produce", u, op)
    assert result["conversion"]["links"] == 3
    assert core("open", u)["snapshot"] == s
    core(
        "produce",
        u,
        dict(operation="publish", approved_sha256=result["plan_sha256"], run="convert"),
    )
    after = core("open", u)["snapshot"]
    assert after["links"] == s["links"] and tracks(after)["ko"] == b
    assert projection.project(after, "srt")[0] == (u / "inputs/one.srt").read_bytes()


def test_readability(tmp_path):
    from kerkizo import profile_io

    u = tmp_path / "units" / "demo"
    u.mkdir(parents=True)
    s = sample()
    s["presentation"]["rules"]["labels5"]["short_text"] = "가" * 20
    assert not projection.project(s, "srt")[1]["warnings"]
    (tmp_path / "project.toml").write_text(
        "[production_qa.ko]\nmax_lines=2\nmax_line_chars=18\nspeed_cps=10\n"
    )
    for fmt in ("ass", "srt"):
        report = profile_io.export(s, "main", fmt, tmp_path / ("out." + fmt), unit=u)
        assert (
            report["warnings"]
            == projection.project(s, fmt, profile_io.policy_for(s, u))[1]["warnings"]
        )
        if fmt == "srt":
            warning = next(
                w for w in report["warnings"] if w["rule"] == "max_line_chars"
            )
            assert warning["ids"] == ["labels5", "ko8"] and warning["span"] == [
                20500,
                22300,
            ]
        rules = {w["rule"] for w in report["warnings"]}
        assert (
            {"max_line_chars", "speed_cps"} if fmt == "srt" else {"combined_max_lines"}
        ) <= rules


def test_real_ink():
    from kerkizo.geometry import active, measure

    s = sample()
    p = s["presentation"]

    def inspect():
        return measure(p, active(s, 3200), 3200, 960, 540)

    assert all(
        r["box"] and not r["outside"] and not r["collision"] for r in inspect().values()
    )
    for k in ("ko1", "labels1"):
        p["events"][k] = dict(style="Main", pos=[960, 540], an=5)
    assert inspect()["ko1"]["collision"] == ["labels1"]
    p["events"]["ko1"]["pos"] = [0, 0]
    assert inspect()["ko1"]["outside"]


def test_multiple_tracks(tmp_path):
    from types import SimpleNamespace

    from kerkizo import document
    from kerkizo.formats import import_srt

    s = sample()
    t = import_srt(
        "1\n00:00:13,200 --> 00:00:14,300\nDistance\n".encode(), "street", "ko", "other"
    )
    k = t["cues"][0]["cue_id"]
    s["tracks"].append(dict(t, content="signs"))
    p = s["presentation"]
    p["extra_screens"] = ["street"]
    p["events"][k] = dict(layer=3, pos=[150, 300])
    from kerkizo.geometry import active, measure

    assert len(projection.project(s, "ass")[1]["rows"]) == 225
    for w, h in [(960, 540), (640, 480)]:
        boxes = measure(p, active(s, 13500), 13500, w, h)
        assert set(boxes) == {"ko5", "labels5", k}
        assert all(
            v["box"] and not v["collision"] and not v["outside"] for v in boxes.values()
        )
    report = projection.project(s, "ass", {"max_lines": 3})[1]
    assert any(
        w["rule"] == "combined_max_lines" and set(w["ids"]) == set(boxes)
        for w in report["warnings"]
    )
    with pytest.raises(ValueError, match="missing SRT"):
        projection.project(s, "srt")
    p["rules"][k] = dict(mode="omit", reason="Show separately")
    assert len(projection.project(s, "srt")[1]["rows"]) == 219
    path = tmp_path / "many.subwork"
    path.write_bytes(
        document.serialize(
            SimpleNamespace(state=s, notes=[], ui={}, media=None, missing=None), path
        )
    )
    d = document.read(path)[0]
    assert projection.project(d, "ass")[0] == projection.project(s, "ass")[0]
    assert "srt/" + k in rev.pending(d)
    p["extra_screens"] = ["labels"]
    with pytest.raises(ValueError):
        projection.project(s, "ass")


def test_pair_confirmation_and_omission():
    from kerkizo import migration

    s = sample()
    s["presentation"]["rules"]["labels5"] = dict(mode="omit", reason="Other output")
    merged = projection.project(s, "srt")[0]
    raw = projection.project(s, "ass")[0].replace(
        "편지 0".encode(), "편지 1".encode(), 1
    )
    del s["presentation"]

    def convert(**kwargs):
        return migration.convert(
            s, s, merged, raw, body="ko", screen="labels", **kwargs
        )

    with pytest.raises(migration.Choice, match="omit/labels5"):
        convert()
    choices = {"omit/labels5": "Other output"}
    with pytest.raises(migration.Choice, match="ass/") as problem:
        convert(choices=choices)
    assert problem.value.options == ["ko0", "ko1"]
    choices[problem.value.field] = "ko0"
    with pytest.raises(ass.MappingConfirmation) as confirmation:
        convert(choices=choices)
    issues = confirmation.value.issues
    assert list(issues.values())[0]["warnings"] == ["text"]
    target, report = convert(
        choices=choices, confirmations={k: r["token"] for k, r in issues.items()}
    )
    assert report["rules"]["labels5"]["reason"] == "Other output"
    assert projection.project(target, "srt")[0] == merged
    assert target["tracks"][0]["cues"] == s["tracks"][0]["cues"]

import pytest
from test_finalization import approve, register, require_blocked
from test_project_save import session
from test_registration import transcript

from kerkizo.api import core


def policy(u, value):
    p = u.parent.parent / "project.toml"
    p.write_text(p.read_text().split("[qa]")[0] + "\n[qa]\n" + value + "\n")


@pytest.fixture
def short(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = transcript(tmp_path)
    s = session(u)
    k = s.state["tracks"][0]["cues"][0]["cue_id"]
    s.edit(0, "edit", [k], "はい", 0, 350)
    s.commit()
    return u, k


def test_scope(short):
    u, k = short
    register(u, "ko")
    require_blocked(u, "ko", "pending")
    approve(u, "ko")
    require_blocked(u, "ja", "warnings")
    assert core("final", u, "ko")


def test_policy(short):
    u, k = short
    policy(u, "short_ms=300")
    assert core("final", u, "ja")


def spec(u, k):
    return dict(
        base=core("handoff", u)["base"],
        track="ja",
        cue_id=k,
        warning="short",
        reason="Short reply",
        evidence="00:00.000–00:00.350 Review sample line",
    )


@pytest.mark.parametrize("what", ["time", "text", "policy"])
def test_approve(short, what):
    u, k = short
    for attr in ["reason", "evidence"]:
        with pytest.raises(ValueError):
            core("qa-approve", u, dict(spec(u, k), **{attr: "  "}))
    p = core("qa-approve", u, spec(u, k))
    assert core("preview", u, p)["qa"]["warnings"] == []
    core("apply", u, p)
    assert core("final", u, "ja")
    assert core("handoff", u, "--brief")["handoff"]["blockers"]["warnings"] == 0
    if what == "policy":
        policy(u, "short_ms=450")
    else:
        s = session(u)
        s.edit(
            0,
            "edit",
            [k],
            "ええ" if what == "text" else "はい",
            0,
            360 if what == "time" else 350,
        )
        s.commit()
    require_blocked(u, "ja", "warnings")


def test_hard(short):
    u, k = short
    p = core("qa-approve", u, spec(u, k))
    policy(u, "min_ms=400")
    with pytest.raises(ValueError):
        core("apply", u, p)
    with pytest.raises(ValueError):
        core("qa-approve", u, spec(u, k))
    require_blocked(u, "ja", "warnings")
    policy(u, "short_ms=-1")
    with pytest.raises(ValueError):
        core("status", u)


def test_no_blanket_approval(short):
    u, k = short
    p = core("qa-approve", u, spec(u, k))
    p["issues"][0]["reason"] = "Content change"
    with pytest.raises(ValueError):
        core("apply", u, p)
    s = session(u)
    s.edit(0, "edit", [k], "はい", 0, 1150)
    s.commit()
    second = s.base["tracks"][0]["cues"][1]["cue_id"]
    with pytest.raises(ValueError):
        core("qa-approve", u, dict(spec(u, second), warning="overlap"))
    require_blocked(u, "ja", "warnings")


def test_other_cue_and_review(short):
    u, k = short
    core("apply", u, core("qa-approve", u, spec(u, k)))
    s = session(u)
    second = s.base["tracks"][0]["cues"][1]["cue_id"]
    s.edit(0, "edit", [second], "昼間", 1000, 2000)
    s.commit()
    from test_project_save import request

    request(u)
    assert core("status", u)["warnings"] == []
    require_blocked(u, "ja", "unprocessed")

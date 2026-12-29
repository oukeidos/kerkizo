import pytest
from recovery import make

from kerkizo.api import core
from kerkizo.formats import names, tracks
from kerkizo.production import session


def test_listen(tmp_path):
    u = make(tmp_path)
    with session(u) as w:
        a, b, _ = names(tracks(w.snapshot)["ja"]["cues"])
        item = dict(
            item_id="item",
            prompt="What do you hear?",
            cue_ids=[a],
            options=[dict(option_id="first", text="朝")],
        )
        assert w.listening([item])["items"][0]["options"] == item["options"]
        with pytest.raises(ValueError, match="reading"):
            w.listening([item], require_readings=True)
        item["options"][0]["pronunciation"] = "아사"
        other = dict(item, item_id="next", cue_ids=[b])
        preview = w.listening([item, other], pad_ms=400, require_readings=True)
        assert (
            preview["items"][0]["blind_first"]
            and preview["items"][1]["window"]["start_ms"] == 600
        )
        assert not core("open", u)["reviews"]
        assert not w.listening([item, other], send=True)["reused"]
    with session(u) as w:
        assert w.listening([item, other], send=True)["reused"]
        with pytest.raises(ValueError, match="repeated"):
            w.listening([item], pad_ms=100, send=True)
    assert (
        len(core("status", u)["unprocessed"]) == 1
        and core("handoff", u)["blockers"]["unanswered"] == 2
    )


def test_outputs(tmp_path):
    u = make(tmp_path)
    s = core("open", u)
    a = names(tracks(s["snapshot"])["ko"]["cues"])[0]

    def run(op, **args):
        return core("produce", u, dict(operation=op, base=s["base"], run=op, args=args))

    res = run("evidence", cue_id=a, frames=[320])
    assert res["frames"][0]["actual_ms"] == 320 and res["wav_ms"] == 1000
    edit = run(
        "edit",
        track="ko",
        actions=[dict(action="replace", cue_id=a, text="Hello", reason="Check")],
    )
    args = dict(track="ko", plan="edit", plan_sha256=edit["plan_sha256"])
    run("report", **args)
    assert "아침 → Hello" in (u / "runs/report/script.md").read_text()
    run("preview-media", frames=[320], **args)
    assert (u / "runs/preview-media/320.png").exists()
    assert not run("render-check", **args)["missing"]
    assert core("open", u)["base"] == s["base"]

import pytest
from recovery import make

from kerkizo.api import core
from kerkizo.formats import tracks
from kerkizo.production import session


def test_profile(tmp_path):
    u = make(tmp_path)
    k = tracks(core("open", u)["snapshot"])["ko"]["cues"][0]["cue_id"]
    with (u.parent.parent / "project.toml").open("a") as f:
        f.write(f"""
[production_qa.ko]
max_line_chars=1
forbidden=["밤"]
paired_marks=true
speed_cps=1
required_counts={{"낮"=2}}
[production_qa.ko.exceptions."{k}"]
speed_cps="Reviewed"
""")
    with session(u) as w:
        qa = w.audit("ko")
        assert qa["open_count"] == 3 and len(qa["issues"]) == 4
        assert not w.audit("ja")["issues"]
        run = w.run("verify")
        run.capture_inputs(["inputs/ja.srt"])
        path = run.save_json("report.json", qa)
        run.save_srt("preview.srt", tracks(w.snapshot)["ko"])
        with pytest.raises(ValueError):
            run.save("../../../outside", b"")
        with pytest.raises(FileExistsError):
            run.save("report.json", b"")
        assert len(run.report()["outputs"]) == 2
        path.write_bytes(b"changed")
        with pytest.raises(ValueError, match="artifact changed"):
            run.verify()


def test_pin(tmp_path):
    u = make(tmp_path)
    s = core("open", u)
    key = tracks(s["snapshot"])["ko"]["cues"][0]["cue_id"]
    result = core(
        "produce",
        u,
        dict(
            operation="edit",
            base=s["base"],
            run="test",
            args=dict(
                track="ko",
                actions=[
                    dict(action="replace", cue_id=key, text="안녕", reason="Check")
                ],
            ),
        ),
    )
    (u / result["artifacts"][0]).write_text("changed")
    with pytest.raises(ValueError, match="input changed"):
        core(
            "produce",
            u,
            dict(
                operation="publish", run="test", approved_sha256=result["plan_sha256"]
            ),
        )
    assert core("open", u)["base"] == s["base"]

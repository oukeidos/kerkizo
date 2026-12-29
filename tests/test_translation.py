import pytest
from recovery import make, run
from test_correspondence import sample

from kerkizo.api import core
from kerkizo.formats import names, tracks, window
from kerkizo.translation import build


def test_screen():
    s = sample()
    s.update(duration_ms=2000)
    opt = dict(source="s", target="ko", language="ko", candidate=True)
    with pytest.raises(ValueError, match="screen time"):
        build(s, **opt, rows=[dict(screen_id="r0", start_ms=40, text="글")])
    _, _, m = build(s, **opt, rows=[dict(screen_id="r0", text="글")])
    assert m["rows"][0]["cue"]["display"] == window(20, 200)


def test_cli_translation(tmp_path):
    u = make(tmp_path, initialize=False)
    core("start", u, core("import", u / "inputs/ja.srt", "ja", "ja", "transcript"))
    a, b, c = names(tracks(core("open", u)["snapshot"])["ja"]["cues"])

    def plan(**args):
        base = core("open", u)["base"]
        return run(
            "produce",
            u,
            dict(
                operation="translation",
                base=base,
                run=args["target"],
                args=dict(language="ko", source="ja", reason="Review", **args),
            ),
        )

    def save(result):
        return run(
            "produce",
            u,
            dict(
                operation="publish",
                run=result["mapping"]["track"],
                approved_sha256=result["plan_sha256"],
            ),
        )

    result = plan(
        target="pilot", candidate=True, rows=[dict(source_ids=[a], text="새\n날")]
    )
    save(result)
    full = plan(
        target="ko",
        sample=result["mapping"],
        rows=[dict(source_ids=[b, c], text="온종일")],
    )
    assert full["srt"].startswith("1\n00:00:00,000 --> 00:00:01,000\n새\n날")
    save(full)
    snap = core("open", u)["snapshot"]
    assert len(snap["links"]) == 2 and snap["links"][1]["source_ids"] == [b, c]
    assert len(snap["pending"]) == 2

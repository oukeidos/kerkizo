import pytest

from kerkizo.correspondence import correspondence
from kerkizo.formats import window


def sample():
    def track(tid, parts, role="candidate"):
        return dict(
            track_id=tid,
            role=role,
            cues=[
                dict(
                    cue_id=f"{tid}{i}",
                    lines=[dict(text=t)],
                    layout="plain",
                    display=window(a, b),
                )
                for i, (a, b, t) in enumerate(parts)
            ],
        )

    s = track("s", [(0, 500, "가"), (500, 900, "나"), (950, 1200, "다")], "transcript")
    s["cues"][0]["speech"] = window(0, 310)
    return dict(
        revision_id="a",
        links=[],
        tracks=[
            s,
            track("v", [(0, 310, "가"), (500, 1200, "나다")]),
            track("r", [(20, 200, "라")], "reference"),
        ],
    )


def test_bounds():
    s = sample()
    r = correspondence(s, "s", "v", reference="r")
    a, b = r["rows"]
    assert (
        a["source"][0]["speech"]["end_ms"] == 310
        and a["source"][0]["display"]["end_ms"] == 500
        and a["text_equal"]
    )
    assert b["relation"] == "merge" and b["needs_review"] and len(r["screen"]) == 1
    assert correspondence(s, "v", "s")["rows"][1]["relation"] == "split"
    s["tracks"][1]["cues"][0]["lines"][0]["text"] = "다름"
    assert correspondence(s, "s", "v")["rows"][0]["needs_review"]
    assert not s["links"]


def test_omissions():
    s = sample()
    assert (
        correspondence(s, "s", "v", omissions={"s0": "Review"})["rows"][0]["relation"]
        == "unmatched"
    )
    with pytest.raises(ValueError):
        correspondence(s, "s", "v", omissions={"s8": "Review"})
    s["links"] = [dict(source_ids=["s0"], target_ids=["v0"])]
    assert correspondence(s, "s", "v")["rows"][0]["match"] == "linked"
    with pytest.raises(ValueError):
        correspondence(s, "s", "v", omissions={"s0": "Review"})

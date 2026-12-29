import pytest
from test_ass_baseline import BODY, SIGNS, check

from kerkizo import presentation as pr
from kerkizo import projection
from kerkizo.formats import bounds, displayed, import_srt, render, sha, window


def sample():
    p = pr.new("ko", "labels")
    ts = []
    for tid, rows in [("ko", BODY), ("labels", SIGNS)]:
        t = import_srt(b"", tid, "ko", "other")
        if tid == "labels":
            t["content"] = "signs"
        for i, (a, b, text) in enumerate(rows):
            t["cues"].append(
                dict(
                    cue_id=tid + str(i),
                    display=window(a, b),
                    layout="plain",
                    lines=[dict(text=l) for l in text.splitlines()],
                )
            )
        t["srt_sha256"] = sha(render(t))
        ts.append(t)
    p["rules"]["labels0"] = dict(mode="solo", reason="Blank")
    for i in range(1, 5):
        a, b, _ = BODY[i]
        p["rules"]["labels" + str(i)] = dict(
            mode="join",
            body_cue_id="ko" + str(i),
            window_ms=[a - 100, b],
            reason="Both forms",
        )
    p["rules"]["labels5"] = dict(
        mode="join", body_cue_id="ko8", short_text="안내원", reason="Name"
    )
    return dict(tracks=ts, presentation=p, links=[])


def test_render():
    s = sample()
    raw, m = projection.project(s, "srt")
    check(
        [
            (*bounds(c), displayed(c))
            for c in import_srt(raw, "ko", "ko", "other")["cues"]
        ]
    )
    assert m["rows"][9]["ids"] == ["labels5", "ko8"]
    assert "ko8" in projection.candidates(s, "labels5")["join"]
    rule = s["presentation"]["rules"]["labels5"]
    rule.update(short_text="첫\n다음")
    with pytest.raises(ValueError, match="third"):
        projection.project(s, "srt")
    rule.update(mode="omit")
    rule.pop("body_cue_id")
    raw, report = projection.project(s, "srt")
    assert len(report["rows"]) == 219
    assert report["rows"][9]["ids"] == ["ko8"] and "편지 8" in raw.decode()


def test_overlap():
    s = sample()
    s["presentation"]["rules"]["labels5"] = dict(mode="solo", reason="Conflict")
    with pytest.raises(ValueError, match="overlap"):
        projection.project(s, "srt")

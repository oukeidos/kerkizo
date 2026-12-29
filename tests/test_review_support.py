import pytest
from recovery import make
from test_project_save import session as gui

from kerkizo.api import core
from kerkizo.formats import names, tracks
from kerkizo.production import session


def test_pending(tmp_path):
    u = make(tmp_path, initialize=False)
    core("start", u, core("import", u / "inputs/ja.srt", "ja", "ja", "transcript"))
    with session(u) as w:
        a, b, c = names(tracks(w.snapshot)["ja"]["cues"])
        result = w.translation(
            source="ja",
            target="ko",
            language="ko",
            rows=[
                dict(source_ids=[a], display_id=a, text="첫째"),
                dict(source_ids=[b], text="둘째"),
            ],
            omissions={c: "배경"},
            reason="Check",
        )
        h = w.prepare("register", result["patch"])
        w.publish("register", approved_sha256=h)
    with session(u) as w:
        m = result["mapping"]
        assert w.pending_review("ko", m)["counts"] == dict(translation=2, omission=1)
        assert w.pending_review("ko")["counts"] == dict(review=3)
        m["rows"][0]["view"] = {}
        assert w.pending_review("ko", m)["counts"]["review"] == 1
        m["rows"][0]["view"] = m["rows"][0]["sources"][0]
        m["rows"][0]["sources"] = []
        assert w.pending_review("ko", m)["counts"]["review"] == 1
        with pytest.raises(ValueError):
            w.decide("ko", [])
        p = w.decide(
            "ko",
            [
                dict(
                    cue_id=c,
                    action="omit",
                    reason="Check",
                    evidence=[dict(kind="agent", locator="review")],
                )
            ],
        )
        assert len(p["qa"]["pending"]) == 2


@pytest.mark.parametrize("kind", ["merge", "split"])
def test_suggestions(tmp_path, kind):
    u = make(tmp_path)
    g = gui(u)
    ids = names(tracks(g.state)["ko"]["cues"])
    if kind == "merge":
        g.edit(1, "merge", ids[:2], "오전")
    else:
        g.edit(1, "split", ids[:1], "아침", 500, cut=1)
    # Reproduce a pre-inheritance editor draft to exercise legacy recovery.
    children = {edge["child_id"] for edge in g.state["lineage"]["ko"]}
    g.state["links"] = [
        row for row in g.state["links"] if not children.intersection(row["target_ids"])
    ]
    g.commit()
    with session(u) as w:
        r = w.suggest_links("ko")["rows"]
        if kind == "split":
            assert len(r) == 2 and all(x["status"] == "review" for x in r)
            keys = names(tracks(w.snapshot)["ko"]["cues"])
            action = dict(
                action="restore",
                cue_id=keys[0],
                also_target_ids=[keys[1]],
                source_ids=r[0]["source_ids"],
                reason="Check split",
            )
            assert (
                w.edit("ko", [action])["patch"]["link_changes"]["add"][0]["target_ids"]
                == keys[:2]
            )
            return
        (x,) = r
        assert x["status"] == "candidate" and len(x["source_ids"]) == 2
        p = w.edit(
            "ko",
            [
                dict(
                    action="restore",
                    cue_id=x["target_id"],
                    source_ids=x["source_ids"],
                    reason="Check",
                )
            ],
        )["patch"]
        assert not p["edits"]
        h = w.prepare("restore", p)
        w.publish("restore", approved_sha256=h)
    with session(u) as w:
        assert not w.suggest_links("ko")["rows"]
        assert tracks(w.snapshot)["ko"]["cues"] == tracks(g.state)["ko"]["cues"]

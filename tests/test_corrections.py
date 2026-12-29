import pytest
from recovery import make
from test_project_save import note
from test_project_save import session as gui

from kerkizo.api import core
from kerkizo.corrections import opinion_refs
from kerkizo.formats import names, text, tracks
from kerkizo.production import session


def test_actions(tmp_path):
    u = make(tmp_path)
    s = gui(u)
    note(s)
    s.commit()
    (ref,) = opinion_refs(u)
    with session(u) as w:
        a, b, c = names(tracks(w.snapshot)["ko"]["cues"])
        result = w.edit(
            "ko",
            [
                dict(action="keep", cue_id=a, reason="Keep"),
                dict(
                    action="replace",
                    cue_id=b,
                    text="한낮",
                    reason="Context",
                    opinion=ref,
                ),
                dict(action="omit", cue_id=c, reason="Margin"),
                dict(
                    action="insert",
                    text="Sign",
                    start_ms=3100,
                    end_ms=3900,
                    reason="Screen",
                ),
            ],
        )
        h = w.prepare("change", result["patch"])
    assert len(opinion_refs_list := list(opinion_refs(u))) == 1
    with session(u) as w:
        w.publish("change", approved_sha256=h)
    assert not list(opinion_refs(u))
    saved = core("open", u)["snapshot"]
    assert list(map(text, tracks(saved)["ko"]["cues"])) == ["아침", "한낮", "Sign"]
    assert len(saved["links"]) == 2
    with session(u) as w, pytest.raises(ValueError, match="stale opinion"):
        w.edit(
            "ko",
            [
                dict(
                    action="keep", cue_id=b, reason="Keep", opinion=opinion_refs_list[0]
                )
            ],
        )


def test_noop(tmp_path):
    u = make(tmp_path)
    with session(u) as w:
        a = names(tracks(w.snapshot)["ko"]["cues"])[0]
        assert (
            w.edit("ko", [dict(action="keep", cue_id=a, reason="Check")])["patch"][
                "operation"
            ]
            == "decision"
        )
        with pytest.raises(ValueError, match="unchanged"):
            w.edit("ko", [dict(action="replace", cue_id=a, text="아침", reason="Edit")])

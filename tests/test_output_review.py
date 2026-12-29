from copy import deepcopy

import pytest
from recovery import make
from test_presentation import install
from test_projection import sample

from kerkizo import output_review as rev
from kerkizo.api import core
from kerkizo.edit import diff
from kerkizo.formats import encode
from kerkizo.protection import check_fields


def test_review(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    s = install(u)
    p = rev.decide(s, encode(s), rev.pending(s), "Check frame", "Synthetic")
    core("apply", u, p)
    s = core("open", u)["snapshot"]
    assert not rev.pending(s)
    t = deepcopy(s)
    t["tracks"][0]["cues"][0]["lines"][0]["text"] = "雪"
    core("apply", u, diff(s, encode(s), t))
    assert len(rev.pending(core("open", u)["snapshot"])) == 1
    core("apply", u, core("reverse", u))
    assert len(rev.pending(core("open", u)["snapshot"])) == 1


def test_scope():
    s = sample()
    s["presentation_approvals"] = rev.pending(s)
    t = deepcopy(s)
    t["presentation"]["styles"]["Label"]["MarginV"] = "70"
    assert all(k.startswith("ass/") for k in rev.pending(t))
    with pytest.raises(ValueError):
        check_fields(s, t, {"labels5": ["presentation"]})
    t = deepcopy(s)
    t["presentation"]["rules"]["labels5"]["short_text"] = "Name only"
    assert list(rev.pending(t)) == ["srt/labels5"]
    t = deepcopy(s)
    t["tracks"][0]["cues"][8]["lines"][0]["text"] = "바꿈"
    assert "srt/labels5" in rev.pending(t)


def test_format_specific_note(tmp_path, monkeypatch):
    from test_project_save import note, session

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    install(u)
    e = session(u)
    note(e)
    e.notes[0]["output_format"] = "srt"
    e.commit()

    def status(fmt):
        return core("status", u, "--profile", "main", "--format", fmt)

    assert status("srt")["unprocessed"]
    assert not status("ass")["unprocessed"]


def test_reverse_with_event(tmp_path, monkeypatch):
    from test_project_save import session

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    s = install(u)
    e = session(u)
    e.edit(1, "add", [], "Add", 3200, 4300)
    k = e.state["tracks"][1]["cues"][-1]["cue_id"]
    profile = deepcopy(s["presentation"])
    profile["events"][k] = dict(pos=[50, 70])
    e.apply_edit(dict(e.state, presentation=profile), [k])
    e.commit()
    e = session(u)
    e.edit(1, "delete", [k])
    e.commit()
    core("apply", u, core("reverse", u))
    restored = core("open", u)["snapshot"]
    new = restored["tracks"][1]["cues"][-1]["cue_id"]
    assert k != new and restored["presentation"]["events"][new]["pos"] == [50, 70]

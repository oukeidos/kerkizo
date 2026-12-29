"""Changes received between editor open and project publication."""

import json

import pytest
from recovery import current, make
from test_project_save import note, record, request, session

from kerkizo.api import core
from kerkizo.formats import bounds, text


@pytest.fixture
def u(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return make(tmp_path)


def change(u, pos=1, value="昼間", timing=None):
    target = core("open", u)["snapshot"]
    c = target["tracks"][0]["cues"][pos]
    if value:
        c["lines"][0]["text"] = value
    if timing:
        c["display"]["end_ms"] = timing
    core("apply", u, core("diff", current(u), target))


def local(u):
    s = session(u)
    c = s.state["tracks"][0]["cues"][0]
    s.edit(0, "edit", [c["cue_id"]], "朝だ", *bounds(c))
    return s


@pytest.mark.parametrize("path", ["close", "failed", "interrupt"])
def test_backup(u, path):
    q = request(u)
    s = local(u)
    k = s.state["tracks"][0]["cues"][0]["cue_id"]
    s.set_lock(k, "timing", True)
    record(s, q)
    note(s)
    s.ui.update(
        note="Memo",
        pending=[0, 1000, "Unapplied", False],
        selection=[k],
        reply_input={q + "/b": dict(head=None, choice=[None, None], memo="Answer")},
    )
    s.save()
    change(u)
    if path == "close":
        s.discard()
    if path == "failed":
        with pytest.raises(ValueError):
            s.commit()
        assert s.conflict.is_file()
    new = session(u)
    data = json.loads(new.conflict.read_bytes())
    assert data["state"] == s.state and data["notes"] == s.notes and data["ui"] == s.ui
    assert text(new.base["tracks"][0]["cues"][1]) == "昼間"
    assert not new.dirty()

import json
from copy import deepcopy

import pytest
from recovery import make
from test_document import new

from kerkizo import document, presentation
from kerkizo.api import core
from kerkizo.edit import diff
from kerkizo.formats import encode


def install(u):
    snap = core("open", u)["snapshot"]
    profile = presentation.new("ko")
    core("apply", u, diff(snap, encode(snap), dict(snap, presentation=profile)))
    return core("open", u)["snapshot"]


def test_project(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    s = install(u)
    target = deepcopy(s)
    target["presentation"]["styles"]["Main"]["Fontsize"] = "62"
    patch = diff(s, encode(s), target)
    assert not patch["edits"]
    core("apply", u, patch)
    assert core("open", u)["snapshot"]["tracks"] == s["tracks"]
    core("apply", u, core("reverse", u))
    assert core("open", u)["snapshot"]["presentation"] == s["presentation"]
    for change in [dict(version=2), dict(events={"missing": {}}), dict(body="absent")]:
        with pytest.raises(ValueError):
            presentation.validate(
                dict(s, presentation=dict(s["presentation"], **change))
            )


def test_v2(tmp_path, monkeypatch):
    s, _, p = new(tmp_path, monkeypatch)
    s.state["presentation"] = presentation.new(s.state["tracks"][0]["track_id"])
    assert not s.simple()
    s.write(p)
    d, _ = document.read(p)
    assert d["version"] == 2
    d["presentation"]["info"]["Title"] = "tamper"
    p.write_text(json.dumps(d))
    with pytest.raises(ValueError):
        document.read(p)

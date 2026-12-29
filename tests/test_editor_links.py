"""Active track split and merge must preserve the original correspondence."""

import pytest
from recovery import make
from test_finalization import register
from test_project_save import session
from turn_fixtures import change

from kerkizo.api import core
from kerkizo.editor.links import quote_notice
from kerkizo.formats import index, names, tracks


@pytest.fixture
def unit(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return make(tmp_path)


@pytest.mark.parametrize("i", [0, 1])
@pytest.mark.parametrize("kind", ["split", "merge"])
def test_inherit(unit, i, kind):
    s = session(unit)
    before = s.state
    a, b, c = names(before["tracks"][i]["cues"])
    x, y, z = names(before["tracks"][1 - i]["cues"])
    if kind == "merge":
        keys = s.edit(i, kind, [a, c], "첫째\n셋째")
        other = [x, z]
    else:
        keys = s.edit(i, kind, [a], "두줄", 500, cut=1)
        other = [x]
    expected = dict(source_ids=other if i else keys, target_ids=keys if i else other)
    assert expected in s.state["links"] and before["links"][1] in s.state["links"]
    assert s.state["tracks"][1 - i] == before["tracks"][1 - i]
    s.restore(False)
    assert s.state == before
    s.restore(True)
    s.edit(i, "move", [b], l=10)
    assert expected in s.state["links"]
    resumed = session(unit)
    assert resumed.commit()
    saved = core("open", unit)["snapshot"]
    assert (
        expected in saved["links"] and saved["tracks"][1 - i] == before["tracks"][1 - i]
    )
    assert core("status", unit, "--track", "ko")["pending"]


def test_chain(unit):
    register(unit, "en")
    s = session(unit)
    ja, ko, en = [names(t["cues"]) for t in s.state["tracks"]]
    a = s.edit(0, "split", ja[:1], "朝だ", 500, cut=1)
    b = s.edit(1, "split", ko[:1], "아침", 500, cut=1)
    assert dict(source_ids=a, target_ids=b) in s.state["links"]
    a = s.edit(0, "merge", a + ja[1:2], "朝だ\n昼")
    assert dict(source_ids=a, target_ids=b + ko[1:2]) in s.state["links"]
    assert dict(source_ids=a, target_ids=en[:2]) in s.state["links"]
    s.edit(1, "delete", b[:1])
    assert s.commit()
    assert dict(source_ids=a, target_ids=[b[1], ko[1]]) in session(unit).base["links"]


def test_unlinked(unit):
    change(unit, lambda snap: snap["links"].pop(0))
    s = session(unit)
    ids = names(tracks(s.state)["ko"]["cues"])
    children = s.edit(1, "split", ids[:1], "아침", 400, cut=1)
    assert not any(s.relations(s.state["links"]).get(k) for k in children)
    assert s.commit()


@pytest.mark.parametrize("quote", ["침", "아침"])
def test_quote(unit, quote):
    def annotate(snap):
        k = snap["links"][0]["target_ids"][0]
        snap["links"][0]["spans"] = [
            dict(cue_id=k, start=2 - len(quote), end=2, quote=quote)
        ]

    change(unit, annotate)
    s = session(unit)
    row = next(r for r in s.base["links"] if "spans" in r)
    ids = s.edit(1, "split", row["target_ids"], "아침", 500, cut=1)
    (link,) = s.relations(s.state["links"])[ids[1]]
    assert link["target_ids"] == ids
    if quote == "침":
        assert link["spans"] == [dict(cue_id=ids[1], start=0, end=1, quote=quote)]
        assert "carried over" in quote_notice(s.base, s.state)
    else:
        assert "spans" not in link and quote in quote_notice(s.base, s.state)
    assert s.commit()
    assert link in session(unit).base["links"]
    if quote == "침":
        (key,) = s.edit(1, "merge", ids, "아\n침")
        assert text_of_span(s.state, key) == quote
        assert s.commit()


def text_of_span(state, key):
    from kerkizo.formats import text

    (span,) = [
        v for row in state["links"] for v in row.get("spans", []) if v["cue_id"] == key
    ]
    return text(index(state)[key])[span["start"] : span["end"]]

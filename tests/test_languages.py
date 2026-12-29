import pytest
from recovery import make

from kerkizo.api import core
from kerkizo.formats import names


@pytest.fixture
def pair(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    view = core("open", u)
    a, b = view["snapshot"]["tracks"]
    return u, dict(
        base=view["base"],
        target="ko",
        source="ja",
        target_ids=names(b["cues"])[:1],
        source_ids=names(a["cues"])[:1],
        fields=["text"],
        reason="test",
    )


@pytest.mark.parametrize("field", ["text", "structure", "fragments", "breaks"])
def test_consent(pair, field):
    u, spec = pair
    spec["fields"] = [field]
    if field == "structure":
        spec.update(
            parents={spec["source_ids"][0]: spec["target_ids"]},
            remove_links=core("open", u)["snapshot"]["links"][:1],
        )
    if field == "fragments":
        spec.update(
            pieces=[dict(cue_id=spec["source_ids"][0], start=0, end=1, quote="朝")]
        )
    with pytest.raises(ValueError, match="language"):
        core("adopt", u, spec)
    with pytest.raises(ValueError):
        core("adopt", u, dict(spec, allow_cross_language=1))
    if field != "breaks":
        p = core("adopt", u, dict(spec, allow_cross_language=True))
        assert core("preview", u, p)["snapshot"]["pending"]


def test_timing(pair):
    u, spec = pair
    from test_project_save import session

    s = session(u)
    s.edit(0, "edit", spec["source_ids"], "朝", 0, 900)
    s.commit()
    p = core("adopt", u, dict(spec, base=core("open", u)["base"], fields=["timing"]))
    assert p["edits"][0]["put"][0]["lines"][0]["text"] == "아침"

import pytest

from kerkizo.editor.cue_index import CueIndex
from kerkizo.formats import window


def test_overlapping():
    spans = [(0, 100), (0, 10), (4, 9), (50, 60), (90, 130)]
    idx = CueIndex(
        [dict(cue_id=str(i), display=window(a, b)) for i, (a, b) in enumerate(spans)]
    )
    for t in range(131):
        assert list(idx.intersect(t, t + 1)) == [
            i for i, (a, b) in enumerate(spans) if a <= t < b
        ]
    assert idx.selected(["4", "missing", "1"]) == [idx.rows[i] for i in [1, 4]]


def test_incremental_blocks():
    import json

    from kerkizo.editor.draft import encode_state

    cues = [dict(cue_id=str(i), lines=[dict(text="한글")]) for i in range(500)]
    s = dict(revision_id="r", tracks=[dict(track_id="a", cues=cues)], links=[])
    raw, cache = encode_state(s, {})
    assert json.loads(raw) == s
    for i in (0, 155, 499):
        cues[i] = dict(cue_id=str(i), lines=[dict(text="수정")])
        raw, updated = encode_state(s, cache)
        assert json.loads(raw) == s
        assert sum(cache[0][pos] is updated[0][pos] for pos in cache[0]) == 3
        cache = updated


@pytest.mark.parametrize("candidates", [0, 6])
def test_translation_impact_matches_reference(tmp_path, monkeypatch, candidates):
    from copy import deepcopy

    from longform import inputs, setup

    from kerkizo.api import core
    from kerkizo.edit import apply, diff
    from kerkizo.store import load

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = setup(tmp_path, 300, inputs(tmp_path, 300), candidates=candidates)
    s, raw = load(u, "r0")
    for t in [1, 0, 7] if candidates else [1, 0]:
        for clear in (False, True):
            a = deepcopy(s)
            if clear:
                a["pending"] = []
            from kerkizo.formats import encode

            data = encode(a)
            target = deepcopy(a)
            for i in (0, 130, 299):
                target["tracks"][t]["cues"][i]["lines"][0]["text"] = "Change"
            p = diff(a, data, target)
            with monkeypatch.context() as m:
                m.delenv("KERKIZO_FULL_VERIFY", raising=False)
                result = apply(a, data, p, private_source=True)
                m.setenv("KERKIZO_FULL_VERIFY", "1")
                assert result == apply(a, data, p)
    assert core("open", u)["snapshot"] == s

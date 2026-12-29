"""Small independent oracles for edit routes and interval changes."""

from itertools import combinations

import pytest
from test_project_save import session
from test_registration import transcript
from turn_fixtures import change, keys

from kerkizo.formats import bounds, index, text, tracks


def all_pairs(snapshot):
    result = {}
    for tr in snapshot["tracks"]:
        for a, b in combinations(tr["cues"], 2):
            start = max(bounds(a)[0], bounds(b)[0])
            stop = min(bounds(a)[1], bounds(b)[1])
            if start < stop:
                result[tr["track_id"], *sorted([a["cue_id"], b["cue_id"]])] = (
                    start,
                    stop,
                )
    return result


def sample(*ranges, tid="ja"):
    return dict(
        tracks=[
            dict(
                track_id=tid,
                cues=[
                    dict(cue_id=f"{tid}{i}", display=dict(start_ms=a, end_ms=b))
                    for i, (a, b) in enumerate(ranges)
                ],
            )
        ]
    )


def test_reference_intersections():
    assert all_pairs(sample((0, 3), (1, 2), (2, 4))) == {
        ("ja", "ja0", "ja1"): (1, 2),
        ("ja", "ja0", "ja2"): (2, 3),
    }


@pytest.fixture
def u(tmp_path, monkeypatch):
    for key in ("XDG_CACHE_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(key, str(tmp_path / key))
    return transcript(tmp_path)


def test_time_facts_against_all_pairs():
    from itertools import product

    from kerkizo.intervals import analyze

    windows = list(combinations(range(5), 2))
    for intervals in product(windows, repeat=3):
        s = sample(*intervals)
        s["tracks"] += sample((0, 2), (1, 2), tid="ko")["tracks"]
        observed = analyze(s)
        assert observed.pairs == all_pairs(s)
        assert bool(observed.inversions) == any(
            a[0] > b[0] for a, b in zip(intervals, intervals[1:])
        )


def test_relation_kinds():
    from kerkizo.intervals import analyze, changes

    before = analyze(sample((0, 10), (2, 6)))
    for span, kind in [
        ((2, 6), None),
        ((3, 6), "reduced"),
        ((2, 7), "expanded"),
        ((3, 7), "shifted"),
        ((10, 12), "resolved"),
    ]:
        after = analyze(sample((0, 10), span))
        assert [c.kind for c in changes(before, after)] == ([kind] if kind else [])
    new = analyze(sample((0, 1)))
    assert next(changes(new, before)).kind == "new"


@pytest.mark.parametrize(
    "case,i,first,end",
    [("new", 1, 1000, 2250), ("nested", 1, 3000, 2250), ("reduce", 0, 1250, 1100)],
)
def test_intersection_policy(u, case, i, first, end, monkeypatch):
    from test_proposals import inspect_offer, plan, propose

    from kerkizo import offers
    from kerkizo.api import core

    if first != 1000:
        change(u, lambda x: tracks(x)["ja"]["cues"][0]["display"].update(end_ms=first))
    s = session(u)
    a = keys(s)[0]
    obj = propose(u, None, i=i, when=end)
    inspect_offer(u, obj)
    if case != "reduce":
        with pytest.raises(ValueError, match="overlap"):
            plan(u, obj)
        with monkeypatch.context() as m:
            m.setattr(offers.Review, "validate", lambda self, p, editor: p)
            patch = plan(u, obj)
        with pytest.raises(ValueError, match="overlap"):
            core("apply", u, patch)
        return
    core("apply", u, plan(u, obj))
    assert bounds(index(core("open", u)["snapshot"])[a])[1] == 1100
    with pytest.raises(ValueError, match="warnings"):
        core("final", u, "ja")


def test_fields_roundtrip():
    from copy import deepcopy

    from kerkizo.editor.session import edit_cue
    from kerkizo.protection import changed, transfer

    row = dict(
        cue_id="a",
        lines=[dict(text="x", speaker_id="s"), dict(text="y")],
        layout="dialogue",
        display=dict(start_ms=20, end_ms=80),
        speech=dict(start_ms=25, end_ms=75),
    )
    a = edit_cue(row, "a\nb", True, 20, 80)
    b = edit_cue(row, "x\ny", True, 20, 90)
    assert a["lines"][0]["speaker_id"] == "s" and a["speech"] == row["speech"]
    combined = deepcopy(row)
    transfer(combined, a, "text")
    transfer(combined, b, "timing")
    assert changed(row, combined) == {"text", "timing"}
    transfer(combined, b, "timing")
    assert changed(combined, b) == {"text"}
    transfer(combined, {**row, "speech": row["speech"]}, "timing")
    assert combined == a
    del b["speech"]
    transfer(combined, b, "timing")
    assert "speech" not in combined and "speech" in row
    combined["lines"][0]["text"] = "z"
    assert text(a) == "a\nb"

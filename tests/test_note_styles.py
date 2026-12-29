"""Shared sizes are local to a copy. Only rendered changes need another review."""

from copy import deepcopy

import pytest
from test_line_sizes import NOTE, TITLE, sized_session
from test_projection import sample

from kerkizo import document, output_review, projection
from kerkizo import presentation as pr
from kerkizo.protection import check_fields


def linked():
    s = sample()
    p = s["presentation"]
    p["events"]["labels5"] = dict(line_sizes=[38, None], pos=[100, 100])
    pr.change_styles(
        p, line_styles={"Definition": [48, 36]}, line_links={"labels5": "Definition"}
    )
    pr.validate(s)
    assert p["events"]["labels5"] == dict(line_style="Definition", pos=[100, 100])
    s["presentation_approvals"] = output_review.pending(s)
    return s


def test_impact_and_protection():
    s = linked()
    t = deepcopy(s)
    p = t["presentation"]
    pr.change_styles(p, line_styles={"Definition": [52, 40]})
    assert pr.style_usage(p) == {
        "Definition": dict(count=1, cue_ids=["labels5"], line_sizes=[52, 40])
    }
    assert projection.project(s, "srt")[0] == projection.project(t, "srt")[0]
    assert projection.project(s, "ass")[0] != projection.project(t, "ass")[0]
    assert set(output_review.pending(t)) == {
        "ass/labels5",
        *(f"ass/ko{i}" for i in range(5, 10)),
    }
    lock = {"labels5": ["presentation"]}
    with pytest.raises(ValueError, match="[Ll]ocked"):
        check_fields(s, t, lock)
    for change in [
        dict(rename_styles={"Definition": "Description"}),
        dict(line_links={"labels5": None}),
        dict(line_styles={"Definition": None}),
    ]:
        t = deepcopy(s)
        pr.change_styles(t["presentation"], **change)
        assert not output_review.pending(t)
        assert projection.project(s, "ass")[0] == projection.project(t, "ass")[0]
        with pytest.raises(ValueError, match="[Ll]ocked"):
            check_fields(s, t, lock)


def test_edit_detaches_only_changed_row(tmp_path, monkeypatch):
    session, _, path, first = sized_session(tmp_path, monkeypatch)
    (second,) = session.edit(0, "add", [], NOTE, 1100, 1900)
    p = deepcopy(session.state["presentation"])
    pr.change_styles(
        p, line_styles={"Word": [48, 36]}, line_links={first: "Word", second: "Word"}
    )
    session.apply_edit(dict(session.state, presentation=p), [first])
    session.edit(0, "edit", [first], "New heading\nNew definition", 100, 900)
    assert session.state["presentation"] == p
    session.edit(0, "edit", [first], "New heading\nAdd\nNew definition", 100, 900)
    events = session.state["presentation"]["events"]
    assert events[first] == dict(pos=[800, 80], line_sizes=[48, None, 36])
    assert events[second] == dict(line_style="Word")
    session.restore(False)
    assert session.state["presentation"] == p
    session.restore(True)
    session.write(path)
    saved, _ = document.read(path)
    assert saved["presentation"]["events"] == events
    pr.change_styles(
        saved["presentation"],
        rename_styles={"Word": "Source"},
        line_styles={"Source": [52, 40]},
    )
    assert pr.resolved(saved["presentation"], second)["line_sizes"] == [52, 40]
    assert pr.resolved(saved["presentation"], first)["line_sizes"] == [48, None, 36]
    pr.change_styles(saved["presentation"], line_styles={"Source": None})
    assert "line_styles" not in saved["presentation"]
    assert saved["presentation"]["events"][second] == dict(line_sizes=[52, 40])


def test_split_and_merge_freeze_sizes(tmp_path, monkeypatch):
    s, _, _, key = sized_session(tmp_path, monkeypatch)
    p = deepcopy(s.state["presentation"])
    pr.change_styles(
        p, line_styles={"Description": [48, 36]}, line_links={key: "Description"}
    )
    s.apply_edit(dict(s.state, presentation=p), [key])
    left, right = s.edit(0, "split", [key], NOTE, l=550, cut=len(TITLE))
    events = s.state["presentation"]["events"]
    assert events[left]["line_sizes"] == [48] and events[right]["line_sizes"] == [36]
    (merged,) = s.edit(0, "merge", [right, left], NOTE)
    assert s.state["presentation"]["events"][merged] == dict(
        pos=[800, 80], line_sizes=[48, 36]
    )
    s.restore(False)
    s.restore(False)
    assert s.state["presentation"] == p


def test_invalid_combinations_and_explicit_detach():
    s = linked()
    for args in (
        dict(line_styles={"Definition": [48]}),
        dict(line_styles={"bad\n": [48]}),
        dict(line_styles={"Definition": [None, None]}),
        dict(line_styles={"Definition": [None, False]}),
        dict(line_styles={"Definition": [12, 0]}),
        dict(line_links={"ko0": "Definition"}),
        dict(line_links={"unknown": "Definition"}),
        dict(line_links={"labels5": "unknown"}),
        dict(line_sizes={"labels5": [41, 32]}),
        dict(line_links={"ko0": None}),
        dict(rename_styles={"Definition": "Definition"}),
        dict(line_styles={"Unsubmitted": None}),
    ):
        t = deepcopy(s)
        with pytest.raises(ValueError):
            pr.change_styles(t["presentation"], **args)
            pr.validate(t)
    t = deepcopy(s)
    t["presentation"]["events"]["labels5"]["line_sizes"] = [45, 35]
    with pytest.raises(ValueError):
        pr.validate(t)
    p = s["presentation"]
    pr.change_styles(
        p, line_links={"labels5": None}, line_sizes={"labels5": [None, 35]}
    )
    pr.validate(s)
    assert p["events"]["labels5"] == dict(line_sizes=[None, 35], pos=[100, 100])
    pr.change_styles(p, line_sizes={"labels5": None})
    assert p["events"]["labels5"] == dict(pos=[100, 100])

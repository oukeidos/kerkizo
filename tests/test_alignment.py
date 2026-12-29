from alignment_cases import GROUPS, corpus

from kerkizo.formats import import_srt, names, render


def test_authored_partition_and_srt():
    for lang in ("ja", "ko"):
        for n, t in enumerate(corpus(lang)):
            raw = render(t)
            assert render(import_srt(raw, t["track_id"], lang, t["role"])) == raw
            assert names(t["cues"]) == [k for g in GROUPS for k in g[n]]
        assert GROUPS[2][1] == [] and GROUPS[3][0] == []


def test_alignment_oracle():
    from kerkizo.alignment import groups

    for lang in ("ja", "ko"):
        s = dict(tracks=corpus(lang), links=[])
        rows = groups(s, "work", "alt")
        assert [(names(r["left"]), names(r["right"])) for r in rows] == GROUPS
        assert rows[0]["relation"] == rows[4]["relation"] == "ambiguous"
        assert rows[-1]["relation"] == "suggested"
        assert not s["links"]
        s["links"] = [dict(source_ids=["work3"], target_ids=["alt3"])]
        assert groups(s, "work", "alt")[2]["relation"] == "linked"


def test_repeated_text_is_not_assigned_by_order():
    from alignment_cases import timed

    from kerkizo.alignment import groups

    a = timed("a", "ja", [(0, 100, "え"), (300, 400, "え")])
    b = timed("b", "ja", [(700, 800, "え")])
    rows = groups(dict(tracks=[a, b], links=[]), "a", "b")
    assert len(rows) == 3 and all(r["relation"] == "ambiguous" for r in rows)


def test_pages_and_filters(tmp_path, monkeypatch):
    import pytest
    from recovery import make, run

    from kerkizo.api import core

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path, initialize=False)
    core("start", u, *corpus("ja"))
    args = ("compare-tracks", u, "work", "alt")
    result = run(*args)
    ref = result["base"]["revision_id"]
    assert result["total"] == 6
    parts = [
        core(*args, "--limit", "2", "--offset", str(i), "--base", ref)
        for i in range(0, 6, 2)
    ]
    assert [x for page in parts for x in page["items"]] == result["items"]
    assert [p["next_offset"] for p in parts] == [2, 4, None]
    assert core(*args, "--kind", "unmatched", "--from-ms", "2400")["total"] == 1
    assert core(*args, "--kind", "speaker")["total"] == 0
    core("add-track", u, "--role", "transcript", "--id", "ja", "--language", "ja")
    with pytest.raises(ValueError, match="stale"):
        core(*args, "--base", ref)

from pathlib import Path

import pytest
from test_project_save import session
from test_registration import transcript

from kerkizo.api import core
from kerkizo.formats import import_srt, render


@pytest.mark.parametrize("value,end", [("はい\nいいえ", 1000), ("いいよ\nいいえ", 500)])
def test_dialogue_roundtrip(tmp_path, monkeypatch, value, end):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = transcript(tmp_path)
    s = session(u)
    key = s.base["tracks"][0]["cues"][0]["cue_id"]
    s.edit(0, "edit", [key], value, 0, end, dialogue=True)
    assert s.commit()
    orig = Path(core("final", u, "ja")["file"])
    core(
        "add-track",
        u,
        "--id",
        "ref",
        "--role",
        "reference",
        "--language",
        "ja",
        "--srt",
        orig,
    )
    view = core("open", u)
    b = view["snapshot"]["tracks"][1]["cues"][0]
    comparison = ("compare-tracks", u, "ja", "ref", "--kind")
    assert core(*comparison, "text")["items"] == []
    assert core(*comparison, "format")["items"][0]["kinds"] == ["format"]
    from kerkizo.formats import display_count

    assert (
        display_count(b)
        == display_count(view["snapshot"]["tracks"][0]["cues"][0])
        == len(value) - 1 + 4
    )
    from kerkizo.adoption import prepare

    p, preview = prepare(
        u,
        dict(
            base=view["base"],
            target="ja",
            source="ref",
            target_ids=[key],
            source_ids=[b["cue_id"]],
            fields=["text"],
            reason="Round trip",
        ),
        editor=True,
    )
    s = session(u)
    assert not preview["qa"]["warnings"]
    s._track_patch = p
    assert s.commit()
    new = Path(core("final", u, "ja")["file"])
    assert orig.read_bytes() == new.read_bytes()


@pytest.mark.parametrize(
    "plain",
    ["- Item\n- 다음", "- 12도\nGeneral", "- - Intended text\n- 둘째", "- 10 / 11"],
)
def test_plain(plain):
    raw = (
        ("\ufeff1\n00:00:00,100 --> 00:00:01,300\n" + plain + "\n")
        .replace("\n", "\r\n")
        .encode()
    )
    assert render(import_srt(raw, "a", "ko", "reference")) == raw


def test_reverse_direction():
    from kerkizo.adoption import copy_fields

    a = dict(layout="plain", lines=[dict(text="하나"), dict(text="둘")])
    b = dict(layout="dialogue", lines=[dict(text="네"), dict(text="아뇨")])
    copy_fields(a, b, ["text"])
    assert [v["text"] for v in a["lines"]] == ["- 네", "- 아뇨"]


def test_edit_and_legacy(tmp_path, monkeypatch):
    from kerkizo.formats import displayed, sha, stored_render

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = transcript(tmp_path)
    s = session(u)
    key = s.base["tracks"][0]["cues"][0]["cue_id"]
    s.edit(0, "edit", [key], "- 네\n- 아뇨", 0, 1000, dialogue=True)
    assert s.commit()
    t = s.base["tracks"][0]
    assert displayed(t["cues"][0]) == "- 네\n- 아뇨"
    old = render(t, legacy=True)
    assert old != render(t) and stored_render(dict(t, srt_sha256=sha(old))) == old
    assert Path(core("final", u, "ja")["file"]).read_bytes() == render(t)

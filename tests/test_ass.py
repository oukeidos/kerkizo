import pytest
from test_projection import sample

from kerkizo import ass, projection


def test_roundtrip():
    s = sample()
    s["presentation"]["events"]["ko0"] = dict(pos=[120, 360], an=7)
    s["presentation"]["comments"] = ["; preserved", "Comment: test"]
    s["tracks"][0]["cues"][0]["lines"][0]["text"] = "새, 도시"
    raw, m = projection.project(s, "ass")
    assert len(m["rows"]) == 224
    assert raw.count(b"Dialogue: 1,") == 6
    r = ass.read(b"\xef\xbb\xbf" + raw.replace(b"\n", b"\r\n"))
    assert projection.project(r, "ass")[0] == raw
    assert r["presentation"]["source"]["raw"].encode().startswith(b"\xef\xbb\xbf")
    assert ass.time(ass.stamp(3600123)) == 3600120
    for tag in [r"{\k50}", r"{\move(2,4,6,8)}", r"{\unknown}"]:
        bad = raw.replace(b"\\an7", tag.encode())
        assert ass.inspect(bad)["status"] == "preserve"
        with pytest.raises(ValueError):
            ass.read(bad)


@pytest.mark.parametrize("wrap", [None, "0", "1", "2", "3"])
def test_ass_wrap_style_roundtrip(wrap):
    s = sample()
    assert s["presentation"]["info"]["WrapStyle"] == "2"
    raw = projection.project(s, "ass")[0]
    header = b"WrapStyle: 2\n"
    source = raw.replace(header, f"WrapStyle: {wrap}\n".encode() if wrap else b"")
    imported = ass.read(source)
    expected = wrap if wrap is not None else "0"
    assert imported["presentation"]["info"]["WrapStyle"] == expected
    assert imported["presentation"]["source"]["raw"].encode() == source
    output = projection.project(imported, "ass")[0]
    assert output == raw.replace(header, f"WrapStyle: {expected}\n".encode())


def test_edge():
    s = sample()
    c = s["tracks"][0]["cues"][0]
    c["display"] = dict(start_ms=0, end_ms=1)
    with pytest.raises(ValueError, match="zero duration"):
        projection.project(s, "ass")
    c["display"]["end_ms"] = 500
    raw, m = projection.project(s, "ass")
    assert m["rows"][0]["ids"] != m["rows"][1]["ids"]
    assert (
        ass.inspect(raw.replace(b"Style: Label", b"Style: Main"))["status"] == "invalid"
    )


def test_session_copy(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from kerkizo.editor.session import Session

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    src = tmp_path / "in.ass"
    state = sample()
    assert state["presentation"]["info"]["Title"] == "Kerkizo"
    state["presentation"]["info"]["Title"] = "Subwork"
    raw = projection.project(state, "ass")[0]
    src.write_bytes(raw)
    args = SimpleNamespace(unit=None, media=None, audio=0, srt=[f"ko={src}"], lang="ko")
    s = Session(args)
    dest = tmp_path / "work.subwork"
    s.write(dest)
    args.document = dest
    other = Session(args)
    assert other.doc_version == 2
    assert other.state["presentation"]["info"]["Title"] == "Subwork"
    assert projection.project(other.state, "ass")[0] == raw == src.read_bytes()
    other.edit(0, "add", [], "새 자막", 1500000, 1501200)
    assert b"Dialogue" in projection.project(other.state, "ass")[0]


def test_match_and_original(tmp_path):
    from kerkizo.api import core
    from kerkizo.profile_io import export

    state = sample()
    raw = b"\xef\xbb\xbf" + projection.project(state, "ass")[0].replace(b"\n", b"\r\n")
    parsed = ass.inspect(raw)
    assert parsed["counts"]["Label"] == {"1": 6}
    with pytest.raises(ValueError, match="explicit"):
        ass.attach(state, raw, "ko", "labels", ["Label"])
    mapping = {
        str(row["line"]): item["ids"][0]
        for row, item in zip(
            parsed["events"], projection.project(state, "ass")[1]["rows"], strict=True
        )
    }
    attached = ass.attach(state, raw, "ko", "labels", ["Label"], mapping)
    assert attached["tracks"] == state["tracks"]
    with pytest.raises(ValueError, match="already"):
        ass.attach(attached, raw, "ko", "labels", ["Label"], mapping)
    out = tmp_path / "original.ass"
    export(attached, "main", "original", out)
    assert out.read_bytes() == raw
    assert core("inspect-ass", out)["sha256"] == parsed["sha256"]
    candidates = ass.compare(parsed, state, "ko")
    assert max(len(x["candidates"]) for x in candidates) == 5


def test_v1_upgrade_copy(tmp_path, monkeypatch):
    from test_document import new

    from kerkizo import presentation
    from kerkizo.api import core
    from kerkizo.editor.session import Session

    s, args, path = new(tmp_path, monkeypatch)
    s.write(path)
    old = path.read_bytes()
    args.document = path
    e = Session(args)
    e.state["presentation"] = presentation.new("t0")
    with pytest.raises(ValueError, match="new path"):
        e.write(path, e.expected)
    newpath = tmp_path / "v2.subwork"
    e.write(newpath)
    for fmt in ["ass", "srt"]:
        dest = tmp_path / ("view." + fmt)
        result = core("export-profile", newpath, "main", fmt, dest)
        assert (
            result["working_copy"]
            and dest.read_bytes() == projection.project(e.state, fmt)[0]
        )
    assert old == path.read_bytes()

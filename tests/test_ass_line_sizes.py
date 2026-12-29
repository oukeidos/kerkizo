import subprocess
from itertools import product

import pytest

from kerkizo import ass, presentation, projection
from kerkizo.formats import displayed, import_srt, window


def sample(text="가을(秋)\n바람, 구름"):
    raw = f"1\n00:00:00,000 --> 00:00:01,000\n{text}\n".encode()
    track = import_srt(raw, "body", "ko", "other")
    state = dict(tracks=[track], links=[], presentation=presentation.new("body"))
    return state, track["cues"][0]["cue_id"]


def test_sizes_roundtrip_and_edit():
    s, key = sample()
    a = dict(an=7, pos=[980, 242])
    s["presentation"]["events"][key] = a
    plain = projection.project(s, "srt")[0]
    head = r"Dialogue: 0,0:00:00.00,0:00:01.00,Main,,0,0,0,,{\an7\pos(980,242)}"
    assert projection.project(s, "ass")[0].decode().splitlines()[-1] == (
        head + r"가을(秋)\N바람, 구름"
    )
    a["line_sizes"] = [48, 36]
    raw = projection.project(s, "ass")[0]
    assert raw.count(b"Dialogue:") == 1
    assert raw.decode().splitlines()[-1] == head + r"{\fs48}가을(秋)\N{\fs36}바람, 구름"
    other = ass.read(raw)
    c = other["tracks"][0]["cues"][0]
    event = other["presentation"]["events"][c["cue_id"]]
    assert event["line_sizes"] == [48, 36]
    assert displayed(c) == "가을(秋)\n바람, 구름"
    assert projection.project(other, "srt")[0] == plain
    assert projection.project(other, "ass")[0] == raw
    event["line_sizes"][1] = 32
    assert projection.project(other, "ass")[0] == raw.replace(rb"\fs36", rb"\fs32")
    assert other["presentation"]["source"]["raw"].encode() == raw


def test_override_inheritance_and_reset():
    assert ass.decode(r"{\pos(0,1)\fs45\an8}A\NB\N{\fs}C\ND\N{\fs80}E") == (
        dict(pos=[0, 1], an=8, line_sizes=[45, 45, None, None, 80]),
        "A\nB\nC\nD\nE",
    )
    assert ass.decode(r"A\N{\fs1}B\N{\fs999}C")[0]["line_sizes"] == [None, 1, 999]
    assert ass.decode(r"A\N{\fs}B") == ({}, "A\nB")


def test_mixed_defaults_roundtrip():
    p = presentation.new("body")
    for count in range(1, 6):
        c = dict(
            layout="plain",
            display=window(110, 780),
            lines=[dict(text=f"열 {i}, 星") for i in range(count)],
        )
        for sizes in product([None, 1, 48, 999], repeat=count):
            attrs = dict(an=7, pos=[0, 10])
            if any(sizes):
                attrs["line_sizes"] = list(sizes)
            event = dict(presentation.event(p, "x", False), **attrs)
            row = ass.write(p, [(c, event)]).decode().splitlines()[-1]
            assert ass.decode(row.split(",", 9)[-1]) == (attrs, displayed(c))


def test_unsupported_sizes_preserve_original():
    s, _ = sample("A")
    template = projection.project(s, "ass")[0].removesuffix(b"A\n")
    for text in [
        r"{\fs-2}A",
        r"{\fs+3}A",
        r"{\fs4.5}A",
        r"{\fs0}A",
        r"{\fs1000}A",
        r"{\fscx50}A",
        r"{\fs48\fs36}A",
        r"{\fs48}{\fs}A",
        r"{\fs48}A{\fs36}B",
        r"A\N{\an8\fs32}B",
        r"A\N{\pos(10,12)}B",
        r"A\N{\fs36\i1}B",
        r"A\N{\fs36}",
        r"A\n{\fs32}B",
        r"A\N{\fs32B",
    ]:
        raw = template + text.encode() + b"\n"
        assert ass.inspect(raw)["status"] == "preserve", text
        with pytest.raises(ValueError):
            ass.read(raw)


def test_attach_checks_line_count():
    s, key = sample()
    s["presentation"]["events"][key] = dict(line_sizes=[None, 36])
    raw = projection.project(s, "ass")[0]
    line = str(ass.inspect(raw)["events"][0]["line"])
    target, k = sample()
    other = ass.attach(target, raw, "body", None, [], {line: k})
    assert other["tracks"] == target["tracks"]
    assert other["presentation"]["events"][k]["line_sizes"] == [None, 36]
    short, k = sample("한 줄")
    with pytest.raises(ValueError, match="line count"):
        ass.attach(short, raw, "body", None, [], {line: k})
    assert short["presentation"]["events"] == {}


def test_style_reset_in_libass(tmp_path):
    s, key = sample()
    p = s["presentation"]
    p["styles"]["Main"]["Fontsize"] = "43.25"
    p["events"][key] = dict(line_sizes=[128, None])
    raw = projection.project(s, "ass")[0]
    assert rb"\N{\fs}" in raw

    def frame(data):
        (tmp_path / "test.ass").write_bytes(data)
        return subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=black:s=960x540",
                "-vf",
                "ass=test.ass",
                "-frames:v",
                "1",
                "-pix_fmt",
                "gray",
                "-f",
                "rawvideo",
                "-",
            ],
            cwd=tmp_path,
        )

    reset = frame(raw)
    assert reset == frame(raw.replace(rb"{\fs}", rb"{\fs43.25}"))
    assert reset != frame(raw.replace(rb"{\fs}", b""))


def test_reject_ambiguous_line_separators():
    s, key = sample()
    s["presentation"]["events"][key] = dict(line_sizes=[48, 36])
    for ch in "\v\f\x1c\x1d\x1e\x85\u2028\u2029":
        s["tracks"][0]["cues"][0]["lines"][0]["text"] = "A" + ch + "B"
        with pytest.raises(ValueError, match="unsupported line break"):
            projection.project(s, "ass")

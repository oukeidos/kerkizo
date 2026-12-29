"""Synthetic 0.3 files. Never use a model or a production unit."""

import json
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import pytest

from kerkizo.segmentwright import (
    ALIGNMENT,
    INTEGRATED,
    SPEAKERS,
    TRANSCRIPT,
    inspect_integrated,
    parse,
)
from kerkizo.timeline import align_report, read_rows


@pytest.fixture
def export():
    src = dict(
        version=1,
        language="ja",
        chunks=[
            dict(id="empty", start=0, end=1.25, text=""),
            dict(id="abc", start=1.25, end=4, text="おはよう\nはい\n朝だ"),
        ],
    )
    cue = dict(
        start_ms=100,
        end_ms=950,
        lines=["おはよう", "はい"],
        speaker_count=2,
        best_guess=2,
        two_speaker_score=0.9,
        needs_review=False,
    )
    last = dict(
        start_ms=1000,
        end_ms=1700,
        lines=["朝だ"],
        speaker_count=None,
        needs_review=True,
    )
    engine = dict(model="ja-integrated", version="1.0.0")
    data = dict(
        schema=INTEGRATED,
        engine=engine,
        chunks=[
            dict(chunk_id="empty", offset_ms=0, cues=[]),
            dict(chunk_id="abc", offset_ms=1250, cues=[cue, last], fallback=True),
        ],
    )
    speakers = dict(
        schema=SPEAKERS,
        engine=engine,
        cues=[
            dict(cue, index=1, chunk_id="abc", start_ms=1350, end_ms=2200),
            dict(
                last,
                index=2,
                chunk_id="abc",
                start_ms=2250,
                end_ms=2950,
                needs_review=None,
                timing_warning="no_speech_overlap",
            ),
        ],
    )
    srt = "1\n00:00:01,350 --> 00:00:02,200\n- おはよう\n- はい\n\n2\n00:00:02,250 --> 00:00:02,950\n朝だ\n".encode()
    return src, data, speakers, srt


def test_analysis(export, tmp_path):
    src, data, speakers, srt = export
    before = deepcopy(export)
    report = inspect_integrated(*export)
    assert report["layout_changes"] == [
        dict(chunk_id="abc", input_lines=3, output_cues=2)
    ]
    a, b = report["review"]
    assert a["flags"] == ["two_speakers", "fallback"] and a["text"] == "おはよう\nはい"
    assert b["flags"] == ["no_speech_overlap", "fallback"] and b["needs_review"] is None
    assert inspect_integrated(src, data, speakers, srt.replace(b"- ", b"")) == report
    assert before == export
    files = []
    for i, doc in enumerate(export):
        f = tmp_path / str(i)
        f.write_bytes(doc if isinstance(doc, bytes) else json.dumps(doc).encode())
        files.append(f)
    examples = Path(__file__).parents[1] / "examples"
    out = subprocess.check_output(
        [sys.executable, examples / "check_alignment.py", *files]
    )
    assert json.loads(out) == report
    out = subprocess.check_output(
        [
            sys.executable,
            examples / "timeline.py",
            files[0],
            files[2],
            "--aligned",
            files[1],
        ]
    )
    group = dict(left=[1], right=[0, 1], text_equal=True, relation="split")
    assert json.loads(out)["alignment"]["groups"] == [group]
    assert json.loads(out)["transcripts"][0]["groups"] == [group]


def test_input_formats(export):
    src, data, speakers, _ = export
    assert read_rows(src) == read_rows(dict(src, schema=TRANSCRIPT))
    with pytest.raises(ValueError, match="complete Segmentwright"):
        read_rows(speakers["cues"])
    assert read_rows(data)[0]["start_ms"] == read_rows(speakers)[0]["start_ms"] == 1350
    assert read_rows(
        dict(
            schema=ALIGNMENT,
            chunks=[
                dict(
                    backend="integrated",
                    chunk_id=c["chunk_id"],
                    offset_ms=c["offset_ms"],
                    segmentation=c,
                )
                for c in data["chunks"]
            ],
        )
    ) == read_rows(data)
    direct = dict(
        schema=ALIGNMENT,
        chunks=[
            dict(
                chunk_id="ABC",
                offset_sec=1.25,
                schema="segmentwright.timestamp_alignment.v1",
                records=[dict(line="おはよう", new=[1.36, 2.5])],
            )
        ],
    )
    assert read_rows(direct)[0]["start_ms"] == 1360
    src["chunks"][1]["text"] = "昼"
    assert align_report(read_rows(data), read_rows(src))["groups"] == [
        dict(left=[0, 1], right=[1], text_equal=False, relation="merge")
    ]
    for d in (src, data, speakers, direct):
        with pytest.raises(ValueError):
            read_rows(d, 1250)
        with pytest.raises(ValueError):
            read_rows(dict(d, schema="segmentwright.unknown.v2"))


def test_uncertain(export):
    src, data, speakers, srt = export
    for c in (data["chunks"][1]["cues"][0], speakers["cues"][0]):
        c.update(speaker_count=None, needs_review=True, two_speaker_score=0.51)
    with pytest.raises(ValueError, match="SRT text"):
        inspect_integrated(*export)
    r = inspect_integrated(src, data, speakers, srt.replace(b"- ", b""))
    assert r["review"][0]["flags"] == ["speaker_uncertain", "fallback"]


@pytest.mark.parametrize(
    "case",
    [
        "offset",
        "time",
        "text",
        "srt",
        "count",
        "index",
        "version",
        "bool",
        "id",
        "lines",
        "duplicate",
        "language",
    ],
)
def test_inconsistent_export(export, case):
    src, data, speakers, srt = export
    a = data["chunks"][1]
    b = speakers["cues"][0]
    if case == "offset":
        a["offset_ms"] += 1
    if case == "time":
        b["start_ms"] += 1
    if case == "text":
        src["chunks"][1]["text"] = "違う"
    if case == "srt":
        srt = srt.replace(b"350", b"351")
    if case == "count":
        speakers["cues"].pop()
    if case == "index":
        b["index"] = 2
    if case == "version":
        src["version"] = 2
    if case == "bool":
        b["speaker_count"] = True
    if case == "id":
        b["chunk_id"] = "wrong"
    if case == "lines":
        b["lines"] = []
    if case == "duplicate":
        a["chunk_id"] = "empty"
    if case == "language":
        src["language"] = "en"
    with pytest.raises(ValueError):
        inspect_integrated(src, data, speakers, srt)


@pytest.mark.parametrize("raw", ['{"a":1,"a":2}', "NaN", "1e400"])
def test_invalid_json(raw):
    with pytest.raises(ValueError):
        parse(raw)


def test_offsets_and_changed_breaks(export):
    src, data, speakers, srt = export
    chunk = data["chunks"][1]
    chunk["clock"] = [[0, 6, 4, 100, 950], [6, 8, 0, 1000, 1700]]
    chunk["F4"] = [[0, 6, 4, 120, 950], [6, 8, 0, 1000, 1700]]
    assert inspect_integrated(*export)["connected_changes"] == 1
    chunk["cues"][0].update(i=0, j=6, p=3)
    with pytest.raises(ValueError, match="character offsets"):
        inspect_integrated(*export)
    base = read_rows(speakers)
    other = deepcopy(base)
    other[0]["text"] = base[0]["text"].replace("\n", "")
    assert align_report(base, other)["rows"][0]["flags"] == ["breaks"]


def test_explicit_chunk_merge(export):
    src, data, speakers, srt = export
    src["chunks"][1:] = [
        dict(id="abc", start=1.25, end=1.5, text="おはよう"),
        dict(id="def", start=1.5, end=4, text="はい\n朝だ"),
    ]
    log = dict(
        original_count=3,
        effective_count=2,
        merges=[
            dict(
                id="abc",
                sources=[
                    dict(id="abc", start=1.25, end=1.5, characters=4),
                    dict(id="def", start=1.5, end=4, characters=4),
                ],
            )
        ],
    )
    with pytest.raises(ValueError, match="count"):
        inspect_integrated(*export)
    assert inspect_integrated(*export, merges=log)["merged_groups"] == [
        dict(id="abc", sources=["abc", "def"])
    ]
    log["merges"][0]["sources"][1]["start"] = 1.6
    with pytest.raises(ValueError, match="merge source"):
        inspect_integrated(*export, merges=log)

import json
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

from recovery import current, make

from kerkizo.api import core
from kerkizo.timeline import align_report, linked, read_rows


def test_report(tmp_path):
    base = [dict(start=i, end=i + 0.8, text="네") for i in range(4)]
    other = [
        dict(start_ms=0, end_ms=560, word="예"),
        dict(start_ms=1050, end_ms=2550, word="네"),
        dict(start_ms=5000, end_ms=6000, word="Add"),
    ]
    for label in ("screen", "song", "noise"):
        base.append(dict(start=6, end=7, text=label, kind=label))
    r = align_report(read_rows(base), read_rows({"words": other}))
    assert len(r["excluded"]) == 3
    assert [i["flags"] for i in r["rows"]] == [
        ["text", "boundary"],
        ["ambiguous"],
        ["ambiguous"],
        ["missing"],
        ["only_other"],
    ]
    assert r["rows"][0]["delta_ms"] == [0, -240]
    assert read_rows(base, 125)[0]["start_ms"] == 125
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(json.dumps(base))
    b.write_text(json.dumps(other))
    u = make(tmp_path)
    s = core("open", u)["snapshot"]
    k = s["tracks"][1]["cues"][0]["cue_id"]
    res = json.loads(
        subprocess.check_output(
            [
                sys.executable,
                Path(__file__).parents[1] / "examples/timeline.py",
                a,
                b,
                a,
                "--aligned",
                b,
                "--snapshot",
                current(u),
                "--manual",
                k,
            ]
        )
    )
    assert res["translation"][0]["manual"] and len(res["transcripts"]) == 2
    assert res["alignment"]["rows"][0]["delta_ms"] == [0, -240]
    s["tracks"][1]["cues"][0]["display"]["end_ms"] = 150
    saved = deepcopy(s)
    row = linked(s, qa=dict(speed_cps=10))[0]
    assert (
        row["speed_warning"]
        and row["delta_ms"] == [0, -850]
        and row["timing"] == "inspect"
    )
    assert linked(s, kinds={k: "song"})[0]["timing"] == "separate"
    assert linked(s, manual=[k])[0]["timing"] == "manual"
    assert s == saved

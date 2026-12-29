from copy import deepcopy
from itertools import product
from pathlib import Path

import pytest

from kerkizo.api import core
from kerkizo.edit import apply, diff
from kerkizo.formats import (
    canonical,
    document,
    encode,
    import_srt,
    index,
    parse,
    render,
    sha,
    validate,
)

ROOT = Path(__file__).parent / "fixtures/v3"


@pytest.mark.parametrize(
    "bom,newline,end", list(product(("", "\ufeff"), ("\n", "\r\n"), range(3)))
)
def test_srt(bom, newline, end):
    raw = (
        bom
        + newline.join(
            ["1", "00:00:00,000 --> 00:00:01,000", "받침 é 中文 عربي 🌏", "行"]
        )
        + newline * end
    ).encode()
    assert render(import_srt(raw, "t", "ko", "other")) == raw


def test_documents():
    q = ROOT / "review"
    assert core("review", q / "snapshot.json", q / "request.json", q / "response2.json")
    assert core(
        "receipt",
        *(
            q / name
            for name in (
                "snapshot.json",
                "patch.json",
                "result.json",
                "qa.txt",
                "receipt.json",
            )
        ),
    )
    with pytest.raises(ValueError):
        parse(b'{"a":1,"\\u0061":2}')
    with pytest.raises(ValueError):
        core(
            "review",
            q / "snapshot.json",
            (q / "request.json").read_bytes() + b" ",
            q / "response2.json",
        )
    s = parse((q / "snapshot.json").read_bytes())
    for key in ("schema", "hash", "range", "id"):
        bad = deepcopy(s)
        t = bad["tracks"][0]
        if key == "schema":
            bad["schema"] = "subwork.snapshot.v2"
        if key == "hash":
            t["srt_sha256"] = "0" * 64
        if key == "range":
            t["cues"][0]["display"]["end_ms"] = 0
        if key == "id":
            t["cues"][1]["cue_id"] = t["cues"][0]["cue_id"]
        with pytest.raises(ValueError):
            validate(bad, "snapshot")
    assert (Path(__file__).parents[1] / "schemas/v3.schema.json").read_bytes() == (
        Path(__file__).parents[1] / "src/kerkizo/v3.schema.json"
    ).read_bytes()


@pytest.mark.parametrize("folder", [ROOT, ROOT / "replace"])
def test_replay(folder):
    raw = (folder / "initial.json").read_bytes()
    ever = set()
    for line in (folder / "chain.jsonl").read_bytes().splitlines():
        s = document(raw, "snapshot")
        ever.update(index(s))
        raw = encode(apply(s, raw, parse(line), ever))
    assert raw == (folder / "final.json").read_bytes()
    if folder == ROOT:
        assert not core("simulate", raw, folder / "reconfirm.json")["pending"]


def test_loss():
    result = core("simulate", ROOT / "review/snapshot.json", ROOT / "loss/delete.json")
    assert encode(result) == (ROOT / "loss/pending.json").read_bytes()
    assert not core("simulate", result, ROOT / "loss/omit.json")["pending"]


def small_states():
    original = parse((ROOT / "review/snapshot.json").read_bytes())
    for pair in product([[], [0], [1], [0, 1], [1, 0]], repeat=2):
        s = deepcopy(original)
        for t, seq in zip(s["tracks"], pair):
            t["cues"] = [
                dict(t["cues"][i], display=dict(start_ms=0, end_ms=500)) for i in seq
            ]
            t["srt_sha256"] = sha(render(t))
        edges = [
            dict(source_ids=[x["cue_id"]], target_ids=[y["cue_id"]])
            for x, y in product(*(t["cues"] for t in s["tracks"]))
        ]
        for mask in range(1 << len(edges)):
            yield validate(
                dict(s, links=[l for i, l in enumerate(edges) if mask & (1 << i)]),
                "snapshot",
            )


def transition(s, t):
    raw = encode(s)
    if s == t:
        with pytest.raises(ValueError, match="no change"):
            diff(s, raw, t)
        return s
    p = diff(s, raw, t)
    out = apply(s, raw, p)
    assert out["tracks"] == t["tracks"]
    assert sorted(map(canonical, out["links"])) == sorted(map(canonical, t["links"]))
    p["edits"].reverse()
    assert encode(apply(s, raw, p)) == encode(out)
    assert encode(s) == raw
    return out


def test_all_state_pairs():
    states = list(small_states())
    assert len(states) == 113
    for s, t in product(states, repeat=2):
        transition(s, t)


def test_seeded_changes():
    initial = list(small_states())[-1]
    for seed in range(16):
        x = seed
        s = initial
        for _ in range(100):
            x = (x * 6364136223846793005 + 1) % (2**64)
            t = deepcopy(s)
            track = t["tracks"][x % 2]
            track["cues"][0]["lines"][0]["text"] = f"한{x}"
            track["srt_sha256"] = sha(render(track))
            s = transition(s, t)

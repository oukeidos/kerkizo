"""Compare actual CLI output sizes on 1,600 pairs and ten human edits."""

import json
import statistics
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

from io_meter import sandbox
from longform import emit, inputs, setup

from kerkizo.editor.session import Session
from kerkizo.formats import sha


def read(unit, *args):
    start = time.perf_counter()
    raw = subprocess.check_output(
        [Path(sys.executable).with_name("kerkizo"), args[0], unit, *args[1:]]
    )
    ms = round((time.perf_counter() - start) * 1000, 3)
    return json.loads(raw), ms, len(raw), sha(raw)


with sandbox() as root:
    u = setup(root, 1600, inputs(root, 1600))
    s = Session(SimpleNamespace(unit=u, media=None, audio=0))
    for i in range(10):
        key = s.state["tracks"][1]["cues"][i]["cue_id"]
        s.edit(1, "edit", [key], f"대사수정 {i}", i * 3000, i * 3000 + 2000)
        assert s.commit()
    simple, _, size, _ = read(u, "handoff")
    emit(simple=size)
    timings = {False: [], True: []}
    sizes = {}
    outputs = {}
    for trial in range(5):
        for short in [True, False] if trial % 2 else [False, True]:
            args = ("--brief",) if short else ("--context", "--human-changes")
            result, ms, size, digest = read(u, "handoff", *args)
            assert result == outputs.setdefault(short, result)
            assert size == sizes.setdefault(short, size)
            timings[short].append(ms)
            emit(trial=trial, brief=short, ms=ms, bytes=size, sha=digest)
    full, brief = outputs[False], outputs[True]
    assert brief["handoff"] == full["handoff"] == simple
    manual = full["changes"]
    assert brief["manual"] == {k: manual[k] for k in ["since", "counts", "patches"]}
    assert len(brief["manual"]["patches"]) == 10
    assert not brief["opinions"] and brief["pending_summary"]["ko"]["total"] == 1600
    assert sizes[True] < sizes[False] / 10
    offset = 0
    combined = []
    while offset is not None:
        page = read(
            u,
            "pending",
            "--track",
            "ko",
            "--offset",
            str(offset),
            "--limit",
            "500",
            "--base",
            simple["base"]["revision_id"],
        )[0]
        combined.extend(page["items"])
        offset = page["next_offset"]
    assert combined == manual["pending"] == full["status"]["pending"]
    emit(
        reconstructed=len(combined),
        full=sizes[False],
        brief=sizes[True],
        full_ms=statistics.median(timings[False]),
        brief_ms=statistics.median(timings[True]),
    )

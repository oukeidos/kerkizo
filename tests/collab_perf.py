"""End-to-end editor and track comparison on generated long projects."""

import resource
import sys

from io_meter import sandbox, stats
from longform import emit, inputs, measure, setup
from recovery import run
from test_project_save import session

from kerkizo.api import core
from kerkizo.formats import encode


def case(n, k, history):
    with sandbox() as root:
        unit = setup(root, n, inputs(root, n), candidates=k - 2)
        s = session(unit)
        edits = []
        saves = []
        for count in range(history + 1):
            if count in (0, 10, 100, history):
                simple, elapsed = measure(core, "handoff", unit)
                brief, ms = measure(core, "handoff", unit, "--brief")
                assert brief["handoff"] == simple
                repeat = []
                for _ in range(5):
                    reread, latency = measure(core, "handoff", unit, "--brief")
                    assert reread == brief
                    repeat.append(latency)
                output, cli = measure(run, "handoff", unit)
                assert output == simple
                compare, duration = measure(
                    core,
                    "compare-tracks",
                    unit,
                    "ja",
                    "sample-0" if k > 2 else "ko",
                    "--kind",
                    "all",
                )
                assert compare["total"] == n
                emit(
                    n=n,
                    tracks=k,
                    history=count,
                    compare=duration,
                    handoff=elapsed,
                    brief=ms,
                    repeated=stats(repeat),
                    cli=cli,
                    brief_bytes=len(encode(brief)),
                    unit_bytes=sum(
                        p.stat().st_size for p in unit.rglob("*") if p.is_file()
                    ),
                    rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                    edit=stats(edits) if edits else None,
                    save=stats(saves) if saves else None,
                )
            if count == history:
                break
            j = count % n
            key = s.state["tracks"][1]["cues"][j]["cue_id"]
            edits.append(
                measure(
                    s.edit, 1, "edit", [key], f"수정 {count}", j * 3000, j * 3000 + 2000
                )[1]
            )
            saved, delay = measure(s.commit)
            assert saved
            saves.append(delay)


if __name__ == "__main__":
    for spec in sys.argv[1:] or ["100x2x100", "1600x4x10", "3000x8x10"]:
        case(*map(int, spec.split("x")))

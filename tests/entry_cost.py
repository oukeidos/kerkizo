"""Compare two CLI processes and a single handoff. All inputs are temporary."""

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
from types import SimpleNamespace

from io_meter import sandbox
from io_reviews import seed
from longform import emit, inputs, setup

from kerkizo.editor.session import Session
from kerkizo.store import load

# Keep JSON on stdout and count completed full media digests in each CLI.
DRIVER = """
import sys
from kerkizo import cli, store
original = store.digest
def counted(path):
    result = original(path)
    print("media-read", file=sys.stderr)
    return result
store.digest = counted
sys.exit(cli.main())
"""


def invoke(u, cache, combined):
    cold = not cache.exists()
    reads = 0

    def command(op, *args):
        nonlocal reads
        proc = subprocess.run(
            [sys.executable, "-B", "-c", DRIVER, op, u, *args],
            env=dict(os.environ, XDG_CACHE_HOME=str(cache)),
            capture_output=True,
        )
        assert not proc.returncode, proc.stderr.decode()
        reads += proc.stderr.splitlines().count(b"media-read")
        return json.loads(proc.stdout)

    start = time.perf_counter()
    if combined:
        result = command("handoff", "--context", "--human-changes")
    else:
        result = command("handoff", "--context")
        result["changes"] = command(
            "changes", "--since-last-handoff", "--actor", "human"
        )
    elapsed = round((time.perf_counter() - start) * 1000, 2)
    assert result["changes"]["base"] == result["handoff"]["base"]
    assert result["changes"]["checkpoint"] == result["handoff"]["checkpoint"]
    assert reads == (
        (1 if combined else 2) if os.getenv("KERKIZO_FULL_VERIFY") else int(cold)
    )
    return result, elapsed, reads


def bench(n, count, repeat):
    assert 1 <= count < n and repeat > 0
    with sandbox() as root:
        u = setup(root, n, inputs(root, n))
        editor = Session(SimpleNamespace(unit=u, media=None, audio=0))
        cues = editor.state["tracks"][1]["cues"]
        for i in range(count):
            editor.edit(
                1, "edit", [cues[i]["cue_id"]], f"수정 {i}", i * 3000, i * 3000 + 2000
            )
            if i == count - 1:
                editor.set_lock(cues[-1]["cue_id"], "text", True)
            assert editor.commit()
        seed(u, *load(u, editor.base["revision_id"]), 0)
        emit(cues=n, history=count, bytes=(root / "silent.mkv").stat().st_size)
        samples = {}
        expected = None
        for trial in range(repeat):
            for warm in (False, True):
                for combined in [True, False] if trial % 2 else [False, True]:
                    cache = root / f"trial-{trial}-{combined}"
                    result, elapsed, reads = invoke(u, cache, combined)
                    if expected is None:
                        expected = result
                        assert (
                            result["handoff"]["answers"] and result["handoff"]["locks"]
                        )
                        assert result["comments"] and result["notices"]
                        assert len(result["changes"]["patches"]) == count
                    assert result == expected
                    samples.setdefault((warm, combined), []).append(elapsed)
                    emit(
                        trial=trial,
                        warm=warm,
                        combined=combined,
                        ms=elapsed,
                        reads=reads,
                        equal=True,
                    )
        for (warm, combined), values in samples.items():
            emit(warm=warm, combined=combined, median_ms=statistics.median(values))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cues", type=int, default=1600)
    parser.add_argument("--history", type=int, default=10)
    parser.add_argument("--repeat", type=int, default=3)
    opts = parser.parse_args()
    bench(opts.cues, opts.history, opts.repeat)

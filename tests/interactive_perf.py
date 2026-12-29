"""Reproducible mixed workload. Run profile separately from normal samples."""

import argparse
import cProfile
import gc
import math
import pstats
import resource
import time
from types import SimpleNamespace

from io_meter import sandbox, stats
from io_reviews import seed
from longform import emit, inputs, measure, setup
from recovery import run

from kerkizo.api import core
from kerkizo.editor.session import Session
from kerkizo.formats import digest
from kerkizo.store import load


def sample(n, count, groups, profile):
    with sandbox() as root:
        files = inputs(root, n)
        emit(n=n, sha=[digest(p) for p in files])
        unit = setup(root, n, files)
        snap, raw = load(unit, "r0")
        for i in range(groups):
            seed(unit, snap, raw, i)
        session, opened = measure(
            Session, SimpleNamespace(unit=unit, media=None, audio=0, desktop=True)
        )
        emit(n=n, groups=groups, opened=opened)
        series = {k: [] for k in ("prepare", "apply", "draft", "save")}
        pauses = []

        def observe(phase, info):
            nonlocal start
            if phase == "start":
                start = time.perf_counter()
            elif start:
                pauses.append((time.perf_counter() - start) * 1000)

        start = None
        gc.callbacks.append(observe)
        try:
            for i in range(count):
                j = (i * 37) % n
                key = session.state["tracks"][1]["cues"][j]["cue_id"]
                plan, pt = measure(
                    session.prepare_edit,
                    1,
                    "edit",
                    [key],
                    f"교정 {i}",
                    j * 3000,
                    j * 3000 + 2000,
                )
                _, at = measure(lambda: session.apply_edit(*plan, persist=False))
                _, dt = measure(session.save)
                ok, st = measure(session.commit)
                assert ok
                for name, value in zip(series, [pt, at, dt, st]):
                    series[name].append(value)
                if i + 1 in (1, 10, 50, 100, 300, count):
                    h, ht = measure(core, "handoff", unit)
                    cli, ct = measure(run, "handoff", unit)
                    assert cli == h and len(h["answers"]) == groups
                    emit(
                        i=i + 1,
                        n=n,
                        save=st,
                        prepare=pt,
                        draft=dt,
                        handoff=ht,
                        cli=ct,
                        rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                    )
        finally:
            gc.callbacks.remove(observe)
            session.lease.close()
        for name, vals in series.items():
            emit(
                n=n,
                groups=groups,
                case=name,
                ms={**stats(vals), "p99": sorted(vals)[math.ceil(0.99 * count) - 1]},
            )
        emit(n=n, gc_ms=stats(pauses) if pauses else None)
        if profile:
            session.edit(
                1,
                "edit",
                [session.state["tracks"][1]["cues"][0]["cue_id"]],
                "마지막",
                0,
                2000,
            )
            pr = cProfile.Profile()
            pr.runcall(session.commit)
            for order in ["cumulative", "time"]:
                pstats.Stats(pr).strip_dirs().sort_stats(order).print_stats(35)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("n", type=int)
    p.add_argument("count", type=int)
    p.add_argument("groups", type=int)
    p.add_argument("--profile", action="store_true")
    a = p.parse_args()
    sample(a.n, a.count, a.groups, a.profile)

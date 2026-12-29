"""Linux process counters for isolated synthetic experiments. Never log paths."""

import json
import math
import os
import resource
import statistics
import sys
import tempfile
import time
from collections import Counter
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def sandbox(parent=None):
    previous = os.environ.copy()
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        root = Path(tmp)
        try:
            for env, folder in [
                ("XDG_CACHE_HOME", "cache"),
                ("XDG_CONFIG_HOME", "config"),
                ("XDG_STATE_HOME", "state"),
                ("TMPDIR", "tmp"),
            ]:
                (root / folder).mkdir(mode=0o700)
                os.environ[env] = str(root / folder)
            old = tempfile.tempdir
            tempfile.tempdir = str(root / "tmp")
            try:
                yield root
            finally:
                tempfile.tempdir = old
        finally:
            os.environ.clear()
            os.environ.update(previous)


def emit(**data):
    print(json.dumps(data, ensure_ascii=False, allow_nan=False), flush=True)


def stats(values):
    ordered = sorted(values)
    n = len(ordered)
    return dict(
        n=n,
        mean=round(statistics.mean(ordered), 3),
        median=round(statistics.median(ordered), 3),
        p95=round(ordered[math.ceil(n * 0.95) - 1], 3),
        maximum=round(ordered[-1], 3),
    )


def counters():
    fields = Path("/proc/self/io").read_text().splitlines()
    return {k.rstrip(":"): int(v) for k, v in (line.split() for line in fields)}


def cpu():
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    return time.process_time() + children.ru_utime + children.ru_stime


class Meter:
    def __init__(self):
        self.rows = {}
        self.events = Counter()
        self.active = False
        sys.addaudithook(self.audit)

    def audit(self, event, args):
        if self.active and event in {
            "open",
            "os.rename",
            "os.remove",
            "os.link",
            "os.scandir",
            "os.listdir",
            "subprocess.Popen",
            "fcntl.flock",
            "os.mkdir",
        }:
            self.events[event] += 1

    def sample(self, name, fn, *args, **kwargs):
        assert not self.active
        self.events.clear()
        before = counters()
        start_cpu = cpu()
        self.active = True
        start = time.perf_counter_ns()
        try:
            result = fn(*args, **kwargs)
        finally:
            elapsed = (time.perf_counter_ns() - start) / 1e6
            self.active = False
        used = cpu() - start_cpu
        after = counters()
        item = {k: after[k] - v for k, v in before.items()}
        item.update(
            ms=elapsed,
            cpu_ms=used * 1000,
            events=dict(self.events),
            rss_kib=int(Path("/proc/self/statm").read_text().split()[1])
            * os.sysconf("SC_PAGE_SIZE")
            // 1024,
        )
        self.rows.setdefault(name, []).append(item)
        return result

    def report(self, **context):
        for name, rows in self.rows.items():
            total = Counter()
            for row in rows:
                total.update(row["events"])
            emit(
                case=name,
                **context,
                ms=stats([r["ms"] for r in rows]),
                cpu_ms=round(sum(r["cpu_ms"] for r in rows), 3),
                rss_kib=max(r["rss_kib"] for r in rows),
                events=total,
                io={
                    k: sum(r[k] for r in rows)
                    for k in rows[0]
                    if k not in {"events", "cpu_ms", "rss_kib", "ms"}
                },
            )
        self.rows.clear()

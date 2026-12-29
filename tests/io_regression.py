"""Short automatic I/O regression. Stable byte/call invariants always block."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from io_meter import emit, stats

BASE = Path(__file__).resolve().parent
LIMITS = {
    "project-save": 1000,
    "single-write": 1000,
    "document-write": 1000,
    "handoff": 1000,
    "cli-handoff": 1000,
    "comment-save": 1000,
    "apply": 1000,
    "open": 100,
    "comments": 100,
    "notices": 100,
    "edit": 50,
    "position-repeat": 10,
    "tick_playing": 5,
    "gtk_draft": 10,
    "gtk_position": 10,
}


def assess(row):
    name = row["case"]
    total = row["ms"]["n"]
    assert total > 0
    if name == "position-repeat":
        # Only the optional resume hint. Do not re-read or rewrite a complete draft.
        assert row["io"]["rchar"] < 4096 * total, row
        assert 0 < row["io"]["wchar"] < 512 * total, row
    if name == "poll":
        assert not row["events"].get("open") and row["io"]["wchar"] == 0, row
    if name in ("verify-hit", "revisit"):
        assert not row["events"].get("subprocess.Popen"), row
    return name in LIMITS and row["ms"]["p95"] > LIMITS[name]


def suite(large, gtk, strict):
    tasks = [
        ("io_files.py", ["100", "1600", "3000"] if large else ["100", "--count", "3"]),
        (
            "io_reviews.py",
            ["1600", "0", "10", "50", "100"] if large else ["100", "0", "10"],
        ),
        ("io_media.py", ["--large"] if large else []),
        ("io_contention.py", []),
    ]
    if gtk:
        tasks.extend(
            [
                ("io_gtk.py", ["--large"] if large else []),
                ("longform_gtk.py", ["3000" if large else "500"]),
            ]
        )
    seen = set()
    warnings = []
    for program, args in tasks:
        result = subprocess.run(
            [sys.executable, "-Bu", BASE / program, *args],
            stdout=subprocess.PIPE,
            text=True,
            check=True,
            timeout=360,
        )
        for line in result.stdout.splitlines():
            print(line, flush=True)
            if not line.startswith("{"):
                continue
            row = json.loads(line)
            for key in ("tick_playing", "gtk_position", "gtk_draft"):
                if key in row:
                    value = row[key]
                    row = {
                        "case": key,
                        "ms": stats(value) if isinstance(value, list) else value,
                    }
                    break
            if "case" not in row:
                continue
            seen.add(row["case"])
            if assess(row):
                warnings.append(
                    [
                        program,
                        row["case"],
                        row.get("cues"),
                        row.get("size"),
                        row["ms"]["p95"],
                        LIMITS[row["case"]],
                    ]
                )
    required = set(LIMITS) | {
        "poll",
        "verify-hit",
        "revisit",
        "source-read",
        "scan-save",
    }
    if not gtk:
        required -= {"tick_playing", "gtk_position", "gtk_draft"}
    assert required <= seen, required - seen
    emit(
        io_cases=len(seen),
        profile="large" if large else "quick",
        gtk=gtk,
        warnings=warnings,
    )
    if strict and warnings:
        raise SystemExit("I/O timing budget exceeded")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--large", action="store_true")
    p.add_argument("--gtk", action="store_true")
    p.add_argument("--strict", action="store_true")
    args = p.parse_args()
    if not __debug__ or os.getenv("PYTHONOPTIMIZE"):
        p.error("assertions must be enabled")
    suite(args.large, args.gtk, args.strict)

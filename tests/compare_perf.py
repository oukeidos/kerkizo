"""Compare two JSON-lines runs on the same host, with optional strict budgets."""

import argparse
import json
from pathlib import Path

BUDGETS = {
    "save": 400,
    "project-save": 400,
    "single-write": 50,
    "document-write": 120,
    "document-open": 150,
    "gtk_dispatch": 16,
    "gtk_apply": 20,
    "max_gap_ms": 50,
    "selection": 16,
    "restore_ms": 100,
    "search_ms": 100,
    "seeks": 100,
    "cli-handoff": 200,
    "cli": 200,
    "handoff": 100,
    "open": 30,
    "gtk_draft": 5,
}


def metrics(log):
    result = {}
    review_groups = {}
    for line in log.read_text().splitlines():
        if not line.startswith("{"):
            continue
        data = json.loads(line)
        n = data.get("n", data.get("cues"))
        group = data.get("groups", data.get("size"))

        if "opened" in data and group is not None:
            review_groups[n] = group
        if "i" in data:
            for name in ("cli", "handoff"):
                if name in data:
                    # Individual checkpoints are single observations, not p95.
                    result[(name, n, (review_groups.get(n), data["i"]))] = data[name]
            continue

        def add(key, value):
            if isinstance(value, dict):
                value = value["p95"]
            if isinstance(value, list):
                value = max(value)
            if value is not None:
                result[(key, n, group)] = value

        if "case" in data and "ms" in data:
            add(data["case"], data["ms"])
        for key in (*BUDGETS, "first_ms"):
            if key in data:
                add(key, data[key])
    if not result:
        raise ValueError("No timings")
    return result


def compare(previous, current):
    if not previous.keys() & current.keys():
        raise ValueError("No comparable cases")
    for key, value in current.items():
        before = previous.get(key)
        limit = BUDGETS.get(key[0])
        yield dict(
            metric=key[0],
            n=key[1],
            group=key[2],
            before=before,
            ms=value,
            budget=limit,
            exceeded=limit is not None and value > limit,
            regression=before is not None
            and value > before * 1.2
            and value - before > 5,
        )
    for key in previous.keys() - current.keys():
        yield dict(metric=key[0], n=key[1], group=key[2], missing=True, regression=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    warnings = 0
    for row in compare(metrics(args.before), metrics(args.after)):
        warnings += row["regression"] or row["exceeded"]
        print(json.dumps(row))
    if warnings and args.strict:
        raise SystemExit(f"{warnings} warnings")

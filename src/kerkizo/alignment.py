"""Read-only, conservative alignment. Connected groups are never approvals."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from heapq import heappop, heappush
from unicodedata import normalize

from .formats import bounds, displayed, displayed_line, require, text, tracks


def normalized(c):
    return " ".join(normalize("NFC", text(c)).split())


def groups(s, left, right):
    ts = tracks(s)
    require(
        left != right
        and all(k in ts and not ts[k].get("archived") for k in (left, right)),
        "choose two active tracks",
    )
    sides = [ts[k]["cues"] for k in (left, right)]
    position = {
        c["cue_id"]: (side, i)
        for side, rows in enumerate(sides)
        for i, c in enumerate(rows)
    }
    edges = defaultdict(set)
    known = set()

    def join(a, b):
        edges[a].add(b)
        edges[b].add(a)

    for link in s["links"]:
        ids = link["source_ids"] + link["target_ids"]
        if all(k in position for k in ids):
            known.update(ids)
            for k in ids[1:]:
                join(ids[0], k)

    # Sweep intervals. Weak edge overlaps alone often join adjacent dialogue.
    spans = []
    active = [{}, {}]
    by_text = [defaultdict(list), defaultdict(list)]
    words = [[normalized(c) for c in rows] for rows in sides]
    for start, end, side, k, i in sorted(
        (*bounds(c), side, c["cue_id"], i)
        for side, rows in enumerate(sides)
        for i, c in enumerate(rows)
        if c["cue_id"] not in known
    ):
        while spans and spans[0][0] <= start:
            _, n, x = heappop(spans)
            active[n].pop(x)
        for other, (a, b, j) in active[1 - side].items():
            overlap = min(b, end) - start
            if (
                10 * overlap >= 3 * min(end - start, b - a)
                or words[side][i] == words[1 - side][j]
            ):
                join(k, other)
        active[side][k] = (start, end, i)
        heappush(spans, (end, side, k))
        by_text[side][words[side][i]].append((start, i, k))

    # Consider a displaced exact text match only within a local time window.
    def choices(side, i):
        start = bounds(sides[side][i])[0]
        rows = by_text[1 - side][words[side][i]]
        lo = bisect_left(rows, (start - 2500,))
        hi = bisect_right(rows, (start + 2500, len(sides[1 - side])))
        candidates = []
        for _, j, k in rows[lo:hi]:
            if k in edges:
                continue
            equal = sum(
                0 <= i + d < len(words[side])
                and 0 <= j + d < len(words[1 - side])
                and words[side][i + d] == words[1 - side][j + d]
                for d in (-1, 1)
            )
            candidates.append((equal, j, k))
        if candidates:
            best = max(x[0] for x in candidates)
            return [(j, k) for n, j, k in candidates if n == best]
        return []

    # A reciprocal unique candidate cannot be assigned by arrival order.
    pairs = []
    ambiguous = set()
    for k, (side, i) in position.items():
        if side or k in known or k in edges:
            continue
        options = choices(0, i)
        if len(options) == 1 and choices(1, options[0][0]) == [(i, k)]:
            pairs.append((k, options[0][1]))
        elif options:
            ambiguous.add(k)
            ambiguous.update(x for _, x in options)
    for a, b in pairs:
        join(a, b)

    seen = set()
    rows = []
    for key in position:
        if key in seen:
            continue
        stack = [key]
        component = [[], []]
        while stack:
            k = stack.pop()
            if k in seen:
                continue
            seen.add(k)
            n, i = position[k]
            component[n].append(i)
            stack.extend(edges.get(k, ()))
        a, b = ([sides[n][i] for i in sorted(side)] for n, side in enumerate(component))
        kind = (
            "linked"
            if key in known
            else "ambiguous"
            if key in ambiguous or (a and b and (len(a) > 1 or len(b) > 1))
            else "suggested"
            if a and b
            else "unmatched"
        )
        rows.append(
            dict(
                left=a,
                right=b,
                start_ms=min(bounds(c)[0] for c in a + b),
                end_ms=max(bounds(c)[1] for c in a + b),
                relation=kind,
            )
        )
    return sorted(rows, key=lambda r: r["start_ms"])


def differences(group):
    a, b = group["left"], group["right"]
    kinds = []
    if len(a) != len(b):
        kinds.append("structure")
    if not a or not b:
        kinds.append("unmatched")
    if group["relation"] == "ambiguous":
        kinds.append("ambiguous")

    def values(rows):
        return {
            "text": [displayed(c).replace("\n", "") for c in rows],
            "timing": [(bounds(c), c.get("speech")) for c in rows],
            "speaker": [
                (i, j, v["speaker_id"])
                for i, c in enumerate(rows)
                for j, v in enumerate(c["lines"])
                if "speaker_id" in v
            ],
            "breaks": [
                (i, [len(displayed_line(c, v)) for v in c["lines"][:-1]])
                for i, c in enumerate(rows)
                if len(c["lines"]) > 1
            ],
        }

    x, y = values(a), values(b)
    if any(
        displayed(l) == displayed(r)
        and (l["layout"], text(l)) != (r["layout"], text(r))
        for l, r in zip(a, b)
    ):
        kinds.append("format")
    return kinds + [k for k in x if x[k] != y[k]]


def compare_tracks(s, ref, left, right, args):
    from .brief import options

    args = list(args)
    kind = "different"
    if "--kind" in args:
        i = args.index("--kind")
        require(i + 1 < len(args), "missing kind")
        kind = args[i + 1]
        del args[i : i + 2]
    opts = options(args)
    require(
        not opts.keys() - {"--base", "--limit", "--offset", "--from-ms", "--to-ms"},
        "compare option",
    )
    require(
        kind
        in (
            "all",
            "different",
            "structure",
            "unmatched",
            "ambiguous",
            "text",
            "timing",
            "speaker",
            "breaks",
            "format",
        ),
        "comparison kind",
    )
    require(opts.get("--base", s["revision_id"]) == s["revision_id"], "stale base")
    lo, hi = opts.get("--from-ms", 0), opts.get("--to-ms", s["duration_ms"])
    offset, limit = opts.get("--offset", 0), opts.get("--limit", 50)
    require(
        0 <= lo < hi <= s["duration_ms"] and 1 <= limit <= 500, "invalid time or limit"
    )
    rows = []
    for row in groups(s, left, right):
        if row["end_ms"] <= lo or row["start_ms"] >= hi:
            continue
        kinds = differences(row)
        if kind == "all" or (kind == "different" and kinds) or kind in kinds:
            rows.append(dict(row, kinds=kinds))
    return dict(
        schema="subwork.comparison.v1",
        base=ref,
        left=left,
        right=right,
        total=len(rows),
        items=rows[offset : offset + limit],
        next_offset=offset + limit if offset + limit < len(rows) else None,
    )

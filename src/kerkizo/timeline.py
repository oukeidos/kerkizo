"""Flag candidates from existing timed material. Never infer or change a time."""

from collections import defaultdict

from .formats import bounds, display_count, index, require, tracks
from .intervals import intersections
from .quality import policy


def read_rows(data, offset_ms=0):
    """Explicit *_ms pairs or start/end in seconds. Keep input IDs for inspection."""
    if isinstance(data, dict):
        if ("chunks" in data and "version" in data) or str(
            data.get("schema", "")
        ).startswith("segmentwright."):
            from .segmentwright import read

            require(
                type(offset_ms) is int and offset_ms == 0,
                "Segmentwright already uses media time",
            )
            return read(data)
        names = [n for n in ("segments", "words", "intervals") if n in data]
        require(len(names) == 1, "choose one segmentation")
        data = data[names[0]]
    require(isinstance(data, list) and type(offset_ms) is int, "timeline")
    rows = []
    for i, d in enumerate(data):
        require(isinstance(d, dict), "timeline row")
        if "lines" in d and not any(k in d for k in ("text", "word", "label")):
            raise ValueError(
                "pass the complete Segmentwright document, including offsets"
            )
        if "start_ms" in d or "end_ms" in d:
            a, b = d["start_ms"], d["end_ms"]
            require(type(a) is int and type(b) is int, "milliseconds")
        else:
            a, b = [round(d[k] * 1000) for k in ("start", "end")]
        a += offset_ms
        b += offset_ms
        require(0 <= a < b, "timeline interval")
        value = d.get("text", d.get("word", d.get("label", "")))
        require(isinstance(value, str), "text")
        rows.append(
            dict(
                id=d.get("id", i),
                start_ms=a,
                end_ms=b,
                text=value,
                kind=d.get("kind", "speech"),
            )
        )
    return rows


def align_report(base, other, tolerance_ms=120):
    """Bipartite overlap groups. A split or merge is not a pair of independent matches."""
    require(tolerance_ms >= 0, "tolerance")
    inputs = (base, other)
    excluded = []
    order = []
    same_overlap = []
    rows = []
    pairs = defaultdict(list)
    for side, source in enumerate(inputs):
        for i, r in enumerate(source):
            key = (side, i)
            if i and source[i - 1]["start_ms"] > r["start_ms"]:
                order.append(key)
            if r["kind"] != "speech" or not r["text"].strip():
                excluded.append((key, r))
                continue
            rows.append(dict(cue_id=key, display=r))
    for a, b, _ in intersections(sorted(rows, key=lambda c: bounds(c)[0])):
        if a[0] == b[0]:
            same_overlap.append((a, b))
            continue
        pairs[a].append(b)
        pairs[b].append(a)
    records = []
    for c in rows:
        side, i = k = c["cue_id"]
        matches = pairs[k]
        if side and matches:
            continue
        item = dict(
            side=side,
            row=c["display"],
            others=[inputs[j][m] for j, m in matches],
            flags=[],
        )
        if not matches:
            item["flags"].append("only_other" if side else "missing")
        elif len(matches) > 1 or len(pairs[matches[0]]) > 1:
            item["flags"].append("ambiguous")
        else:
            r = item["row"]
            o = item["others"][0]
            delta = [o[n] - r[n] for n in ("start_ms", "end_ms")]
            item["delta_ms"] = delta
            if r["text"].strip() != o["text"].strip():
                if ("clock" in r or "clock" in o) and joined(r) == joined(o):
                    item["flags"].append("breaks")
                else:
                    item["flags"].append("text")
            if max(map(abs, delta)) > tolerance_ms:
                item["flags"].append("boundary")
        records.append(item)
    report = dict(
        rows=records, excluded=excluded, inversions=order, overlap=same_overlap
    )
    if any("clock" in c["display"] for c in rows):
        report["groups"] = content_groups(inputs, pairs)
    return report


def joined(row):
    lines = row["text"].splitlines()
    if row.get("clock") == "chunk":
        lines = [line.strip() for line in lines]
    return "".join(lines)


def content_groups(inputs, pairs):
    """Each connected overlap group is compared once, in document order."""
    seen = set()
    result = []
    for root in pairs:
        if root in seen:
            continue
        stack = [root]
        group = [[], []]
        while stack:
            key = stack.pop()
            if key in seen:
                continue
            seen.add(key)
            side, i = key
            group[side].append(i)
            stack.extend(pairs[key])
        sides = [
            [inputs[n][i] for i in sorted(indices)] for n, indices in enumerate(group)
        ]

        def content(side):
            return [joined(r) for r in side]

        a, b = map(content, sides)
        result.append(
            dict(
                left=sorted(group[0]),
                right=sorted(group[1]),
                text_equal="".join(a) == "".join(b),
                relation="missing"
                if not b
                else "only_other"
                if not a
                else "split"
                if len(a) < len(b)
                else "merge"
                if len(a) > len(b)
                else "many"
                if len(a) > 1
                else "pair",
            )
        )
    return result


def linked(snapshot, *, manual=(), kinds=None, qa=None, tolerance_ms=120):
    """Combine only explicitly linked source IDs. Preserve independent target intervals."""
    cues = index(snapshot)
    checked = set(manual)
    kinds = kinds or {}
    require(
        checked.union(kinds) <= cues.keys() and tolerance_ms >= 0,
        "unknown cue or tolerance",
    )
    threshold = policy(qa or {})["speed_cps"]
    sources = defaultdict(set)
    for edge in snapshot["links"]:
        for k in edge["target_ids"]:
            sources[k].update(edge["source_ids"])
    result = []
    for tid, t in tracks(snapshot).items():
        if not t.get("source_track_id"):
            continue
        for c in t["cues"]:
            k = c["cue_id"]
            ids = sorted(sources[k])
            a, b = bounds(c)
            refs = [bounds(cues[i]) for i in ids]
            delta = (
                [a - min(x for x, y in refs), b - max(y for x, y in refs)]
                if refs
                else None
            )
            cps = 1000 * display_count(c) / (b - a)
            special = any(kinds.get(i, "speech") != "speech" for i in [k, *ids])
            result.append(
                dict(
                    track_id=tid,
                    cue_id=k,
                    source_ids=ids,
                    source_ms=refs,
                    display_ms=[a, b],
                    delta_ms=delta,
                    cps=round(cps, 3),
                    speed_warning=cps > threshold,
                    manual=k in checked,
                    source_manual=sorted(checked.intersection(ids)),
                    timing="separate"
                    if special
                    else "manual"
                    if checked.intersection([k, *ids])
                    else "unlinked"
                    if not refs
                    else "inspect"
                    if max(map(abs, delta)) > tolerance_ms
                    else "within",
                )
            )
    return result

"""Review propagation and coverage, promoted from the verified v3 model."""

from collections import defaultdict

from .formats import index, names, tracks


def pending(s):
    return {(row["track_id"], row["cue_id"]): set(row["flags"]) for row in s["pending"]}


def linked(s):
    # Per target store sources, including exact quoted subranges.
    pairs = defaultdict(set)
    for link in s["links"]:
        for j in link["source_ids"]:
            for k in link["target_ids"]:
                spans = tuple(
                    sorted(
                        (a["cue_id"], a["start"], a["end"], a["quote"])
                        for a in link.get("spans", [])
                        if a["cue_id"] in (j, k)
                    )
                )
                pairs[k].add((j, spans))
    return pairs


def ranges(seq, cs):
    """Exact boundary-only proof for full, contiguous, plain, unlabelled cues."""
    if not seq:
        return None
    start = at = cs[seq[0]]["display"]["start_ms"]
    parts = []
    for x in seq:
        c = cs[x]
        if (
            c["layout"] != "plain"
            or len(c["lines"]) != 1
            or "speech" in c
            or "speaker_id" in c["lines"][0]
            or c["display"]["start_ms"] != at
        ):
            return None
        parts.append(c["lines"][0]["text"])
        at = c["display"]["end_ms"]
    return start, at, "".join(parts)


def outgoing(edges, targets):
    result = defaultdict(set)
    for k in targets:
        for j, spans in edges[k]:
            result[j].add((k, spans))
    return result


def coverage(rows, j):
    """Union of declared source ranges. Empty annotations mean unknown."""
    pieces = []
    for _, spans in rows:
        part = [(a, b) for k, a, b, _ in spans if k == j]
        if not part:
            return None
        pieces += part
    merged = []
    for a, b in sorted(pieces):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return merged


def decreased(prior, current, j):
    if not prior - current:
        return False
    a, b = coverage(prior, j), coverage(current, j)
    if a is None or b is None:
        return True
    return any(not any(c <= x and y <= d for c, d in b) for x, y in a)


def translation_only(s, out, parents, moved):
    """Proof for the common, fully paired bilingual project. Fall back on ambiguity."""
    if moved or len(s["tracks"]) < 2 or s["links"] != out["links"]:
        return None
    source, target, *rest = s["tracks"]
    if any(t["role"] == "translation" for t in rest) or rest != out["tracks"][2:]:
        return None
    if (
        source["role"] != "transcript"
        or target["role"] != "translation"
        or source != out["tracks"][0]
    ):
        return None
    left = source["cues"]
    right = target["cues"]
    changed = out["tracks"][1]["cues"]
    if not (len(left) == len(right) == len(changed) == len(s["links"])):
        return None
    active = {}
    for a, b, c, link in zip(left, right, changed, s["links"]):
        src, dst = a["cue_id"], b["cue_id"]
        if (
            dst != c["cue_id"]
            or parents[src] != {src}
            or parents[dst] != {dst}
            or link["source_ids"] != [src]
            or link["target_ids"] != [dst]
            or "spans" in link
        ):
            return None
        active[src] = active[dst] = True
    tasks = pending(s)
    if any(
        k not in active or flags.intersection({"unmapped", "untranslated"})
        for (_, k), flags in tasks.items()
    ):
        return None
    for before, after in zip(right, changed):
        if before != after:
            tasks.setdefault((target["track_id"], after["cue_id"]), set()).add(
                "review_required"
            )
    return tasks


def impact(s, out, parents, moved):
    before, after = index(s), index(out)
    old, new = linked(s), linked(out)
    prior = pending(s)
    tasks = defaultdict(set)
    children = defaultdict(set)
    for x, ps in parents.items():
        for a in ps:
            children[a].add(x)
    for (tid, x), flags in prior.items():
        if not children[x]:
            tasks[tid, x].update(flags | {"retired"})
        for y in children[x]:
            tasks[tid, y].update(flags)
    original = tracks(s)
    ts = tracks(out)
    for tid, t in ts.items():
        if t["role"] != "translation":
            continue
        src = t["source_track_id"]
        sources = names(ts[src]["cues"])
        targets = names(t["cues"])
        prev = outgoing(old, names(original[tid]["cues"]))
        now = outgoing(new, targets)
        rank = {x: i for i, x in enumerate(names(original[src]["cues"]))}
        rank2 = {x: i for i, x in enumerate(sources)}
        for j in prev:
            if not children[j] and any(not children[k] for k, _ in prev[j]):
                tasks[tid, j].update({"coverage_changed", "retired"})
        for j in sources:
            flags = tasks[tid, j]
            if not now[j]:
                if flags or prev[j] or j in moved or before.get(j) != after[j]:
                    flags.add("untranslated")
            else:
                if "untranslated" in flags:
                    flags.discard("untranslated")
                    flags.add("coverage_changed")
                if decreased(prev[j], now[j], j):
                    flags.add("coverage_changed")
                # A resegmented source may lose part of an old correspondence.
                for a in parents[j] - {j}:
                    if prev[a] and (
                        any(sp for _, sp in prev[a])
                        or any(
                            not any(v in children[k] for v, _ in now[j])
                            for k, _ in prev[a]
                        )
                    ):
                        flags.add("coverage_changed")
        for k in targets:
            flags = tasks[tid, k]
            old_edges = {row for a in parents[k] for row in old[a]}
            a = {j for j, _ in old_edges}
            b = {j for j, _ in new[k]}
            if before.get(k) != after[k] or k in moved or parents[k] - {k}:
                flags.add("review_required")
            if not b:
                if flags or a:
                    flags.add("unmapped")
            elif "unmapped" in flags:
                flags.discard("unmapped")
                flags.add("review_required")
            if old_edges != new[k]:
                flags.add("mapping_changed")
            if a != b:
                left = ranges(sorted(a, key=rank.get), before)
                right = ranges(sorted(b, key=rank2.get), after)
                if not (
                    left
                    and left == right
                    and all(not sp for _, sp in old_edges | new[k])
                    and {x for j in b for x in parents[j]} == a
                    and {x for j in a for x in children[j]} == b
                ):
                    flags.add("source_changed")
            for j in a & b:
                if any(
                    before[j].get(f) != after[j].get(f) for f in ("lines", "layout")
                ):
                    flags.add("source_changed")
                if j in moved or any(
                    before[j].get(f) != after[j].get(f) for f in ("display", "speech")
                ):
                    flags.add("timing_changed")
    return {k: v for k, v in tasks.items() if v}


def pending_rows(tasks):
    return [
        dict(track_id=t, cue_id=k, flags=sorted(f))
        for (t, k), f in sorted(tasks.items())
        if f
    ]

"""Evidence grouping and proposed link recovery. Never approves an item."""

from collections import Counter, defaultdict

from .api import core
from .formats import bounds, index, keyed, require, tracks
from .production import pending_details, reviewed_decision


def pages(work, track):
    offset = 0
    while offset is not None:
        page = pending_details(
            work.unit,
            work.base,
            "--track",
            track,
            "--limit",
            "500",
            "--offset",
            str(offset),
        )
        yield page
        offset = page["next_offset"]


def classify(ev, flags, mapping, rows, live):
    k = ev["cue_id"]
    if (
        k in mapping.get("omissions", {})
        and flags == {"untranslated"}
        and not ev["links"]
    ):
        if live[k] == mapping.get("omitted_sources", {}).get(k):
            return "omission"
    r = rows.get(k)
    if not r or r["cue"] != ev["cue"]:
        return "review"
    if r["display_id"] and live.get(r["display_id"]) != r["view"]:
        return "review"
    if r["sample_id"]:
        sample = live.get(r["sample_id"])
        if not sample or dict(sample, cue_id=k) != r["cue"]:
            return "review"
    if r["screen_id"]:
        if (
            flags == {"unmapped", "review_required"}
            and not ev["links"]
            and live.get(r["screen_id"]) == r.get("screen")
            and r.get("screen")
        ):
            return "screen"
        return "review"
    if flags != {"mapping_changed", "review_required", "source_changed"}:
        return "review"
    if (
        len(ev["links"]) != 1
        or ev["links"][0] != r.get("link")
        or [live.get(x) for x in r["source_ids"]] != r["sources"]
    ):
        return "review"
    return "sample" if r["sample_id"] else "translation"


def pending_review(work, track, mapping=None):
    work.check()
    live = index(work.snapshot)
    if mapping is not None:
        require(
            mapping["track"] == track
            and mapping["source"] == tracks(work.snapshot)[track]["source_track_id"],
            "unrelated mapping",
        )
    mapping = mapping or {}
    rows = keyed(mapping.get("rows", []), "target_id")
    items = []
    for page in pages(work, track):
        for item, ev in zip(page["items"], page["evidence"], strict=True):
            category = classify(ev, set(item["flags"]), mapping, rows, live)
            items.append(dict(item, category=category, evidence=ev))
    work.check()
    return dict(
        base=work.base, counts=dict(Counter(x["category"] for x in items)), items=items
    )


def decide(work, track, selections):
    work.check()
    selected = keyed(selections, "cue_id")
    items = []
    evidence = []
    for page in pages(work, track):
        for x, y in zip(page["items"], page["evidence"], strict=True):
            if x["cue_id"] in selected:
                items.append(x)
                evidence.append(y)
    require(len(items) == len(selected) and items, "unknown or empty selection")
    choices = {}
    for k, row in selected.items():
        require(
            set(row) == {"cue_id", "action", "reason", "evidence"},
            "individual decision",
        )
        choices[track, k] = row
    data = dict(items=items, evidence=evidence, base=work.base)
    patch = reviewed_decision(work.unit, data, choices)
    work.check()
    return dict(patch=patch, qa=core("preview", work.unit, patch)["qa"])


def suggest_links(work, track):
    work.check()
    ts = tracks(work.snapshot)
    current = ts[track]
    target = keyed(current["cues"], "cue_id")
    sources = keyed(ts[current["source_track_id"]]["cues"], "cue_id")
    live = [l for l in work.snapshot["links"] if l["target_ids"][0] in target]
    used = {k for l in live for k in l["target_ids"] + l["source_ids"]}
    results = []
    for patch in work.manual_changes:
        parents = defaultdict(list)
        for edge in patch["lineage"]:
            parents[edge["child_id"]].append(edge["parent_id"])
        for child, old in parents.items():
            if child not in target or child in used:
                continue
            removed = [
                l
                for l in patch["links"]["remove"]
                if set(old).intersection(l["target_ids"])
            ]
            found = {x for l in removed for x in l["source_ids"]}
            keys = [x for x in sources if x in found]
            a, b = bounds(target[child])
            ok = (
                keys
                and len(keys) == len(found)
                and not found.intersection(used)
                and all(
                    bounds(sources[k])[0] < b and a < bounds(sources[k])[1]
                    for k in keys
                )
                and {i for l in removed for i in l["target_ids"]} == set(old)
                and not any(l.get("spans") for l in removed)
            )
            results.append(
                dict(
                    target_id=child,
                    parent_ids=old,
                    source_ids=keys,
                    patch_id=patch["patch_id"],
                    original=removed,
                    status="candidate" if ok else "review",
                )
            )
    occurrences = Counter(k for row in results for k in row["source_ids"])
    for row in results:
        if any(occurrences[k] > 1 for k in row["source_ids"]):
            row["status"] = "review"
    work.check()
    return dict(base=work.base, rows=results)

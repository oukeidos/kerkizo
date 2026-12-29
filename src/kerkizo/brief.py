"""Compact agent entry and bounded access to unchanged pending decisions."""

from collections import Counter, defaultdict

from .formats import bounds, flags, index, require, tracks


def summary(report, changes, reviews, previous):
    by_track = defaultdict(Counter)
    totals = Counter()
    for row in changes["pending"]:
        tid = row["track_id"]
        totals[tid] += 1
        by_track[tid].update(row["flags"])
    opinions = []
    for review in reviews:
        request = review["request"]
        qid = request["request_id"]
        if qid not in report["checkpoint"]["new_responses"]:
            continue
        head = review["head"]
        response = head["response"]
        old = previous.get(qid, {})
        questions = {i["item_id"]: i for i in request["items"]}
        for entry in response["answers"] + response["notes"]:
            key = entry.get("answer_id", entry.get("note_id"))
            # A correction carries earlier answers. Only a changed or new
            # fingerprint since the acknowledged head constitutes a new opinion.
            if any(
                r == old.get("response_id") and h == old.get("sha256")
                for r, _, h in review["fingerprints"][key]["tokens"]
            ):
                continue
            item = dict(
                request_id=qid,
                base=request["base"],
                response_id=response["response_id"],
                response_sha256=head["sha256"],
                entry=entry,
                decision=review["decisions"].get(key),
            )
            if "item_id" in entry:
                item["question"] = questions[entry["item_id"]]
            opinions.append(item)
    return dict(
        schema="subwork.brief.v1",
        handoff=report,
        manual={k: changes[k] for k in ("since", "counts", "patches")},
        opinions=opinions,
        pending_summary={
            t: dict(total=n, flags=dict(by_track[t])) for t, n in totals.items()
        },
    )


def options(args):
    opts = {}
    it = iter(args)
    for key in it:
        require(key not in opts, "duplicate pending option")
        if key == "--evidence":
            opts[key] = True
            continue
        require(
            key
            in (
                "--base",
                "--track",
                "--flag",
                "--cue",
                "--from-ms",
                "--to-ms",
                "--offset",
                "--limit",
            ),
            "unknown pending option",
        )
        value = next(it, None)
        require(
            isinstance(value, str) and value and not value.startswith("--"),
            "missing option value",
        )
        if key in ("--offset", "--limit", "--from-ms", "--to-ms"):
            require(
                value.isascii() and value.isdecimal(), "nonnegative integer required"
            )
            value = int(value)
        opts[key] = value
    return opts


def page(s, ref, past, opts, read):
    tid = opts.get("--track")
    flag = opts.get("--flag")
    key = opts.get("--cue")
    start = opts.get("--from-ms", 0)
    end = opts.get("--to-ms", s["duration_ms"])
    limited = "--from-ms" in opts or "--to-ms" in opts
    offset = opts.get("--offset", 0)
    limit = opts.get("--limit", 50)
    require(opts.get("--base", s["revision_id"]) == s["revision_id"], "stale base")
    require(not tid or tid in tracks(s), "unknown track")
    require(not flag or flag in flags, "unknown pending flag")
    require(
        1 <= limit <= 500 and 0 <= start < end <= s["duration_ms"],
        "invalid limit or time range",
    )
    cues = index(s)
    retired = {}

    def locate(k):
        if k in cues:
            return cues[k], ref
        if k not in retired:
            origin = next(
                (p["base"] for p in past if any(k in e["remove"] for e in p["edits"])),
                None,
            )
            if not origin:
                return None, None
            retired[k] = index(read(origin["revision_id"]))[k], origin
        return retired[k]

    matches = []
    for row in s["pending"]:
        k = row["cue_id"]
        if (
            (tid and row["track_id"] != tid)
            or (key and key != k)
            or (flag and flag not in row["flags"])
        ):
            continue
        if limited:
            cue, _ = locate(k)
            if not cue:
                continue
            left, right = bounds(cue)
            if left >= end or right <= start:
                continue
        matches.append(row)
    items = matches[offset : offset + limit]
    next_offset = offset + len(items)
    result = dict(
        schema="subwork.pending.v1",
        base=ref,
        total=len(matches),
        offset=offset,
        next_offset=next_offset if next_offset < len(matches) else None,
        items=items,
    )
    if opts.get("--evidence"):
        evidence = []
        owners = {c["cue_id"]: t["track_id"] for t in s["tracks"] for c in t["cues"]}
        links = defaultdict(list)
        for link in s["links"]:
            dest = owners[link["target_ids"][0]]
            for k in link["target_ids"] + link["source_ids"]:
                links[dest, k].append(link)
        for item in items:
            k = item["cue_id"]
            cue, origin = locate(k)
            relevant = links[item["track_id"], k]
            others = dict.fromkeys(
                x
                for link in relevant
                for x in link["source_ids"] + link["target_ids"]
                if x != k
            )
            evidence.append(
                dict(
                    track_id=item["track_id"],
                    cue_id=k,
                    base=origin,
                    cue=cue,
                    links=relevant,
                    related=[cues[x] for x in others],
                )
            )
        result["evidence"] = evidence
    return result

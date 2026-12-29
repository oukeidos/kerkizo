"""Agent-facing evidence, QA and unresolved work."""

from .edit import actor_of
from .formats import (
    bounds,
    displayed,
    import_srt,
    names,
    render,
    require,
    sha,
    text,
    times,
    tracks,
)
from .registration import describe


def compare(s, tid, raw):
    t = tracks(s)[tid]
    old = t["cues"]
    new = import_srt(raw, tid, t["language"], "other")["cues"]
    rows = []
    same = set()
    identical = raw == render(t)
    for cues in (old, new):
        times({"cues": cues}, s["duration_ms"])

    def isolated(cues):
        # Sorted starts. Even a long earlier cue can cover several short ones.
        end = 0
        result = {}
        for i, c in enumerate(cues):
            a, b = bounds(c)
            if a >= end and (i + 1 == len(cues) or b <= bounds(cues[i + 1])[0]):
                result[(a, b)] = i
            end = max(end, b)
        return result

    left, right = map(isolated, (old, new))
    formatting = []
    x, y = map(lambda cues: list(map(displayed, cues)), (old, new))
    for j, c in enumerate(new):
        l, r = bounds(c)
        require(r <= s["duration_ms"], "external range")
        i = j if identical else left.get((l, r))
        if (
            i is not None
            and (identical or right.get((l, r)) == j)
            and x[i] == y[j]
            and bounds(old[i]) == (l, r)
        ):
            same.add(old[i]["cue_id"])
            if old[i]["layout"] != c["layout"] or text(old[i]) != text(c):
                formatting.append(old[i]["cue_id"])
            continue
        options = []
        for i, d in enumerate(old):
            p, q = bounds(d)
            overlap = max(0, min(q, r) - max(p, l))
            exact = x[i] == y[j]
            if not overlap and (not exact or abs(l - p) > 5000):
                continue
            prev = i > 0 and j > 0 and x[i - 1] == y[j - 1]
            nxt = i + 1 < len(x) and j + 1 < len(y) and x[i + 1] == y[j + 1]
            score = (
                overlap * 1000 // (max(q, r) - min(p, l))
                + 1000 * exact
                + 100 * (prev + nxt)
            )
            options.append(
                dict(
                    cue_id=d["cue_id"],
                    overlap_ms=overlap,
                    text_equal=exact,
                    previous_equal=prev,
                    next_equal=nxt,
                    same_window=(l, r) == (p, q),
                    score=score,
                )
            )
        options.sort(key=lambda v: -v["score"])
        rows.append(
            dict(
                display=c["display"], text=y[j], candidates=options, status="unresolved"
            )
        )
    return dict(
        external_sha256=sha(raw),
        identical_bytes=identical,
        format_only=formatting,
        unchanged=len(same),
        unresolved=rows,
        inspect_old=[k for k in names(old) if k not in same],
    )


def trace(history, key):
    active = {key}
    events = []
    for p in reversed(history):
        related = [
            pair
            for e in p["edits"]
            for pair in e["lineage"]
            if pair["parent_id"] in active
        ]
        active.update(x["child_id"] for x in related)
        touched = any(
            active.intersection(e["remove"] + names(e["put"]) + e.get("order", []))
            for e in p["edits"]
        )
        links = [
            l
            for side in ("add", "remove")
            for l in p["link_changes"][side]
            if active.intersection(l["source_ids"] + l["target_ids"])
        ]
        if (
            touched
            or active.intersection(names(p.get("registration", {}).get("cues", [])))
            or related
            or links
            or any(r["cue_id"] in active for r in p["resolutions"])
        ):
            events.append(
                dict(
                    patch_id=p["patch_id"],
                    lineage=related,
                    links=links,
                    issues=p["issues"],
                )
            )
    return dict(ids=sorted(active), events=events)


def qa(s, config=None, past=()):
    from .quality import DEFAULT, warnings

    return dict(
        warnings=list(warnings(s, config or DEFAULT, past)),
        pending=s["pending"],
        deferred=s["deferred"],
    )


def evidence(p):
    for issue in p["issues"]:
        yield from issue["evidence"]


def status(s, reviews, past, config=None):
    todo = []
    for row in reviews:
        head = row["head"]
        q = row["request"]
        unanswered = (
            [i["item_id"] for i in q["items"]]
            if not head
            else head["response"].get("unanswered_ids", [])
        )
        missing = [k for k in unanswered if k not in row["withdrawn"]]
        if missing:
            if not head and not row["withdrawn"]:
                todo.append(row)
            else:
                todo.append(
                    dict(
                        request_id=q["request_id"],
                        base=q["base"],
                        unanswered_ids=missing,
                    )
                )
        if not head:
            continue
        r = head["response"]
        rid = r["response_id"]
        processed = row["decisions"]
        for entry in r["answers"] + r["notes"]:
            k = entry.get("answer_id", entry.get("note_id"))
            if k not in processed or processed[k]["decision"] == "recheck":
                todo.append(
                    dict(
                        base=q["base"],
                        response_id=rid,
                        entry=entry,
                        recheck=k in processed,
                        sha256=head["sha256"],
                    )
                )
    return dict(qa(s, config, past), unprocessed=todo)


def handoff(s, base, reviews, past, notices, config=None):
    """Summarize the same verified heads used by status and final, without dialogue."""
    report = status(s, reviews, past, config)
    missing, comments, answers = [], [], []
    for row in report["unprocessed"]:
        if "request" in row:
            q = row["request"]
            missing.append(
                dict(
                    request_id=q["request_id"],
                    base=q["base"],
                    unanswered_ids=[i["item_id"] for i in q["items"]],
                )
            )
        elif "unanswered_ids" in row:
            missing.append(row)
        else:
            item = row["entry"]
            ref = dict(
                response_id=row["response_id"],
                response_sha256=row["sha256"],
                base=row["base"],
                requires_reassessment=row["base"] != base,
                recheck=row["recheck"],
            )
            if "note_id" in item:
                comments.append(dict(ref, entry_id=item["note_id"]))
            else:
                answers.append(
                    dict(
                        ref,
                        entry_id=item["answer_id"],
                        item_id=item["item_id"],
                        outcome=item["outcome"],
                    )
                )
    last = None
    if past:
        patch = past[0]
        last = dict(
            patch_id=patch["patch_id"],
            actor=actor_of(patch),
            operation=patch.get("operation", "unknown"),
            base=patch["base"],
            evidence_kinds=sorted({e["kind"] for e in evidence(patch)}),
            edits=[
                dict(
                    track_id=e["track_id"],
                    put=len(e["put"]),
                    remove=len(e["remove"]),
                    order="order" in e,
                )
                for e in patch["edits"]
            ],
        )
        for field in ("visibility", "clone_from"):
            if field in patch:
                last[field] = patch[field]
        if "registration" in patch:
            last["registration"] = describe(patch["registration"])
    counts = {k: len(report[k]) for k in ("warnings", "pending", "deferred")}
    counts.update(
        unanswered=sum(len(x["unanswered_ids"]) for x in missing),
        comments=len(comments),
        answers=len(answers),
    )
    return dict(
        schema="subwork.handoff.v1",
        identity=s["identity"],
        base=base,
        snapshot_file=f"history/revisions/{s['revision_id']}/snapshot.json",
        tracks=[
            dict(
                track_id=t["track_id"],
                language=t["language"],
                role=t["role"],
                cues=len(t["cues"]),
                **{k: t[k] for k in ("label", "content", "archived") if k in t},
            )
            for t in s["tracks"]
        ],
        latest_patch=last,
        blockers=counts,
        unanswered=missing,
        comments=comments,
        answers=answers,
        notice_count=len(notices),
        next_reads=["changes UNIT --since-last-handoff", "status UNIT", "open UNIT"]
        + (["comments UNIT"] if comments else [])
        + (["notices UNIT"] if notices else [])
        + (["history UNIT"] if past else []),
    )

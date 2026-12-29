"""Read-only comment history, derived from verified submissions and patches."""

from copy import deepcopy

from .formats import bounds, canonical, index, names, require, sha


def collect_notes(rows, request, origin, head, files, cues):
    if not head:
        return
    response = head["response"]
    while True:
        rid = response["response_id"]
        _, fingerprint = files[rid]
        for note in response["notes"]:
            rows.append(
                dict(
                    note,
                    request_id=request["request_id"],
                    revision=origin["revision_id"],
                    response_id=rid,
                    response_sha256=fingerprint,
                    quotes=[deepcopy(cues[k]) for k in note["cue_ids"]],
                    superseded=rid != head["response"]["response_id"],
                )
            )
        if "supersedes" not in response:
            break
        response = files[response["supersedes"]][0]


def signatures(entries, rid, digest, previous):
    # Compare only consecutive versions of the same immutable request.
    current = {}
    for key, entry in entries.items():
        identity = ("answer", entry["item_id"]) if "item_id" in entry else ("note", key)
        payload = {k: v for k, v in entry.items() if k != "answer_id"}
        fingerprint = sha(canonical(payload).encode())
        prior = previous.get(identity)
        tokens = prior["tokens"] if prior and prior["sha256"] == fingerprint else []
        tokens.append([rid, key, digest])
        current[identity] = dict(key=key, sha256=fingerprint, tokens=tokens)
    return current


def review_token(ev):
    """Identify the original submission, including a later reassessment."""
    if ev["kind"] == "review":
        return ev["response_id"], ev["entry_id"], ev["response_sha256"]
    if ev["kind"] == "agent" and ev.get("locator", "").startswith("reassess/"):
        parts = ev["locator"].split("/")
        require(len(parts) == 3 and ev.get("sha256"), "invalid reassessment evidence")
        return parts[1], parts[2], ev["sha256"]


def decisions(past):
    # History is ordered newest first. Only a matching submission hash counts.
    decisions = {}
    closed = {}
    for patch in past:
        issues = {i["issue_id"]: i for i in patch["issues"]}
        for closure in patch["close"]:
            origin = closure["origin"]
            closed[origin["patch_id"], origin["issue_id"]] = (
                issues[closure["issue_id"]]["reason"],
                patch["patch_id"],
            )
        for issue in patch["issues"]:
            why = issue["reason"]
            decision = issue["decision"]
            key = patch["patch_id"], issue["issue_id"]
            if decision == "defer" and key in closed:
                decision = "resolved"
                why, closing = closed[key]
            for ev in issue["evidence"]:
                token = review_token(ev)
                if token is None:
                    continue
                decisions.setdefault(
                    token,
                    dict(
                        decision=decision,
                        reason=why,
                        patch_id=patch["patch_id"],
                        base_revision=patch["base"]["revision_id"],
                        issue_id=issue["issue_id"],
                        **(dict(closed_by=closing) if decision == "resolved" else {}),
                    ),
                )
    return decisions


def matched(row, lookup):
    result = {}
    for entry, info in row["fingerprints"].items():
        for token in reversed(info["tokens"]):
            if tuple(token) in lookup:
                result[entry] = lookup[tuple(token)]
                break
    return result


def resolve_notes(notes, past, reviews):
    lookup = decisions(past)
    for row in reviews:
        for key, decision in row["decisions"].items():
            lookup[tuple(row["fingerprints"][key]["tokens"][-1])] = decision
    for n in notes:
        token = n["response_id"], n["note_id"], n["response_sha256"]
        n.update(lookup.get(token, dict(decision="pending", reason="")))
    return notes


def latest_cue_edit(target, start, decision, edits):
    """Follow explicit descendants from the request, including the decision edit."""
    keys = set(target["cue_ids"])
    tracks = target.get("check_tracks", [])
    latest = None
    # History is newest first. Advance one revision at a time so a later
    # relationship never makes an earlier edit to a different cue count.
    for pos in range(start, -1, -1):
        for edit, changed in edits[pos]:
            if tracks and edit["track_id"] not in tracks:
                continue
            if edit["lineage"]:
                keys.update(
                    {e["child_id"] for e in edit["lineage"] if e["parent_id"] in keys}
                )
            if pos < decision and not keys.isdisjoint(changed):
                latest = pos
    return latest


def touches_scope(target, changes):
    tracks = target.get("check_tracks", [])
    window = target.get("window")
    for tid, spans in changes:
        if tracks and tid not in tracks:
            continue
        if target.get("category") in ("scope/track", "scope/unit"):
            return True
        if window:
            if any(a < window["end_ms"] and b > window["start_ms"] for a, b in spans):
                return True
        elif any(a <= target.get("at_ms", -1) < b for a, b in spans):
            return True
    return False


def annotate(reviews, past, read):
    """A decision covers its own patch. Later edits can reopen its target."""
    lookup = decisions(past)
    if not lookup:
        return [dict(row, decisions={}) for row in reviews]

    # Cue targets only need patch metadata. Load the old time spans lazily
    # for reviews of a point, interval, track or entire unit.
    revisions = {}
    positions = {}
    edits = []
    for pos, patch in enumerate(past):
        revisions[patch["base"]["revision_id"]] = pos
        positions[patch["patch_id"]] = pos
        edits.append(
            [(e, set(e["remove"]) | set(names(e["put"]))) for e in patch["edits"]]
        )
    affected = {}

    def spans_at(pos):
        if pos not in affected:
            changes = []
            p = past[pos]
            if edits[pos]:
                before = index(read(p["base"]["revision_id"]))
                for e, ids in edits[pos]:
                    spans = [bounds(c) for c in e["put"]] + [
                        bounds(before[k]) for k in ids if k in before
                    ]
                    changes.append((e["track_id"], spans))
            affected[pos] = changes
        return affected[pos]

    result = []
    for row in reviews:
        resolved = matched(row, lookup)
        if resolved:
            items = {i["item_id"]: i for i in row["request"]["items"]}
            response = row["head"]["response"]
            targets = {a["answer_id"]: items[a["item_id"]] for a in response["answers"]}
            targets.update({n["note_id"]: n for n in response["notes"]})
            for k, d in resolved.items():
                if d["decision"] == "defer":
                    continue
                decision = positions[d.get("closed_by", d["patch_id"])]
                if decision == 0:
                    continue
                target = targets[k]
                if target.get("cue_ids"):
                    start = revisions[row["request"]["base"]["revision_id"]]
                    latest = latest_cue_edit(target, start, decision, edits)
                else:
                    latest = next(
                        (
                            i
                            for i in range(decision)
                            if touches_scope(target, spans_at(i))
                        ),
                        None,
                    )
                if latest is not None:
                    resolved[k] = dict(
                        d,
                        decision="recheck",
                        previous=d["decision"],
                        affected_by=past[latest]["patch_id"],
                    )
        result.append(dict(row, decisions=resolved))
    return result

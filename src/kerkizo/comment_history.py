"""Read-only comment history, derived from verified submissions and patches."""

from copy import deepcopy

from .formats import canonical, index, sha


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
                if ev["kind"] == "review":
                    token = ev["response_id"], ev["entry_id"], ev["response_sha256"]
                elif ev["kind"] == "agent" and ev.get("locator", "").startswith(
                    "reassess/"
                ):
                    _, rid, nid = ev["locator"].split("/")
                    token = rid, nid, ev["sha256"]
                else:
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


def touches(target, changes):
    keys = set(target.get("cue_ids", []))
    tracks = target.get("check_tracks", [])
    window = target.get("window")
    for tid, ids, spans in changes:
        if tracks and tid not in tracks:
            continue
        if keys:
            if ids & keys:
                return True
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
    from .formats import bounds

    affected = {}

    def affected_by(p):
        pid = p["patch_id"]
        if pid not in affected:
            changes = []
            if p["edits"]:
                before = index(read(p["base"]["revision_id"]))
                for e in p["edits"]:
                    ids = set(e["remove"]) | {c["cue_id"] for c in e["put"]}
                    spans = [bounds(c) for c in e["put"]] + [
                        bounds(before[k]) for k in ids if k in before
                    ]
                    changes.append((e["track_id"], ids, spans))
            affected[pid] = changes
        return affected[pid]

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
                for p in past:
                    if p["patch_id"] == d.get("closed_by", d["patch_id"]):
                        break
                    if touches(targets[k], affected_by(p)):
                        resolved[k] = dict(
                            d,
                            decision="recheck",
                            previous=d["decision"],
                            affected_by=p["patch_id"],
                        )
                        break
        result.append(dict(row, decisions=resolved))
    return result

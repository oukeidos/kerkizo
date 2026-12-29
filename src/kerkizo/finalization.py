"""Resolve track dependencies from the verified question, answer and patch history."""

from .agent import status
from .catalog import deliverable
from .formats import require, tracks


def track_status(s, reviews, past, tid, read, config=None, *, fmt=None):
    catalog = tracks(s)
    require(tid in catalog, "unknown track")
    relevant = {tid}
    if catalog[tid]["role"] == "translation":
        relevant.add(catalog[tid]["source_track_id"])

    owners = {}

    def scope(row, target, entry=None):
        if fmt and target.get("output_format", fmt) != fmt:
            return {"!other-format"}
        if target.get("category") == "scope/unit":
            return None
        ids = set(target.get("check_tracks", []))
        cues = target.get("cue_ids", [])
        if cues:
            rid = row["request"]["base"]["revision_id"]
            if rid not in owners:
                origin = s if rid == s["revision_id"] else read(rid)
                owners[rid] = {
                    c["cue_id"]: t["track_id"]
                    for t in origin["tracks"]
                    for c in t["cues"]
                }
            ids.update(owners[rid][k] for k in cues)
        # An unscoped question is common even when one answer offers a local fix.
        if not ids:
            return None
        ids.update(p["track_id"] for p in (entry or target).get("proposals", []))
        return ids

    def blocks(ids):
        return not ids or bool(relevant.intersection(ids))

    questions = {}
    entries = {}
    for row in reviews:
        q = row["request"]
        items = {i["item_id"]: i for i in q["items"]}
        questions[q["request_id"]] = {
            key for key, item in items.items() if blocks(scope(row, item))
        }
        if not row["head"]:
            continue
        response = row["head"]["response"]
        for entry in response["answers"] + response["notes"]:
            key = entry.get("answer_id", entry.get("note_id"))
            target = items[entry["item_id"]] if "answer_id" in entry else entry
            ids = scope(row, target, entry)
            for token in row["fingerprints"][key]["tokens"]:
                entries[tuple(token)] = ids

    def deferred(issue):
        targets = []
        for ev in issue["evidence"]:
            if ev["kind"] == "review":
                key = (ev["response_id"], ev["entry_id"], ev["response_sha256"])
            elif ev.get("locator", "").startswith("reassess/"):
                _, rid, k = ev["locator"].split("/")
                key = (rid, k, ev.get("sha256"))
            else:
                continue
            targets.append(entries.get(key))
        return not targets or any(map(blocks, targets))

    report = status(s, reviews, past, config)
    live = {c["cue_id"] for c in catalog[tid]["cues"]}
    report["warnings"] = [w for w in report["warnings"] if w["cue_id"] in live]
    report["pending"] = [r for r in report["pending"] if r["track_id"] == tid]
    held = {
        (p["patch_id"], i["issue_id"]): i
        for p in past
        for i in p["issues"]
        if i["decision"] == "defer"
    }
    report["deferred"] = [
        r for r in report["deferred"] if deferred(held[r["patch_id"], r["issue_id"]])
    ]
    todo = []
    for row in report["unprocessed"]:
        if "entry" in row:
            item = row["entry"]
            token = (
                row["response_id"],
                item.get("answer_id", item.get("note_id")),
                row["sha256"],
            )
            if blocks(entries.get(token)):
                todo.append(row)
        else:
            q = row.get("request", row)
            unanswered = row.get("unanswered_ids")
            if unanswered is None:
                unanswered = [i["item_id"] for i in q["items"]]
            missing = [key for key in unanswered if key in questions[q["request_id"]]]
            if missing:
                todo.append(
                    dict(
                        request_id=q["request_id"],
                        base=q["base"],
                        unanswered_ids=missing,
                    )
                )
    report["unprocessed"] = todo
    t = catalog[tid]
    if not deliverable(t):
        report["ineligible"] = [
            "archived" if t.get("archived") else "empty" if not t["cues"] else t["role"]
        ]
    return report

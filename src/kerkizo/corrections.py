"""Translate explicit editing intentions into existing v3 patches."""

from copy import deepcopy

from .api import core
from .effects import attach
from .formats import bounds, encode, keyed, require, sha, tracks, uid
from .translation import cue


def _opinions(unit):
    for x in core("status", unit)["unprocessed"]:
        if "entry" in x:
            entry = x["entry"]
            ref = dict(
                kind="review",
                response_id=x["response_id"],
                response_sha256=x["sha256"],
                entry_id=entry.get("note_id") or entry["answer_id"],
            )
            yield ref, x["base"]


def opinion_refs(unit):
    for ref, _ in _opinions(unit):
        yield ref


def opinion_evidence(action, refs, base):
    ref = action["opinion"]
    origin = next((b for candidate, b in refs if candidate == ref), None)
    require(origin is not None, "unknown or stale opinion")
    if origin == base:
        require("reassess" not in action, "reassess requires an earlier opinion")
        return ref
    require(
        action.get("reassess") is True,
        "Opinion refers to an earlier revision. Compare the original and current "
        "cues, then set reassess=true on the edit action.",
    )
    return dict(
        kind="agent",
        locator=f"reassess/{ref['response_id']}/{ref['entry_id']}",
        sha256=ref["response_sha256"],
    )


def edit(work, track, actions, *, mapping=None):
    work.check()
    s = deepcopy(work.snapshot)
    t = tracks(s)[track]
    if mapping is not None:
        from .production_qa import audit

        require(
            t["role"] == "candidate"
            and all(a["action"] in ("keep", "replace") for a in actions),
            "sample structure requires a new mapping",
        )
        require(not audit(s, track, {}, mapping)["issues"], "stale sample mapping")
    cues = t["cues"]
    byid = keyed(cues, "cue_id")
    refs = list(_opinions(work.unit))
    issues, edits, links, effects = [], [], [], []
    seen = set()
    fields = {
        "keep": {"cue_id"},
        "omit": {"cue_id"},
        "replace": {"cue_id", "text", "layout", "start_ms", "end_ms"},
        "insert": {"text", "layout", "start_ms", "end_ms", "source_ids"},
        "restore": {"cue_id", "source_ids", "also_target_ids"},
    }
    for i, a in enumerate(actions):
        op = a["action"]
        why = a["reason"]
        require(
            why.strip()
            and op in fields
            and a.keys() <= fields[op] | {"action", "reason", "opinion", "reassess"}
            and ("reassess" not in a or a.get("opinion") is not None),
            "invalid edit",
        )
        ref = a.get("opinion")
        evidence = [dict(kind="agent", locator=f"action/{i}", sha256=sha(encode(a)))]
        if ref is not None:
            evidence.append(opinion_evidence(a, refs, work.base))
        iid = f"action-{i}"
        issues.append(
            dict(
                issue_id=iid,
                decision="keep" if op == "keep" else "change",
                reason=why,
                evidence=evidence,
                certainty="confirmed",
            )
        )
        if op != "insert":
            k = a["cue_id"]
            c = byid[k]
            require(k not in seen, "repeated cue action")
            seen.add(k)
        if op == "keep":
            continue
        row = dict(issue=iid, entry=ref, changes=[], reviewed=why)
        if op == "omit":
            lost = [
                l for l in s["links"] if k in l["target_ids"] or k in l["source_ids"]
            ]
            require(
                all(l["target_ids"] == [k] for l in lost),
                "shared link needs explicit review",
            )
            for link in lost:
                s["links"].remove(link)
            row["remove"] = lost
            cues.remove(c)
            row["changes"] = [[track, k, None]]
        elif op == "insert":
            c = cue(a["text"], a["start_ms"], a["end_ms"], a.get("layout", "plain"))
            k = c["cue_id"]
            cues.append(c)
            row["changes"] = [[track, None, k]]
        elif op == "replace":
            left, right = bounds(c)
            new = cue(
                a["text"],
                a.get("start_ms", left),
                a.get("end_ms", right),
                a.get("layout", c["layout"]),
            )
            if any("speaker_id" in line for line in c["lines"]):
                require(len(new["lines"]) == len(c["lines"]), "review speaker changes")
                for old, line in zip(c["lines"], new["lines"], strict=True):
                    if "speaker_id" in old:
                        line["speaker_id"] = old["speaker_id"]
            require(
                any(c[f] != new[f] for f in ("display", "layout", "lines")),
                "unchanged replacement",
            )
            c.update({f: new[f] for f in ("display", "layout", "lines")})
            row["changes"] = [[track, k, k]]
        if op == "restore" or "source_ids" in a:
            keys = a["source_ids"]
            require(keys and t["role"] == "translation", "translation sources")
            more = a.get("also_target_ids", [])
            require(
                set(more) <= byid.keys() - seen and len(set(more)) == len(more),
                "invalid split targets",
            )
            seen.update(more)
            destinations = [k, *more]
            target_ids = set(byid) | {x["cue_id"] for x in cues}
            require(
                not any(
                    set(destinations).intersection(l["target_ids"])
                    or (
                        target_ids.intersection(l["target_ids"])
                        and set(keys).intersection(l["source_ids"])
                    )
                    for l in s["links"]
                ),
                "existing link conflict",
            )
            link = dict(source_ids=keys, target_ids=destinations)
            s["links"].append(link)
            row["add"] = [link]
        if row["changes"]:
            edits.append(iid)
        if row.get("add") or row.get("remove"):
            links.append(iid)
        if ref is not None:
            effects.append(row)
    require(issues, "empty actions")
    if edits:
        cues.sort(key=lambda c: bounds(c)[0])
    src = work.unit / work.intake["brief"]["handoff"]["snapshot_file"]
    if edits or links:
        if "presentation" in s:
            from .output_review import adjust

            adjust(work.snapshot, s)
        p = core("diff", src, s)
        if "presentation_changes" in p:
            old = work.snapshot["presentation"]["events"]
            new = s["presentation"]["events"]
            p["presentation_changes"]["issue_id"] = next(
                f"action-{i}"
                for i, a in enumerate(actions)
                if a["action"] == "omit"
                or a["action"] == "replace"
                and old.get(a["cue_id"]) != new.get(a["cue_id"])
            )
        p["issues"] = issues
        for e in p["edits"]:
            e["issue_ids"] = edits
        p["link_changes"]["issue_ids"] = links
    else:
        p = core("decide", src, dict(base=work.base, issues=issues))
    if effects:
        p = attach(work.unit, "effects-" + uid(), p, effects)
    preview = core("preview", work.unit, p)
    work.check()
    result = dict(patch=p, qa=preview["qa"])
    if mapping is not None:
        updated = deepcopy(mapping)
        sample = tracks(preview["snapshot"])[track]
        updated["sha256"] = sample["srt_sha256"]
        for c, r in zip(sample["cues"], updated["rows"], strict=True):
            require(c["cue_id"] == r["target_id"], "sample order changed")
            r["cue"] = c
        result["mapping"] = updated
    return result

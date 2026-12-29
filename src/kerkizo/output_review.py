"""Fingerprints are local to the cues affected. An edit drops stale decisions."""

from collections import defaultdict

from .formats import base, bounds, index, require, tracks
from .intervals import intersections
from .presentation import (
    adjust_lines,
    digest,
    event,
    reflow_sizes,
    resolved,
    screens,
    set_sizes,
)
from .projection import sources


def relative_order(p, b, t):
    explicit = {k: i for i, k in enumerate(p["order"])}
    rows = sorted(b["cues"] + t["cues"], key=lambda c: bounds(c)[0])
    rank = {
        c["cue_id"]: explicit.get(c["cue_id"], len(explicit) + i)
        for i, c in enumerate(rows)
    }
    result = defaultdict(list)
    for left, right, _ in intersections(rows):
        result[left].append((right, rank[left] < rank[right]))
        result[right].append((left, rank[right] < rank[left]))
    return {k: sorted(items) for k, items in result.items()}


def dependencies(s, *, legacy=False):
    if "presentation" not in s:
        return {}
    p, b, t = sources(s)
    cs = index(s)
    ref = defaultdict(list)
    for link in s["links"]:
        for k in link["target_ids"]:
            ref[k].append([link, [cs[j] for j in link["source_ids"]]])
    signs = {c["cue_id"] for c in t["cues"]}
    rows = sorted(b["cues"] + t["cues"], key=lambda c: bounds(c)[0])
    facts = {}
    positions = {}
    rank = (
        {k: i for i, k in enumerate(p["order"])} if legacy else relative_order(p, b, t)
    )
    for c in rows:
        k = c["cue_id"]
        proof = p["evidence"].get(k)
        facts[k] = digest([p["profile_id"], c, ref[k], proof, cs.get(proof)])
        a = event(p, k, k in signs)
        positions[k] = digest(
            [a, p["styles"][a["style"]], p["info"], rank.get(k) if legacy else None]
        )
    overlap = defaultdict(list)
    for a, z, _ in intersections(rows):
        overlap[a].append(z)
        overlap[z].append(a)
    out = {}
    for k, v in facts.items():
        out["ass/" + k] = digest(
            [
                v,
                positions[k],
                [(facts[x], positions[x]) for x in overlap[k]],
                *([] if legacy else [rank.get(k)]),
            ]
        )
        if k in signs:
            r = p["rules"].get(k)
            if r:
                out["srt/" + k] = digest(
                    [
                        v,
                        r,
                        facts.get(r.get("body_cue_id")),
                        [facts[x] for x in overlap[k]],
                    ]
                )
    return out


def accepted(s, deps):
    done = s.get("presentation_approvals", {})
    legacy = None
    kept = {}
    for k, v in done.items():
        if k not in deps:
            continue
        if v != deps[k]:
            if legacy is None:
                legacy = dependencies(s, legacy=True)
            if legacy.get(k) != v:
                continue
        kept[k] = deps[k]
    return kept


def pending(s):
    deps = dependencies(s)
    done = accepted(s, deps)
    return {k: v for k, v in deps.items() if k not in done}


def transition(s, out, p):
    if "presentation" not in out:
        out.pop("presentation_approvals", None)
        require("presentation_decisions" not in p, "no presentation")
        return
    deps = dependencies(out)
    done = accepted(s, dependencies(s)) if s.get("presentation_approvals") else {}
    kept = {k: v for k, v in done.items() if deps.get(k) == v}
    if approved := p.get("presentation_decisions"):
        require(
            p.get("operation") == "decision"
            and not (
                p["edits"]
                or p["close"]
                or p["resolutions"]
                or p["link_changes"]["add"]
                or p["link_changes"]["remove"]
            )
            and len(p["issues"]) == 1,
            "separate output decision",
        )
        issue = p["issues"][0]
        require(
            issue["decision"] == "keep"
            and issue.get("certainty") == "confirmed"
            and issue["reason"].strip()
            and issue["evidence"],
            "output evidence",
        )
        require(approved.items() <= pending(s).items(), "stale output decision")
        # Validate selected anchors even in a draft with other rules still undecided.
        cues = None
        for k, rule in s["presentation"]["rules"].items():
            if "srt/" + k in approved and rule["mode"] == "inline":
                from .inline import insert

                if cues is None:
                    cues = index(s)
                insert(cues[rule["body_cue_id"]], cues[k], rule)
        kept.update(approved)
    if kept:
        out["presentation_approvals"] = kept
    else:
        out.pop("presentation_approvals", None)


def decide(s, raw, decisions, reason, evidence):
    from .edit import decision

    require(
        reason.strip() and evidence.strip() and decisions,
        "individual output review required",
    )
    issue = dict(
        issue_id="output",
        decision="keep",
        certainty="confirmed",
        reason=reason,
        evidence=[dict(kind="agent", locator=evidence)],
    )
    return dict(
        decision(s, raw, dict(base=base(s, raw), issues=[issue])),
        presentation_decisions=decisions,
    )


def bindings(s):
    if "presentation" not in s:
        return {}
    p, b, t = sources(s)
    rows = {}
    ranks = relative_order(p, b, t)
    for screen, tr in [(False, b), (True, t)]:
        for c in tr["cues"]:
            k = c["cue_id"]
            a = event(p, k, screen)
            # A lock covers linkage even when two styles render identically.
            if name := p["events"].get(k, {}).get("line_style"):
                a["line_style"] = name
            rows[k] = digest(
                [
                    p["info"],
                    ranks.get(k),
                    p["profile_id"],
                    a,
                    p["styles"][a["style"]],
                    p["rules"].get(k),
                    p["evidence"].get(k),
                ]
            )
    return rows


def inherit_lines(p, parents, children):
    """Share unambiguous placement, then partition sizes across a split or merge."""
    events = p["events"]
    attrs = [dict(resolved(p, c["cue_id"])) for c in parents]
    if not any(attrs):
        return
    old, sizes = [], []
    for c, a in zip(parents, attrs, strict=True):
        old.extend(c["lines"])
        sizes.extend(a.pop("line_sizes", [None] * len(c["lines"])))
    common = attrs[0] if all(a == attrs[0] for a in attrs) else {}
    new = [line for c in children for line in c["lines"]]
    sizes = reflow_sizes(old, new, sizes)
    start = 0
    for c in children:
        k = c["cue_id"]
        stop = start + len(c["lines"])
        part = sizes[start:stop]
        events[k] = common
        set_sizes(events, k, part if any(part) else None)
        start = stop


def adjust(s, out, edges=()):
    """Carry unambiguous placements only. Historical decisions stay in history."""
    from copy import deepcopy

    if "presentation" not in s:
        return
    p = s["presentation"]
    before, after = index(s), index(out)
    live = after.keys()
    retired = before.keys() - live
    p = adjust_lines(p, ((before[k], after[k]) for k in p["events"] if k in live))
    if not retired:
        out["presentation"] = p
        return
    p = deepcopy(p)
    parents = defaultdict(set)
    for edge in edges:
        parents[edge["child_id"]].add(edge["parent_id"])
    if parents:
        # Group siblings and restore track order even for a reversed selection.
        order = {key: i for i, key in enumerate(before)}
        groups = defaultdict(list)
        for k in after:
            if k in parents:
                groups[frozenset(parents[k])].append(after[k])
        for ids, children in groups.items():
            original = [before[k] for k in sorted(ids, key=order.get)]
            inherit_lines(p, original, children)
    p["order"] = [k for k in p["order"] if k in live]
    p["events"] = {k: v for k, v in p["events"].items() if k in live}
    p["rules"] = {
        k: v
        for k, v in p["rules"].items()
        if k in live and v.get("body_cue_id") not in retired
    }
    p["evidence"] = {
        k: v for k, v in p["evidence"].items() if k in live and v not in retired
    }
    out["presentation"] = p


def status(s, reviews, past, read, config, fmt, *, cited=None):
    from .finalization import track_status
    from .projection import project

    p, b, t = sources(s)
    report = defaultdict(list)
    refs = set(p["evidence"].values())
    members = [b["track_id"], *screens(p)]
    tids = members.copy()
    for tid, tr in tracks(s).items():
        if tr["role"] == "reference" and any(c["cue_id"] in refs for c in tr["cues"]):
            tids.append(tid)
    for tid in tids:
        r = track_status(s, reviews, past, tid, read, config, fmt=fmt, cited=cited)
        for field, items in r.items():
            if tid not in members and field not in (
                "deferred",
                "unprocessed",
            ):
                continue
            report[field].extend(x for x in items if x not in report[field])
    for c in t["cues"]:
        k = c["cue_id"]
        if k not in p["evidence"]:
            report["missing_evidence"].append(k)
    report["presentation_pending"] = [
        dict(key=k, sha256=v) for k, v in pending(s).items() if k.startswith(fmt + "/")
    ]
    try:
        project(s, fmt)
    except ValueError as e:
        report["invalid"].append(str(e))
    return dict(report)

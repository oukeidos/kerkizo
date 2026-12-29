"""Common v3 changes for the editor and command line."""

from collections import defaultdict
from copy import deepcopy

from . import registration
from .environment import full_verify
from .formats import (
    base,
    canonical,
    encode,
    index,
    keyed,
    names,
    render,
    require,
    sha,
    span_check,
    tracks,
    uid,
    validate,
)
from .impact import impact, pending_rows, translation_only


def actor_of(patch):
    # Old CLI and editor patches both used the same user/editor evidence.
    return patch.get("actor", dict(type="unknown", source="unknown"))


def diff(s, raw, target, reason="direct edit", *, editor=False):
    for k in ("identity", "duration_ms"):
        require(s[k] == target[k], "different " + k)
    before, after = tracks(s), tracks(target)
    require(list(before) == list(after), "track set")
    edits = []
    for tid, t in before.items():
        u = after[tid]
        for k in (
            "role",
            "language",
            "source_track_id",
            "content",
            "label",
            "archived",
        ):
            require(t.get(k) == u.get(k), "track metadata")
        left, right = keyed(t["cues"], "cue_id"), keyed(u["cues"], "cue_id")
        remove = sorted(left.keys() - right.keys())
        put = [c for k, c in right.items() if left.get(k) != c]
        if (
            not remove
            and not put
            and list(left) == list(right)
            and t["serialization"] == u["serialization"]
        ):
            continue
        e = dict(
            track_id=tid,
            remove=remove,
            put=put,
            issue_ids=["edit"],
            lineage=target.get("lineage", {}).get(tid, []),
        )
        if list(left) != list(right):
            e["order"] = list(right)
        if t["serialization"] != u["serialization"]:
            e["serialization"] = u["serialization"]
        edits.append(e)

    def minus(x, y):
        known = {canonical(l) for l in y["links"]}
        return [l for l in x["links"] if canonical(l) not in known]

    if s["links"] == target["links"]:
        remove, add = [], []
    else:
        remove, add = minus(s, target), minus(target, s)
    extra = {}
    if target.get("presentation") != s.get("presentation"):
        extra["presentation_changes"] = dict(
            issue_id="edit", value=deepcopy(target.get("presentation"))
        )
    require(edits or add or remove or extra, "no change")
    actor = (
        dict(type="human", source="editor")
        if editor
        else dict(type="agent", source="cli")
    )
    evidence = dict(
        kind="user" if editor else "agent",
        locator=actor["source"],
        sha256=sha(encode(target)),
    )
    issue = dict(issue_id="edit", decision="change", reason=reason, evidence=[evidence])
    return validate(
        dict(
            schema="subwork.patch.v3",
            identity=s["identity"],
            actor=actor,
            operation="edit",
            **extra,
            patch_id=uid(),
            next_revision_id=uid(),
            base=base(s, raw),
            issues=[issue],
            edits=edits,
            link_changes=dict(
                add=add, remove=remove, issue_ids=["edit"] if add or remove else []
            ),
            resolutions=[],
            close=[],
        ),
        "patch",
    )


def decision(s, raw, data):
    require(data["base"] == base(s, raw), "decision base")
    return validate(
        dict(
            schema="subwork.patch.v3",
            identity=s["identity"],
            actor=dict(type="agent", source="cli"),
            operation="decision",
            base=data["base"],
            patch_id=uid(),
            next_revision_id=uid(),
            issues=data["issues"],
            edits=[],
            link_changes=dict(add=[], remove=[], issue_ids=[]),
            resolutions=data.get("resolutions", []),
            close=data.get("close", []),
        ),
        "patch",
    )


def reverse(s, raw, target, last, *, replacements=None):
    if "visibility" in last:
        return registration.visibility(
            s,
            base(s, raw),
            last["visibility"],
            "restore" if last["operation"] == "archive_track" else "archive",
        )
    if "registration" in last:
        return registration.reverse(s, raw, last)
    target = deepcopy(target)
    live = index(s)
    rename = {}
    for c in index(target).values():
        if c["cue_id"] not in live:
            old_id = c["cue_id"]
            fresh = uid() if replacements is None else replacements[old_id]
            rename[old_id] = fresh
            c["cue_id"] = fresh
    for link in target["links"]:
        for side in ("source_ids", "target_ids"):
            link[side] = [rename.get(k, k) for k in link[side]]
        for span in link.get("spans", []):
            span["cue_id"] = rename.get(span["cue_id"], span["cue_id"])
    if "presentation" in target:
        from .presentation import rename as remap

        target["presentation"] = remap(target["presentation"], rename)
    target["lineage"] = {}
    for e in last["edits"]:
        pairs = []
        for edge in e["lineage"]:
            k = edge["parent_id"]
            pair = dict(parent_id=edge["child_id"], child_id=rename.get(k, k))
            if "child_span" in edge:
                pair["parent_span"] = edge["child_span"]
            if "parent_span" in edge:
                pair["child_span"] = dict(edge["parent_span"], cue_id=pair["child_id"])
            if pair not in pairs:
                pairs.append(pair)
        target["lineage"][e["track_id"]] = pairs
    return dict(
        diff(s, raw, target, "reverse latest edit"),
        operation="reverse",
        reverts_patch_id=last["patch_id"],
    )


def verify_inverse(s, raw, patch, last, previous):
    """Rebuild the exact inverse using only the proposed fresh names.

    A deletion has no live descendants. A merged cue has lost the partition
    of its parents' links. Both must come from the verified parent snapshot.
    """
    require(
        last["patch_id"] == patch.get("reverts_patch_id")
        and last["next_revision_id"] == s["revision_id"]
        and last["base"]["revision_id"] == previous["revision_id"]
        and last.get("operation", "edit") in ("edit", "reverse"),
        "reverse must undo latest edit",
    )
    live = index(s)
    edits = keyed(patch["edits"], "track_id")
    replacements = {}
    for t in previous["tracks"]:
        order = edits.get(t["track_id"], {}).get("order", [])
        for i, c in enumerate(t["cues"]):
            k = c["cue_id"]
            if k not in live:
                require(i < len(order) and order[i] not in live, "reverse fresh ID")
                replacements[k] = order[i]
    require(
        len(set(replacements.values())) == len(replacements), "reverse duplicate ID"
    )
    expected = reverse(s, raw, previous, last, replacements=replacements)
    # A human-conflict resolution can supply its own explanation and proof.
    # All cue data, order, lineage and links must match the reconstructed edit.
    require(
        all(
            patch.get(k) == expected.get(k)
            for k in (
                "identity",
                "base",
                "operation",
                "reverts_patch_id",
                "edits",
                "presentation_changes",
                "link_changes",
                "resolutions",
                "close",
            )
        ),
        "reverse content or archived link changed",
    )


def _edit_tracks(s, out, p, ever, *, verified_inverse=False):
    parents = defaultdict(set)
    moved = set()
    used = set()
    ts = tracks(out)
    seen = set(ever) | index(s).keys()
    for tid, e in keyed(p["edits"], "track_id").items():
        t = ts[tid]
        require(not t.get("archived"), "archived track")
        old = keyed(t["cues"], "cue_id")
        remove = set(e["remove"])
        put = keyed(e["put"], "cue_id")
        require(remove <= old.keys() and not remove & put.keys(), "invalid removal")
        for k, c in put.items():
            require(
                c != old.get(k) and (k in old or k not in seen),
                "unchanged or reused cue",
            )
            seen.add(k)
        new = {k: c for k, c in old.items() if k not in remove} | put
        order = e.get("order", list(old))
        require(len(order) == len(new) and set(order) == new.keys(), "order")
        fmt = e.get("serialization", t["serialization"])
        require(
            remove or put or order != list(old) or fmt != t["serialization"],
            "empty edit",
        )
        # Only inversions of surviving IDs constitute a move.
        rank = {x: i for i, x in enumerate(old)}
        surviving = [x for x in order if x in old]
        for direction in (1, -1):
            high = -len(old) - 1
            for x in surviving[::direction]:
                pos = direction * rank[x]
                if pos < high:
                    moved.add(x)
                high = max(high, pos)
        for row in e["lineage"]:
            a, b = row["parent_id"], row["child_id"]
            require(a in old and b in new, "lineage")
            if "parent_span" in row:
                span_check(row["parent_span"], old[a])
            if "child_span" in row:
                span_check(row["child_span"], new[b])
            parents[b].add(a)
        t.update(cues=[new[k] for k in order], serialization=fmt)
        t["srt_sha256"] = sha(render(t))
        used.update(e["issue_ids"])
    # Only translations and their source transcripts can own live pending rows.
    # Explicit ancestry, ID reuse checks, locks and link validation still cover
    # every track. Avoid a set per unchanged cue on each unrelated track.
    involved = {tid for tid, t in ts.items() if t["role"] == "translation"}
    involved.update(ts[tid]["source_track_id"] for tid in list(involved))
    if full_verify():
        involved = set(ts)
    original = tracks(s)
    for tid in involved:
        surviving = set(names(original[tid]["cues"])).intersection(
            names(ts[tid]["cues"])
        )
        for k in surviving:
            parents[k].add(k)
    links = p["link_changes"]
    require(
        bool(links["issue_ids"]) == bool(links["add"] or links["remove"]), "link issue"
    )
    for link in links["remove"]:
        require(link not in links["add"], "unchanged link")
        out["links"].remove(link)
    out["links"].extend(links["add"])
    if (links["add"] or links["remove"]) and not verified_inverse:
        from .archival import project_links

        project_links(
            s, out, {e["track_id"]: e["lineage"] for e in p["edits"]}, verify=True
        )
    used.update(links["issue_ids"])
    if change := p.get("presentation_changes"):
        require(change["value"] != s.get("presentation"), "unchanged presentation")
        used.add(change["issue_id"])
        if change["value"] is None:
            require(
                p.get("operation") == "reverse", "reverse profile creation explicitly"
            )
            out.pop("presentation")
        else:
            out["presentation"] = deepcopy(change["value"])
    require(
        used == {i["issue_id"] for i in p["issues"] if i["decision"] == "change"},
        "issues",
    )
    return parents, moved, used


def apply(s, raw, p, ever=(), entries=None, *, private_source=False, reversal=None):
    validate(p, "patch")
    require(
        p["base"] == base(s, raw)
        and p["identity"] == s["identity"]
        and p["next_revision_id"] != s["revision_id"],
        "stale base",
    )
    from .adoption import verify

    verify(s, raw, p)
    if "presentation_changes" in p:
        require(
            p.get("operation") in ("edit", "reverse")
            and "registration" not in p
            and "visibility" not in p,
            "presentation edit",
        )
    if "visibility" in p or "registration" in p:
        require("presentation_decisions" not in p, "registration decision")
        return registration.transition(s, p, ever)
    issues = keyed(p["issues"], "issue_id")
    for issue in issues.values():
        for e in issue["evidence"]:
            if e["kind"] != "review":
                continue
            key = (e["response_id"], e["entry_id"])
            require(entries and key in entries, "missing or superseded response")
            fingerprint, x = entries[key]
            require(
                e["response_sha256"] == fingerprint
                and (
                    issue["decision"] == "defer"
                    or x.get("outcome") not in ("hold", "partial")
                ),
                "review evidence",
            )
    # In a store transaction the source is private and read-only. Edits
    # replace cue lists and never mutate individual cues or link objects.
    if private_source:
        out = dict(
            s,
            tracks=[dict(t) for t in s["tracks"]],
            links=list(s["links"]),
            deferred=list(s["deferred"]),
        )
    else:
        out = deepcopy(s)
    out.update(revision_id=p["next_revision_id"], pending=[])
    if reversal is not None:
        verify_inverse(s, raw, p, *reversal)
    parents, moved, used = _edit_tracks(
        s, out, p, ever, verified_inverse=reversal is not None
    )
    tasks = None
    if private_source and not full_verify():
        tasks = translation_only(s, out, parents, moved)
    if tasks is None:
        tasks = impact(s, out, parents, moved)
    catalog = tracks(out)
    for r in p["resolutions"] + p["close"]:
        issue = issues[r["issue_id"]]
        require(
            not used
            and issue["decision"] == "keep"
            and issue.get("certainty") == "confirmed",
            "confirmation",
        )
        if "origin" in r:
            out["deferred"].remove(r["origin"])
            continue
        require(not catalog[r["track_id"]].get("archived"), "restore before review")
        flags = tasks.pop((r["track_id"], r["cue_id"]))
        require(flags == set(r["flags"]), "resolution flags")
        actions = {"reviewed"}
        if "retired" in flags:
            actions = {"retire"}
        elif "untranslated" in flags:
            actions = {"omit"}
        elif "coverage_changed" in flags:
            actions.add("omit")
        require(r["action"] in actions, "resolution action")
    out["deferred"].extend(
        dict(patch_id=p["patch_id"], issue_id=k)
        for k, i in issues.items()
        if i["decision"] == "defer"
    )
    out["pending"] = pending_rows(tasks)
    if "presentation" in s or "presentation" in out or "presentation_decisions" in p:
        from .output_review import transition
        from .presentation import validate as check

        check(out)
        transition(s, out, p)
    return validate(out, "snapshot")

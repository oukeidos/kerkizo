"""Agent checkpoint and human-readable changes reconstructed from immutable history."""

from collections import Counter

from . import history_cache, inspection
from .edit import actor_of
from .formats import canonical, displayed, parse, require, sha, text, tracks
from .i18n import tr
from .registration import describe


def options(args, write=False):
    args = iter(args)
    result = {}
    parameters = (
        {"--through", "--token", "--name"}
        if write
        else {"--actor", "--track", "--since"}
    )
    for flag in args:
        require(flag not in result, "duplicate option")
        if flag in parameters:
            value = next(args, None)
            require(
                isinstance(value, str) and value.strip() and not value.startswith("--"),
                "missing value",
            )
            result[flag] = value
        else:
            require(
                not write and flag in ("--summary", "--since-last-handoff"),
                "unknown option",
            )
            result[flag] = True
    require(
        not ("--since" in result and "--since-last-handoff" in result),
        "ambiguous range",
    )
    require(
        result.get("--actor", "human") in ("human", "agent", "unknown"), "unknown actor"
    )
    return result


def checkpoint(u, s, base, reviews, past):
    path = u / "state/agent-checkpoint.json"
    old = parse(path.read_bytes()) if path.exists() else {}
    initial = past[-1]["base"] if past else base
    start = old.get("base", initial)
    require(
        start == base or any(p["base"] == start for p in past), "invalid checkpoint"
    )
    if old:
        require(
            old["identity"] == s["identity"]
            and old["schema"] == "subwork.checkpoint.v1",
            "foreign checkpoint",
        )
    heads = {
        r["request"]["request_id"]: dict(
            response_id=r["head"]["response"]["response_id"], sha256=r["head"]["sha256"]
        )
        for r in reviews
        if r["head"]
    }
    changes = {k: v for k, v in heads.items() if old.get("heads", {}).get(k) != v}
    token = sha(canonical([s["identity"], base, heads]).encode())
    return (
        path,
        dict(since=start, name=old.get("name"), token=token, new_responses=changes),
        heads,
        old.get("heads", {}),
    )


def acknowledge(s, base, cursor, heads, opts):
    require(opts.get("--through") == base["revision_id"], "stale revision")
    # The revision alone cannot prove the reader saw an answer saved later.
    if heads or "--token" in opts:
        require(
            opts.get("--token") == cursor["token"], "refresh handoff and supply --token"
        )
    return dict(
        schema="subwork.checkpoint.v1",
        identity=s["identity"],
        base=base,
        heads=heads,
        name=opts.get("--name"),
    )


def summary(c):
    if c is not None:
        return dict(
            cue_id=c["cue_id"], text=text(c), display=c["display"], layout=c["layout"]
        )


def differences(edit, before, after):
    tid = edit["track_id"]

    def rows(s):
        return {c["cue_id"]: c for c in tracks(s)[tid]["cues"]}

    left, right = rows(before), rows(after)
    old = [k for k in left if k in right]
    new = [k for k in right if k in left]
    moved = {k for k, j in zip(old, new) if j != k}
    parents = Counter(edge["parent_id"] for edge in edit["lineage"])
    children = Counter(edge["child_id"] for edge in edit["lineage"])
    for key in dict.fromkeys([*left, *right]):
        a, b = left.get(key), right.get(key)
        kinds = []
        if not a:
            kinds.append(
                "merge"
                if children[key] > 1
                else "derived"
                if key in children
                else "add"
            )
        elif not b:
            kinds.append(
                "split"
                if parents[key] > 1
                else "parent"
                if key in parents
                else "delete"
            )
        else:
            if a["lines"] != b["lines"] or a["layout"] != b["layout"]:
                kinds.append("format" if displayed(a) == displayed(b) else "text")
            if a["display"] != b["display"]:
                kinds.append("timing")
            if key in moved:
                kinds.append("order")
            if a != b and not kinds:
                kinds.append("metadata")
        if kinds:
            yield dict(track_id=tid, kinds=kinds, before=summary(a), after=summary(b))


def compare_edits(edits, before, after):
    return [c for e in edits for c in differences(e, before, after)]


def _fingerprint(p, result, events):
    # Bind the human-readable output to both verified snapshots and the patch.
    # Only a digest survives across invocations, never the cue text.
    return sha(canonical([p["base"], result, p["patch_id"], events]).encode())


def confirm_edit(p, result, before, after):
    if (
        p.get("operation") == "edit"
        and actor_of(p)["type"] == "human"
        and len(p["edits"]) == 1
    ):
        e = p["edits"][0]
        if len(e["put"]) == 1 and not (e["remove"] or e["lineage"] or "order" in e):
            events = compare_edits([e], before, after)
            history_cache.confirmed("events", _fingerprint(p, result, events))


def _reuse(past, base, start, read, found):
    """Replay simple field replacements. Reuse only exact previous comparisons."""
    chain = []
    result = base
    for p in past:
        if result["revision_id"] == start:
            break
        if p.get("operation") != "edit" or len(p["edits"]) != 1:
            break
        e = p["edits"][0]
        if e["remove"] or "order" in e or e["lineage"] or len(e["put"]) != 1:
            break
        chain.append((p, e, result))
        result = p["base"]
    if len(chain) < 2 or all(
        r["revision_id"] in found for p, _, r in chain if actor_of(p)["type"] == "human"
    ):
        return
    state = read(result["revision_id"])
    live = {t["track_id"]: {c["cue_id"]: c for c in t["cues"]} for t in state["tracks"]}
    for p, e, r in reversed(chain):
        tid = e["track_id"]
        new = e["put"][0]
        key = new["cue_id"]
        old = live.get(tid, {}).get(key)
        if not old:
            return
        live[tid][key] = new
        if actor_of(p)["type"] != "human" or r["revision_id"] in found:
            continue

        def one(cue, track=tid):
            return dict(tracks=[dict(track_id=track, cues=[cue])])

        rows = compare_edits([e], one(old), one(new))
        if history_cache.matches("events", _fingerprint(p, r, rows)):
            found[r["revision_id"]] = rows


def changes(s, base, past, cursor, opts, read, *, human_events=None):
    start = opts.get("--since", cursor["since"]["revision_id"])
    tid = opts.get("--track")
    require(
        not tid
        or tid in tracks(s)
        or any(p.get("registration", {}).get("track_id") == tid for p in past),
        "unknown track",
    )
    rows = []
    counts = Counter()
    current = s
    if human_events is not None:
        _reuse(past, base, start, read, human_events)
    rid = s["revision_id"]
    for i, p in enumerate(past):
        inspection.report(
            tr("Comparing edits · {current}/{total}").format(current=i, total=len(past))
        )
        if rid == start:
            break
        previous_id = p["base"]["revision_id"]
        prior = None
        actor = actor_of(p)
        if opts.get("--actor", actor["type"]) == actor["type"]:
            # The cold history walk already had both states in memory. A warm
            # prefix only has file proofs, so load its selected pairs on demand.
            events = human_events.get(rid) if human_events is not None else None
            if events is None:
                prior = read(previous_id)
                if current is None:
                    current = read(rid)
            edits = [e for e in p["edits"] if not tid or e["track_id"] == tid]
            links = p["link_changes"]
            protection = p.get("protection", [])
            if tid:
                ids = {
                    c["cue_id"]
                    for state in (prior, current)
                    for c in tracks(state).get(tid, {}).get("cues", [])
                }
                protection = [rule for rule in protection if rule["cue_id"] in ids]
                links = {
                    k: [
                        l
                        for l in links[k]
                        if ids.intersection(l["source_ids"] + l["target_ids"])
                    ]
                    for k in ("add", "remove")
                }
            registration = p.get("registration")
            registered = registration and (not tid or tid == registration["track_id"])
            if (
                registered
                or (p.get("visibility") and p["visibility"] == tid)
                or not tid
                or edits
                or protection
                or links["add"]
                or links["remove"]
            ):
                if events is None:
                    events = compare_edits(edits, prior, current)
                if human_events is not None:
                    result = past[i - 1]["base"] if i else base
                    history_cache.confirmed("events", _fingerprint(p, result, events))
                counts.update(k for c in events for k in c["kinds"])
                row = dict(
                    patch_id=p["patch_id"],
                    base=p["base"],
                    revision_id=rid,
                    actor=actor,
                    operation=p.get("operation", "unknown"),
                )
                if "presentation_changes" in p:
                    from .output_review import bindings

                    a, b = bindings(read(previous_id)), bindings(read(rid))
                    row["presentation_changed"] = sorted(
                        k for k in a.keys() | b.keys() if a.get(k) != b.get(k)
                    )
                    counts["presentation"] += 1
                if "presentation_decisions" in p:
                    row["presentation_decisions"] = list(p["presentation_decisions"])
                if "visibility" in p:
                    row["visibility"] = p["visibility"]
                    counts[p["operation"]] += 1
                if "clone_from" in p:
                    row["clone_from"] = p["clone_from"]
                if registered:
                    row["registration"] = describe(registration)
                    counts[p["operation"]] += 1
                if not opts.get("--summary"):
                    row.update(
                        events=events,
                        lineage=[edge for e in edits for edge in e["lineage"]],
                        links=links,
                        protection=protection,
                        issues=p["issues"],
                    )
                rows.append(row)
        current, rid = prior, previous_id
    require(rid == start, "unknown starting revision")
    return dict(
        schema="subwork.changes.v1",
        base=base,
        since=start,
        checkpoint=cursor,
        counts=dict(counts),
        patches=rows[::-1],
        pending=s["pending"],
    )


def review_log(past, ref, cursor, pending, deferred):
    """Continuous agent writes, newest first. No timestamps or inferred approvals."""
    from .quality import approval

    groups = []
    previous = None
    positions = {}
    manual = 0
    for i, p in enumerate(past):
        pid = p["patch_id"]
        positions[pid] = i
        actor = actor_of(p)["type"]
        if actor == "agent":
            if previous != "agent":
                groups.append(dict(saves=[], human_before=0))
            qa = approval(p)
            groups[-1]["saves"].append(
                dict(
                    patch_id=pid,
                    revision=p["next_revision_id"],
                    operation=p.get("operation", "edit"),
                    edits=bool(
                        p["edits"]
                        or p["link_changes"]["add"]
                        or p["link_changes"]["remove"]
                    ),
                    approval=qa[0] if qa else None,
                    resolutions=len(p["resolutions"]),
                    closed=len(p["close"]),
                )
            )
        elif actor == "human":
            if groups:
                groups[-1]["human_before"] += 1
            else:
                manual += 1
        previous = actor
    return dict(
        revision=ref["revision_id"],
        groups=groups,
        positions=positions,
        manual=manual,
        checkpoint=cursor["name"],
        through=cursor["since"]["revision_id"],
        pending=pending,
        deferred=deferred,
    )

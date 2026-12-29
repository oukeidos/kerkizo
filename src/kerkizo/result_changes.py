"""Project a single review decision onto the two snapshots it was saved with."""

from collections import defaultdict

from .formats import bounds, displayed, require, tracks
from .i18n import tr
from .rounds import differences


def related_ids(target, before, after, edits, earlier):
    ids = set(target.get("cue_ids", []))
    category = target.get("category")
    tids = target.get("check_tracks", [])
    span = target.get("window")
    if ids:
        # IDs are never reused. Follow descendants through earlier saves, not
        # ordinals or a later cue that happens to occupy the same interval.
        for patch in reversed(earlier):
            ids.update(
                {
                    edge["child_id"]
                    for edit in patch["edits"]
                    for edge in edit["lineage"]
                    if edge["parent_id"] in ids
                }
            )
    else:
        for snapshot in (before, after):
            for track in snapshot["tracks"]:
                if tids and track["track_id"] not in tids:
                    continue
                for cue in track["cues"]:
                    left, right = bounds(cue)
                    if category in ("scope/track", "scope/unit"):
                        match = True
                    elif span:
                        match = left < span["end_ms"] and right > span["start_ms"]
                    else:
                        match = left <= target.get("at_ms", -1) < right
                    if match:
                        ids.add(cue["cue_id"])

    neighbors = defaultdict(set)
    for edit in edits:
        for edge in edit["lineage"]:
            a, b = edge["parent_id"], edge["child_id"]
            neighbors[a].add(b)
            neighbors[b].add(a)

    def family(keys):
        found = set(keys)
        todo = list(keys)
        while todo:
            for key in neighbors.get(todo.pop(), ()):
                if key not in found:
                    found.add(key)
                    todo.append(key)
        return found

    direct = family(ids)
    linked = set()
    # A single correspondence hop. A second hop could spill into a sibling
    # translation or a different sentence via a many-to-many mapping.
    if category not in ("scope/track", "scope/unit"):
        for snapshot in (before, after):
            for link in snapshot["links"]:
                a, b = link["source_ids"], link["target_ids"]
                if direct.intersection(a):
                    linked.update(b)
                if direct.intersection(b):
                    linked.update(a)
    return direct, family(linked) - direct


def compare(past, read, result, target, *, unit=None):
    from .effects import resolve

    pid = result.get("closed_by", result["patch_id"])
    position = next((i for i, p in enumerate(past) if p["patch_id"] == pid), None)
    require(position is not None, tr("Decision record missing. Reopen the episode."))
    patch = past[position]
    issue = result.get("issue_id")
    if "closed_by" in result:
        origin = dict(patch_id=result["patch_id"], issue_id=issue)
        issue = next(
            (c["issue_id"] for c in patch["close"] if c["origin"] == origin), None
        )
    decisions = {i["issue_id"]: i for i in patch["issues"]}
    require(
        issue in decisions or (issue is None and target is None),
        tr("Review decision not found."),
    )
    decision = decisions.get(issue)
    before = read(patch["base"]["revision_id"])
    after = read(patch["next_revision_id"])
    direct, linked = (
        related_ids(target, before, after, patch["edits"], past[position + 1 :])
        if target is not None
        else (set(), set())
    )
    events, related = [], []
    old_tracks, new_tracks = tracks(before), tracks(after)
    for edit in patch["edits"]:
        tid = edit["track_id"]
        old, new = old_tracks[tid], new_tracks[tid]
        positions = [
            {cue["cue_id"]: (n, cue) for n, cue in enumerate(track["cues"], 1)}
            for track in (old, new)
        ]
        for event in differences(edit, before, after):
            for side, mapping in zip(("before", "after"), positions):
                if cue := event[side]:
                    number, raw = mapping[cue["cue_id"]]
                    cue.update(number=number, text=displayed(raw))
            key = (event["after"] or event["before"])["cue_id"]
            events.append(event)
            if issue in edit["issue_ids"] and (key in direct or key in linked):
                event["linked"] = key in linked
                related.append(event)

    related.sort(key=lambda event: event["linked"])
    links = patch["link_changes"]

    def counts(keys):
        return tuple(
            sum(
                keys is None
                or (
                    issue in links["issue_ids"]
                    and bool(keys.intersection(link["source_ids"] + link["target_ids"]))
                )
                for link in links[op]
            )
            for op in ("add", "remove")
        )

    return dict(
        **resolve(unit, patch, decision, target, events, past[:position]),
        **(
            {"presentation": patch["presentation_changes"]}
            if "presentation_changes" in patch
            else {}
        ),
        patch_id=pid,
        decision=decision,
        later_lineage=[
            [edge for e in p["edits"] for edge in e["lineage"]]
            for p in reversed(past[:position])
        ],
        events=events,
        related=related,
        ambiguous=sum(
            e["kind"] == "review" or e.get("locator", "").startswith("reassess/")
            for e in (decision["evidence"] if decision else [])
        )
        > 1
        or any(
            issue in e["issue_ids"] and len(e["issue_ids"]) > 1 for e in patch["edits"]
        ),
        links=counts(None),
        related_links=counts(direct),
        tracks={
            e["track_id"]: {
                k: v for k, v in new_tracks[e["track_id"]].items() if k != "cues"
            }
            for e in patch["edits"]
        },
    )

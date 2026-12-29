"""Endpoint comparison and playback spans. Never match by subtitle number."""

from collections import defaultdict

from . import alignment, presentation
from .formats import bounds, canonical, displayed, require, tracks
from .i18n import tr


def blocks(events, duration, pad=1000, gap=500):
    require(
        all(type(n) is int and 0 <= n <= 60000 for n in (pad, gap)),
        tr("Padding and gaps must be 0–60000 ms"),
    )
    spans = []
    for e in events:
        for cue in e["after"] or e["before"]:
            l, r = bounds(cue)
            spans.append((max(0, l - pad), min(duration, r + pad)))
    out = []
    for l, r in sorted(spans):
        if out and l <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], r)
        else:
            out.append([l, r])
    return out


def attributes(s):
    links = defaultdict(list)
    for link in s.get("links", []):
        value = canonical(link)
        for k in link["source_ids"] + link["target_ids"]:
            links[k].append(value)
    p = s.get("presentation")
    for t in s["tracks"]:
        tid = t["track_id"]
        for c in t["cues"]:
            k = c["cue_id"]
            style = None
            if p and tid in [p["body"], *presentation.screens(p)]:
                e = presentation.event(p, k, tid != p["body"])
                style = [
                    e,
                    p["styles"].get(e["style"]),
                    p["events"].get(k),
                    p["rules"].get(k),
                    p.get("evidence", {}).get(k),
                    p["info"],
                ]
            yield k, (sorted(links[k]), style)


def families(left, right, edges):
    seen = set()
    for k in dict.fromkeys([*left, *right]):
        if k in seen:
            continue
        todo = [k]
        group = set()
        while todo:
            x = todo.pop()
            if x not in group:
                group.add(x)
                todo.extend(edges.get(x, ()))
        seen.update(group)
        yield [
            [
                side[x][1]
                for x in sorted(
                    (key for key in group if key in side), key=lambda k: side[k][0]
                )
            ]
            for side in (left, right)
        ]


def compare(a, b, patches=(), *, track=None, kind=None, pair=None, pad=1000, gap=500):
    old, new = tracks(a), tracks(b)
    require(track is None or track in old or track in new, "unknown track")
    events = []
    changes = []
    edges = defaultdict(set)
    decisions = []
    for p in patches:
        for edit in p["edits"]:
            for e in edit["lineage"]:
                x, y = e["parent_id"], e["child_id"]
                edges[x].add(y)
                edges[y].add(x)
        if p["issues"] or p.get("protection"):
            decisions.append(
                {
                    k: p[k]
                    for k in (
                        "patch_id",
                        "operation",
                        "actor",
                        "issues",
                        "resolutions",
                        "close",
                        "protection",
                        "presentation_decisions",
                    )
                    if k in p
                }
            )
    attrs, updated = dict(attributes(a)), dict(attributes(b))

    def add(tid, l, r, kinds, relation="id"):
        if (
            kinds
            and (track is None or track == tid)
            and (kind is None or kind in kinds)
        ):
            events.append(
                dict(
                    track_id=tid,
                    before=l,
                    after=r,
                    kinds=sorted(set(kinds)),
                    relation=relation,
                )
            )

    if pair:
        left, right = pair
        require(
            left in old and right in new and left != right,
            tr("Choose two tracks to compare"),
        )
        source = dict(tracks=[old[left], new[right]], links=b.get("links", []))
        for row in alignment.groups(source, left, right):
            add(
                right,
                row["left"],
                row["right"],
                alignment.differences(row),
                row["relation"],
            )
    else:
        for tid in dict.fromkeys([*old, *new]):

            def meta(t):
                return {
                    k: v
                    for k, v in t.get(tid, {}).items()
                    if k not in ("cues", "srt_sha256")
                }

            if meta(old) != meta(new):
                changes.append(dict(track_id=tid, before=meta(old), after=meta(new)))
            left, right = (
                {
                    c["cue_id"]: (i, c)
                    for i, c in enumerate(ts.get(tid, {}).get("cues", []))
                }
                for ts in (old, new)
            )
            common = [k for k in left if k in right]
            moved = {
                x for x, y in zip(common, (k for k in right if k in left)) if x != y
            }
            for l, r in families(left, right, edges):
                kinds = []
                if not l or not r:
                    kinds.append("add" if r else "delete")
                elif len(l) != 1 or len(r) != 1 or l[0]["cue_id"] != r[0]["cue_id"]:
                    kinds.append(
                        "split"
                        if len(l) < len(r)
                        else "merge"
                        if len(l) > len(r)
                        else "structure"
                    )
                else:
                    x, y = l[0], r[0]
                    k = x["cue_id"]
                    if k in moved:
                        kinds.append("order")
                    if [
                        v.get("speaker_id") for v in x["lines"] if "speaker_id" in v
                    ] != [v.get("speaker_id") for v in y["lines"] if "speaker_id" in v]:
                        kinds.append("speaker")
                    if displayed(x) != displayed(y):
                        kinds.append("text")
                    if x["layout"] != y["layout"] or (
                        x["lines"] != y["lines"] and displayed(x) == displayed(y)
                    ):
                        kinds.append("format")
                    if bounds(x) != bounds(y) or x.get("speech") != y.get("speech"):
                        kinds.append("timing")
                    if x != y and not kinds:
                        kinds.append("metadata")
                    if attrs[k][0] != updated[k][0]:
                        kinds.append("links")
                    if attrs[k][1] != updated[k][1]:
                        kinds.append("format")
                add(tid, l, r, kinds)
    events.sort(key=lambda e: bounds((e["after"] or e["before"])[0]))
    return dict(
        events=events,
        blocks=blocks(events, b["duration_ms"], pad, gap),
        decisions=decisions,
        tracks=changes,
        presentation_changed=a.get("presentation") != b.get("presentation"),
    )

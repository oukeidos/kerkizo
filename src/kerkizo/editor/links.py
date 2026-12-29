"""Project existing correspondences through the editor's unsaved lineage."""

from collections import Counter, defaultdict

from ..archival import project_links
from ..formats import canonical, index, text
from ..i18n import tr

SIDES = ("source_ids", "target_ids")


def projected_span(span, original, live, descendants):
    """Move offsets only when the original text has a verifiable placement."""
    key = span["cue_id"]
    start, end = span["start"], span["end"]
    if key in live:
        if text(live[key])[start:end] == span["quote"]:
            return span
        return None
    old = text(original[key])
    children = descendants[key]
    if len(children) == 1:
        # A merge can include new separators. Repeated text is ambiguous.
        child = children[0]
        body = text(live[child])
        offset = body.find(old)
        if offset >= 0 and offset == body.rfind(old):
            return dict(span, cue_id=child, start=start + offset, end=end + offset)
    elif children:
        # Splitting on a line break removes the separator from both pieces.
        parts = [text(live[k]) for k in children]
        for separator in ("", "\n"):
            if separator.join(parts) != old:
                continue
            at = 0
            for child, part in zip(children, parts):
                if at <= start and end <= at + len(part):
                    return dict(span, cue_id=child, start=start - at, end=end - at)
                at += len(part) + len(separator)
    return None


def refresh_links(base, state, rank):
    if not base["links"]:
        state["links"] = []
        return
    live = index(state)
    original = index(base)
    owner = {c["cue_id"]: t["track_id"] for t in state["tracks"] for c in t["cues"]}
    descendants = defaultdict(list)
    parents = Counter()
    for edges in state["lineage"].values():
        for edge in edges:
            child = edge["child_id"]
            descendants[edge["parent_id"]].append(child)
            parents[child] += 1
    for children in descendants.values():
        children.sort(key=rank.__getitem__)

    groups = {}
    projected = []
    # Rebuild from the saved links so undo and repeated edits cannot attach
    # unrelated cues based on their times or lose an intermediate generation.
    for row in base["links"]:
        link = {}
        for side in SIDES:
            ids = {
                child
                for k in row[side]
                for child in ([k] if k in live else descendants[k])
            }
            link[side] = sorted(ids, key=rank.__getitem__)
        if not all(link.values()):
            continue
        spans = [
            moved
            for v in row.get("spans", [])
            if (moved := projected_span(v, original, live, descendants))
        ]
        if spans:
            link["spans"] = spans
        # Collapse only identical merged sides, within one pair of tracks.
        # Separate quoted links retain which opposite cue each quote covers.
        for side, other in (SIDES, SIDES[::-1]):
            if not row.get("spans") and all(parents[k] > 1 for k in link[side]):
                key = (side, tuple(link[side]), owner[link[other][0]])
                if key in groups:
                    groups[key][other].extend(link[other])
                else:
                    groups[key] = link
                    projected.append(link)
                break
        else:
            projected.append(link)
    for (side, _, _), group in groups.items():
        other = "target_ids" if side == "source_ids" else "source_ids"
        group[other] = sorted(set(group[other]), key=rank.__getitem__)
    state["links"] = list({canonical(v): v for v in projected}.values())
    # Archive policy also validates inverse patches. Keep its exact projection.
    project_links(base, state, state["lineage"])


def quote_notice(before, after):
    if before["links"] is after["links"]:
        return ""

    def spans(snapshot):
        return {
            canonical(v): v for row in snapshot["links"] for v in row.get("spans", [])
        }

    old, new = spans(before), spans(after)
    if old == new:
        return ""
    retired = [old[k]["quote"] for k in old.keys() - new.keys()]
    added = [new[k]["quote"] for k in new.keys() - old.keys()]
    moved = sum((Counter(retired) & Counter(added)).values())
    lost = Counter(retired) - Counter(added)
    parts = []
    if moved:
        parts.append(tr("Partial quotes carried over · {moved}").format(moved=moved))
    if lost:
        quote = next(iter(lost)).replace("\n", " / ")
        parts.append(
            tr(
                "Partial quotes unlinked {value} “{value2}” · Check pending translations"
            ).format(value=lost.total(), value2=quote[:32])
        )
    if len(added) > moved:
        parts.append(
            tr("Partial quotes restored · {value}").format(value=len(added) - moved)
        )
    return " · ".join(parts)

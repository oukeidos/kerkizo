"""Only the link projection forced by active cue replacement may touch an archive."""

from collections import defaultdict

from .formats import canonical, index, require, text


def project_links(base, target, lineage, *, verify=False):
    frozen = {
        c["cue_id"] for t in base["tracks"] if t.get("archived") for c in t["cues"]
    }
    if not frozen:
        return

    def attached(row):
        return row["source_ids"][0] in frozen or row["target_ids"][0] in frozen

    live = index(target)
    rank = {k: i for i, k in enumerate(live)}
    children = defaultdict(set)
    for edges in lineage.values():
        for edge in edges:
            if edge["parent_id"] not in live:
                children[edge["parent_id"]].add(edge["child_id"])
    wanted = {}
    for row in base["links"]:
        if not attached(row):
            continue
        link = {}
        for side in ("source_ids", "target_ids"):
            ids = set()
            for k in row[side]:
                if k in live:
                    ids.add(k)
                else:
                    ids.update(children[k])
            link[side] = sorted(ids, key=rank.__getitem__)
        if not link["source_ids"] or not link["target_ids"]:
            continue
        spans = [
            span
            for span in row.get("spans", [])
            if span["cue_id"] in live
            and text(live[span["cue_id"]])[span["start"] : span["end"]] == span["quote"]
        ]
        if spans:
            link["spans"] = spans
        wanted[canonical(link)] = link
    actual = {canonical(r) for r in target["links"] if attached(r)}
    if verify:
        require(actual == wanted.keys(), "archived link")
    elif actual != wanted.keys():
        target["links"] = [r for r in target["links"] if not attached(r)] + list(
            wanted.values()
        )

"""Optional, content-addressed decision evidence. Never a publication gate."""

from copy import deepcopy
from pathlib import Path

from .formats import encode, parse, require, sha
from .production import guard, run_path
from .rounds import differences


def signature(event):
    return [
        event["track_id"],
        *((event[side] or {}).get("cue_id") for side in ("before", "after")),
    ]


def header(p):
    return dict(
        schema="subwork.effects.v1",
        base=p["base"],
        result=p["next_revision_id"],
        patch=p["patch_id"],
    )


def select(p, issue, row, events):
    require(
        issue["decision"] == "change" and row["issue"] == issue["issue_id"],
        "wrong decision",
    )
    ref = row["entry"]
    again = dict(
        kind="agent",
        locator=f"reassess/{ref['response_id']}/{ref['entry_id']}",
        sha256=ref["response_sha256"],
    )
    require(
        ref["kind"] == "review"
        and (ref in issue["evidence"] or again in issue["evidence"]),
        "wrong review",
    )
    tracks = {e["track_id"] for e in p["edits"] if row["issue"] in e["issue_ids"]}
    actual = row["changes"]
    require(
        isinstance(actual, list) and isinstance(row.get("reviewed", ""), str),
        "invalid scope",
    )
    picked = [e for e in events if e["track_id"] in tracks and signature(e) in actual]
    require(len(picked) == len(actual), "not a changed cue")
    links = p["link_changes"]
    counts = []
    for op in ("add", "remove"):
        chosen = row.get(op, [])
        require(
            isinstance(chosen, list)
            and all(
                k in links[op] and row["issue"] in links["issue_ids"] for k in chosen
            ),
            "wrong link",
        )
        counts.append(len(chosen))
    if "presentation_sha256" in row:
        change = p["presentation_changes"]
        require(
            row["issue"] == change["issue_id"]
            and sha(encode(change)) == row["presentation_sha256"],
            "wrong presentation effect",
        )
    else:
        require(picked or any(counts), "empty effect")
    return picked, counts


def attach(unit, name, patch, rows):
    """Return a new patch. Write evidence only into a fresh runs directory."""
    from .api import core

    u = Path(unit).resolve()
    guard(u)
    p = deepcopy(patch)
    old = core("open", u)["snapshot"]
    new = core("preview", u, p)["snapshot"]
    events = [c for e in p["edits"] for c in differences(e, old, new)]
    issues = {i["issue_id"]: i for i in p["issues"]}
    seen = set()
    require(rows, "missing effects")
    for row in rows:
        select(p, issues[row["issue"]], row, events)
        key = (row["issue"], row["entry"]["response_id"], row["entry"]["entry_id"])
        require(key not in seen, "duplicate effect")
        seen.add(key)
    raw = encode(dict(header(p), rows=rows))
    folder = run_path(u, name)
    path = folder / "effects.json"
    ev = dict(kind="agent", locator=str(path.relative_to(u)), sha256=sha(raw))
    for iid in {r["issue"] for r in rows}:
        issues[iid]["evidence"].append(ev)
    core("preview", u, p)
    folder.mkdir(parents=True)
    with path.open("xb") as f:
        f.write(raw)
    return p


def resolve(unit, p, issue, target, events, later):
    if not unit or not issue or not target:
        return {}
    try:
        files = [
            e
            for e in issue["evidence"]
            if e["kind"] == "agent" and e["locator"].endswith("/effects.json")
        ]
        if len(files) != 1:
            return {}
        ev = files[0]
        root, name, file = ev["locator"].split("/")
        require(root == "runs" and file == "effects.json", "location")
        path = run_path(unit, name) / file
        require(not path.is_symlink() and path.is_file(), "not a file")
        raw = path.read_bytes()
        require(sha(raw) == ev["sha256"], "hash")
        data = parse(raw)
        require(all(data[k] == v for k, v in header(p).items()), "patch")
        key = target.get("note_id") or target.get("answer_id")
        (row,) = [
            r
            for r in data["rows"]
            if r["issue"] == issue["issue_id"]
            and r["entry"]["entry_id"] == key
            and r["entry"]["response_id"] == target["response_id"]
            and r["entry"]["response_sha256"] == target["response_sha256"]
        ]
        picked, counts = select(p, issue, row, events)
        ids = {e["after"]["cue_id"] for e in picked if e["after"]}
        for op in ("add", "remove"):
            for link in row.get(op, []):
                ids.update(link["source_ids"] + link["target_ids"])
        changed = []
        for patch in reversed(later):
            touched = {
                k
                for e in patch["edits"]
                for k in e["remove"] + [c["cue_id"] for c in e["put"]]
            }
            for op in ("add", "remove"):
                for link in patch["link_changes"][op]:
                    touched.update(link["source_ids"] + link["target_ids"])
            if ids & touched or (
                "presentation_sha256" in row and "presentation_changes" in patch
            ):
                changed.append(patch["patch_id"])
        return dict(
            confirmed=picked, confirmed_links=counts, effect=row, review_signal=changed
        )
    except (
        OSError,
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
        RecursionError,
        RuntimeError,
    ):
        return {}

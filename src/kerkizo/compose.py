"""Stable interleaving of explicit immutable final SRT revisions."""

from .catalog import deliverable
from .formats import bounds, render, require, sha, tracks


def compose(u, current, revs, proof, spec, path):
    from .store import checked_read, load, unchanged

    policy = spec.get("overlap", "reject")
    require(
        set(spec) <= {"tracks", "overlap"} and policy in ("keep", "reject"),
        "composition rule",
    )
    refs = spec["tracks"]
    require(
        isinstance(refs, list)
        and len(refs) >= 2
        and len({r["track_id"] for r in refs}) == len(refs),
        "unique final tracks required",
    )
    require(
        not path.resolve().is_relative_to(u)
        or path.resolve().is_relative_to(u / "exports"),
        "use exports or a new path outside the unit",
    )
    rows = []
    counts = {}
    checks = dict(proof)
    for ref in refs:
        rid, tid = ref["revision_id"], ref["track_id"]
        require(
            set(ref) == {"track_id", "revision_id", "sha256"} and rid in revs,
            "unknown final revision",
        )
        s, _ = load(u, rid, checks)
        t = tracks(s)[tid]
        require(
            s["identity"] == current["identity"]
            and deliverable(t)
            and ref["sha256"] == t["srt_sha256"],
            "invalid final source",
        )
        file = u / "final" / f"{tid}-{rid}.srt"
        require(
            not file.is_symlink() and checked_read(file, checks) == render(t),
            "final changed",
        )
        rows.extend(t["cues"])
        counts[tid] = len(t["cues"])
    rows.sort(key=lambda c: bounds(c)[0])
    end = overlaps = 0
    for c in rows:
        left, right = bounds(c)
        overlaps += left < end
        end = max(end, right)
    require(
        not overlaps or policy == "keep",
        f"{overlaps} overlapping cues, verify before setting overlap=keep",
    )
    raw = render(
        dict(
            cues=rows, serialization=dict(newline="lf", trailing_newlines=1, bom=False)
        )
    )
    require(unchanged(checks), "composition source changed")
    from .turns import output_path

    with output_path(path, u).open("xb") as f:
        f.write(raw)
    return dict(
        schema="subwork.composition.v1",
        manifest=dict(tracks=refs, overlap=policy),
        order="start_ms,manifest,cue",
        overlaps=overlaps,
        cues=len(rows),
        counts=counts,
        sha256=sha(raw),
    )

"""Compare two pinned tracks without inferring editorial approval."""

from .alignment import groups, normalized
from .formats import bounds, names, require, text, tracks


def describe(c):
    return dict(
        id=c["cue_id"], text=text(c), display=c["display"], speech=c.get("speech")
    )


def correspondence(snapshot, source, display, *, omissions=None, reference=None):
    ts = tracks(snapshot)
    omit = omissions or {}
    require(
        set(omit) <= set(names(ts[source]["cues"]))
        and all(isinstance(r, str) and r.strip() for r in omit.values()),
        "omission reason or source",
    )
    require(
        not any(
            set(l["source_ids"]) & set(omit)
            and set(l["target_ids"]) & set(names(ts[display]["cues"]))
            for l in snapshot["links"]
        ),
        "linked omission",
    )
    filtered = dict(
        ts[source], cues=[c for c in ts[source]["cues"] if c["cue_id"] not in omit]
    )
    local = dict(snapshot, tracks=[filtered, ts[display]])
    rows = []
    for g in groups(local, source, display):
        a, b = g["left"], g["right"]
        shape = (
            "unmatched"
            if not a or not b
            else "pair"
            if len(a) == len(b) == 1
            else "split"
            if len(a) == 1
            else "merge"
            if len(b) == 1
            else "many"
        )

        def body(cs):
            return "".join("".join(normalized(c).split()) for c in cs)

        equal = bool(a and b and body(a) == body(b))
        overlap = bool(
            a
            and b
            and max(bounds(a[0])[0], bounds(b[0])[0])
            < min(bounds(a[-1])[1], bounds(b[-1])[1])
        )
        rows.append(
            dict(
                source_ids=names(a),
                display_ids=names(b),
                source=[describe(c) for c in a],
                display=[describe(c) for c in b],
                relation=shape,
                match=g["relation"],
                text_equal=equal,
                overlap=overlap,
                needs_review=g["relation"] != "linked"
                and (not equal or not overlap or g["relation"] == "ambiguous"),
            )
        )
    screen = []
    if reference is not None:
        t = ts[reference]
        require(t["role"] == "reference" and not t.get("archived"), "screen reference")
        screen = [describe(c) for c in t["cues"]]
    return dict(
        revision_id=snapshot["revision_id"],
        source=source,
        display=display,
        rows=rows,
        omissions=omit,
        screen=screen,
    )

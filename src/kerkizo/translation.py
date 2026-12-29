"""Build a v3 candidate or translation from reviewed, ID-based rows."""

from collections import defaultdict
from copy import deepcopy

from .api import core
from .formats import (
    bounds,
    import_srt,
    index,
    names,
    render,
    require,
    sha,
    tracks,
    uid,
    window,
)


def cue(text, start_ms, end_ms, layout="plain"):
    require(
        isinstance(text, str)
        and all(x.strip() for x in text.split("\n"))
        and "\r" not in text,
        "blank or invalid text",
    )
    return dict(
        cue_id=uid(),
        display=window(start_ms, end_ms),
        layout=layout,
        lines=[dict(text=x) for x in text.split("\n")],
    )


def build(
    snapshot,
    source,
    target,
    language,
    rows,
    *,
    sample=None,
    omissions=None,
    candidate=False,
):
    ts = tracks(snapshot)
    src = ts[source]
    require(
        src["role"] == "transcript" and not src.get("archived") and target not in ts,
        "translation tracks",
    )
    ids = names(src["cues"])
    byid = index(snapshot)
    order = {k: i for i, k in enumerate(ids)}
    screens = {
        c["cue_id"]
        for t in ts.values()
        if t["role"] == "reference" and not t.get("archived")
        for c in t["cues"]
    }
    require(type(candidate) is bool, "candidate flag")
    data = []
    inherited = set()
    if sample is not None:
        track = ts[sample["track"]]
        require(
            track["role"] == "candidate"
            and sample["source"] == source
            and track["language"] == language
            and not track.get("archived")
            and sample["sha256"] == track["srt_sha256"],
            "sample changed",
        )
        require(
            names(track["cues"]) == [r["target_id"] for r in sample["rows"]],
            "sample coverage",
        )
        for r in sample["rows"]:
            item = byid[r["target_id"]]
            require(
                item == r["cue"]
                and [byid[k] for k in r["source_ids"]] == r["sources"]
                and (not r["screen_id"] or byid[r["screen_id"]] == r["screen"])
                and (not r["display_id"] or byid[r["display_id"]] == r["view"]),
                "sample or source changed",
            )
            inherited.update(r["source_ids"])
            data.append(
                (dict(r, sample_id=r["target_id"]), dict(deepcopy(item), cue_id=uid()))
            )
    for row in rows:
        require(
            row.keys()
            <= {
                "source_ids",
                "text",
                "start_ms",
                "end_ms",
                "layout",
                "screen_id",
                "kind",
                "display_id",
            },
            "translation row fields",
        )
        keys = row.get("source_ids", [])
        require(not inherited.intersection(keys), "duplicate sample source")
        ref = row.get("screen_id")
        require(bool(keys) != bool(ref), "choose source or screen")
        require(not ref or ref in screens, "unknown screen")
        kind = row.get("kind", "screen" if ref else "speech")
        require(kind in (["screen"] if ref else ["speech", "lyrics"]), "row kind")
        start, end = (
            bounds(byid[ref])
            if ref
            else (bounds(byid[keys[0]])[0], bounds(byid[keys[-1]])[1])
        )
        a, b = row.get("start_ms", start), row.get("end_ms", end)
        require(not ref or (start, end) == (a, b), "screen time differs")
        c = cue(row["text"], a, b, row.get("layout", "plain"))
        data.append((dict(row, kind=kind, source_ids=keys), c))
    require(data, "empty translation")
    data.sort(key=lambda pair: bounds(pair[1]))
    last = 0
    covered = {}
    linked = defaultdict(list)
    mapping = []
    for r, c in data:
        a, b = bounds(c)
        require(last <= a < b <= snapshot["duration_ms"], "overlap or invalid display")
        last = b
        keys = r["source_ids"]
        require(
            isinstance(keys, list)
            and set(keys) <= order.keys()
            and sorted(set(keys), key=order.get) == keys,
            "invalid source ids",
        )
        for k in keys:
            require(covered.setdefault(k, keys) == keys, "conflicting source groups")
            left, right = bounds(byid[k])
            require(left < b and a < right, "source outside translation")
        if keys:
            linked[tuple(keys)].append(c["cue_id"])
        screen = r.get("screen_id")
        require(
            bool(keys) != bool(screen) and (r["kind"] == "screen") == bool(screen),
            "invalid sample source",
        )
        if screen:
            require(
                screen in screens and bounds(byid[screen]) == (a, b), "screen changed"
            )
        view = r.get("display_id")
        if view:
            require(
                view in byid
                and bounds(byid[view])[0] < b
                and a < bounds(byid[view])[1],
                "unknown display",
            )
        mapping.append(
            dict(
                target_id=c["cue_id"],
                source_ids=keys,
                sources=[byid[k] for k in keys],
                cue=c,
                kind=r["kind"],
                sample_id=r.get("sample_id"),
                screen_id=screen,
                screen=byid[screen] if screen else None,
                display_id=view,
                view=byid[view] if view else None,
            )
        )
    omit = omissions or {}
    require(
        set(omit) <= order.keys() - covered.keys()
        and all(v.strip() for v in omit.values()),
        "invalid omission",
    )
    missing = [k for k in ids if k not in covered and k not in omit]
    require(candidate or not missing, "unaccounted sources")
    t = import_srt(
        b"",
        target,
        language,
        "candidate" if candidate else "translation",
        None if candidate else source,
    )
    t["cues"] = [c for _, c in data]
    t["serialization"]["trailing_newlines"] = 1
    raw = render(t)
    t["srt_sha256"] = sha(raw)
    links = (
        []
        if candidate
        else [dict(source_ids=list(k), target_ids=v) for k, v in linked.items()]
    )
    edges = {k: l for l in links for k in l["target_ids"]}
    for row in mapping:
        row["link"] = edges.get(row["target_id"])
    return (
        t,
        links,
        dict(
            track=target,
            source=source,
            sha256=sha(raw),
            rows=mapping,
            omissions=omit,
            omitted_sources={k: byid[k] for k in omit},
            missing=missing,
        ),
    )


def translation(work, *, reason, **options):
    work.check()
    t, links, mapping = build(work.snapshot, **options)
    patch = core(
        "add-track",
        work.unit,
        t,
        "--links",
        links,
        "--reason",
        reason,
        "--base",
        work.base["revision_id"],
        "--preview",
    )
    work.check()
    return dict(patch=patch, mapping=mapping, srt=render(t).decode())

"""Project a single immutable working state into a release candidate."""

from . import ass, inline
from . import presentation as pr
from .formats import bounds, displayed, render, require, sha, tracks, window
from .i18n import tr
from .intervals import intersections
from .production_qa import audit


def sources(s):
    ts = tracks(s)
    p = s["presentation"]
    members = [ts[k] for k in pr.screens(p)]
    if len(members) == 1:
        screen = members[0]
    else:
        screen = dict(
            cues=sorted(
                (c for tr in members for c in tr["cues"]), key=lambda c: bounds(c)[0]
            )
        )
    return p, ts[p["body"]], screen


def candidates(s, key):
    p, b, t = sources(s)
    a, z = bounds(next(c for c in t["cues"] if c["cue_id"] == key))
    holes = []
    join = []
    inside = []
    edge = a
    for c in b["cues"]:
        l, r = bounds(c)
        if l >= z:
            break
        if r <= a:
            continue
        if l > edge:
            holes.append([edge, l])
        if a <= l and r <= z and len(c["lines"]) <= 2:
            inside.append(c["cue_id"])
            if len(c["lines"]) == 1:
                join.append(c["cue_id"])
        edge = max(edge, r)
    if edge < z:
        holes.append([edge, z])
    return dict(solo=holes, join=join, inline=inside)


def flatten(p, body, signs, loss):
    rows = {c["cue_id"]: (c, [c["cue_id"]]) for c in body}
    for c in signs:
        k = c["cue_id"]
        rule = p["rules"].get(k)
        require(rule, "missing SRT rule " + k)
        loss.append(
            dict(cue_id=k, original=displayed(c), rule=rule, display=c["display"])
        )
        if rule["mode"] == "omit":
            continue
        key = k
        text = rule.get("short_text", displayed(c))
        ids = [k]
        l, r = bounds(c)
        if rule["mode"] in ("join", "inline"):
            key = rule["body_cue_id"]
            other, bids = rows[key]
            ids += bids
            if rule["mode"] == "inline":
                require(len(bids) == 1, tr("Duplicate SRT annotation · ") + key)
                rows[key] = inline.insert(other, c, rule), ids
                continue
            require(
                len(bids) == 1 and len(other["lines"]) == 1,
                "duplicate or two-line join",
            )
            l, r = bounds(other)
            text += "\n" + displayed(other)
        x, y = rule.get("window_ms", [l, r])
        require(
            bounds(c)[0] <= x < y <= bounds(c)[1] and (key == k or x <= l < r <= y),
            "outside display",
        )
        require(len(text.splitlines()) <= 2, "third line")
        rows[key] = (
            dict(
                cue_id=key,
                display=window(x, y),
                layout="plain",
                lines=[dict(text=v) for v in text.split("\n")],
            ),
            ids,
        )
    pairs = sorted(rows.values(), key=lambda pair: bounds(pair[0])[0])
    cues = [c for c, _ in pairs]
    require(not list(intersections(cues)), "SRT overlap")
    return cues, [dict(ids=ids, window_ms=list(bounds(c))) for c, ids in pairs]


def project(s, fmt, policy=None):
    require("presentation" in s, "no presentation")
    pr.validate(s)
    p, b, t = sources(s)
    body, signs = b["cues"], t["cues"]
    require(fmt in ("ass", "srt"), "format")
    loss = []
    warnings = []
    metrics = []
    if fmt == "srt":
        cues, rows = flatten(p, body, signs, loss)
        output = dict(b, cues=cues)
        raw = render(output)
        if cues and output["serialization"]["trailing_newlines"] == 0 and not body:
            raw = render(
                dict(
                    output,
                    serialization=dict(output["serialization"], trailing_newlines=1),
                )
            )
        by_id = {c["cue_id"]: c for c in body}
        require(
            [row["ids"][-1] for row in rows if row["ids"][-1] in by_id] == list(by_id),
            "body order",
        )
        for row, c in zip(rows, cues, strict=True):
            k = row["ids"][-1]
            if k in by_id:
                shown = displayed(c)
                if len(row["ids"]) > 1:
                    rule = p["rules"][row["ids"][0]]
                    if rule["mode"] == "inline":
                        shown = inline.without_gloss(by_id[k], c, rule)
                    else:
                        shown = shown.partition("\n")[2]
                require(shown == displayed(by_id[k]), "body text changed")
        qa = audit(dict(tracks=[output]), b["track_id"], policy or {})
        metrics = qa["metrics"]
        # Let either member of a joined row find the same readability warning.
        joined = {row["ids"][-1]: row for row in rows if len(row["ids"]) > 1}
        for issue in qa["issues"]:
            if row := joined.get(issue["cue_id"]):
                issue = dict(issue, ids=row["ids"], span=row["window_ms"])
            warnings.append(issue)
        dropped = ["style", "layer", "position"]
        if any("line_sizes" in a or "line_style" in a for a in p["events"].values()):
            dropped.append("line_sizes")
        loss.append(dict(dropped=dropped))
    else:
        items = [
            (c, pr.event(p, c["cue_id"], screen))
            for screen, cs in [(False, body), (True, signs)]
            for c in cs
        ]
        ranks = {k: i for i, k in enumerate(p["order"])}
        items.sort(
            key=lambda pair: (
                ranks.get(pair[0]["cue_id"], len(ranks)),
                bounds(pair[0])[0],
            )
        )
        raw = ass.write(p, items)
        rows = []
        for c, a in items:
            x, y = bounds(c)
            rows.append(
                dict(
                    ids=[c["cue_id"]],
                    window_ms=[x // 10 * 10, y // 10 * 10],
                    delta_ms=[-(x % 10), -(y % 10)],
                    event=a,
                )
            )
            if "pos" in a and any(
                n > int(p["info"]["PlayRes" + d]) for d, n in zip("XY", a["pos"])
            ):
                warnings.append(dict(cue_id=c["cue_id"], rule="outside canvas"))
        readability(items, policy or {}, warnings, metrics)
        attrs = {c["cue_id"]: a for c, a in items}
        visible = {c["cue_id"]: len(displayed(c).replace("\n", "")) for c, _ in items}
        for i, j, span in intersections(
            sorted(body + signs, key=lambda c: bounds(c)[0])
        ):

            def region(k):
                a = attrs[k]
                return (
                    a.get("pos")
                    or (int(a.get("an", p["styles"][a["style"]]["Alignment"])) - 1) // 3
                )

            metrics.append(
                dict(ids=[i, j], span=list(span), chars=visible[i] + visible[j])
            )
            if region(i) == region(j):
                warnings.append(dict(ids=[i, j], rule="placement", span=span))
    return raw, dict(
        profile=p["profile_id"],
        format=fmt,
        version=1,
        sha256=sha(raw),
        configuration=pr.digest(p),
        rows=rows,
        loss=loss,
        warnings=warnings,
        metrics=metrics,
    )


def readability(items, policy, warnings, metrics):
    """Sum reading rates only while events coexist. Half-open, centisecond spans."""
    from collections import defaultdict

    edges = defaultdict(list)
    live = {}
    for c, _ in items:
        a, b = [v // 10 * 10 for v in bounds(c)]
        key = c["cue_id"]
        lines = displayed(c).split("\n")
        count = sum(map(len, lines))
        values = dict(
            max_lines=len(lines),
            max_line_chars=max(map(len, lines)),
            speed_cps=count * 1000 / (b - a),
            min_ms=b - a,
        )
        edges[a].append((key, values))
        edges[b].append((key, None))
        for rule, n in values.items():
            if rule in policy and (
                n < policy[rule] if rule == "min_ms" else n > policy[rule]
            ):
                warnings.append(
                    dict(
                        rule=rule,
                        cue_id=key,
                        detail=n,
                        span=[a, b],
                        exception=policy.get("exceptions", {}).get(key, {}).get(rule),
                    )
                )
    times = sorted(edges)
    for start, stop in zip(times, times[1:]):
        for k, values in edges[start]:
            if values is not None:
                live[k] = values
            else:
                live.pop(k, None)
        if len(live) < 2:
            continue
        total = {
            rule: sum(v[rule] for v in live.values())
            for rule in ("max_lines", "speed_cps")
        }
        interval = dict(ids=list(live), span=[start, stop])
        metrics.append(dict(**interval, simultaneous=total))
        for rule, n in total.items():
            if rule in policy and n > policy[rule]:
                warnings.append(dict(**interval, rule="combined_" + rule, detail=n))

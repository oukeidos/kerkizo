"""Reconcile separated millisecond cues with a flattened SRT and a static ASS."""

from collections import defaultdict
from copy import deepcopy

from . import ass, projection
from .editor.cue_index import CueIndex
from .formats import (
    bounds,
    displayed,
    import_srt,
    render,
    require,
    sha,
    tracks,
    validate,
)
from .i18n import tr


class Choice(ValueError):
    def __init__(self, field, options):
        self.field = field
        self.options = options
        super().__init__(
            tr("Check conversion mapping · {field} · {options}").format(
                field=field, options=options
            )
        )


def convert(
    state,
    split,
    merged,
    raw,
    *,
    body,
    screen,
    labels=None,
    preview=None,
    choices=None,
    confirmations=None,
):
    require(
        "presentation" not in state and len(split["tracks"]) == 2,
        tr("Check settings or two-track copy"),
    )
    state = dict(state, links=state.get("links", []))
    target = deepcopy(state)
    b, t = tracks(target)[body], tracks(target)[screen]
    base = b["cues"]
    separate, signs = split["tracks"]
    require(
        separate["language"] == b["language"]
        and t["role"] == "other"
        and body != screen,
        tr("Check conversion tracks"),
    )
    if "identity" in state:
        require(
            t.get("content") == "signs" and not t["cues"],
            tr("Empty screen text track required"),
        )
    else:
        require(not t["cues"] or t["cues"] == signs["cues"], tr("Check screen track"))
        t.update(content="signs", language=b["language"])
    t.update(cues=deepcopy(signs["cues"]), serialization=signs["serialization"])
    flat = import_srt(merged, "flat", b["language"], "other")
    selected = tracks(preview)[body] if preview else b
    if preview:
        require(
            state["identity"] == preview["identity"]
            and state["links"] == preview["links"]
            and render(selected) == merged,
            tr("Different edition, links or combined SRT"),
        )
    aligned = render(selected) == merged
    rows = selected["cues"] if aligned else flat["cues"]
    remain = dict(choices or {})

    def pick(key, options):
        chosen = remain.pop(key, None)
        if chosen is not None:
            require(chosen in options, tr("Check conversion choice ") + key)
            return chosen
        if len(options) != 1:
            raise Choice(key, list(options))
        return next(iter(options))

    parts = separate["cues"]
    idx = CueIndex(parts)
    signs_idx = CueIndex(t["cues"])
    old = CueIndex(base)
    rules = {}
    assigned = {}
    used = set()
    for n, row in enumerate(rows):
        a, z = bounds(row)
        text = displayed(row)

        def hits(index):
            return [index.rows[i] for i in index.intersect(a, z)]

        options = {}
        for c in hits(idx):
            caption = displayed(c)
            if text == caption:
                options[c["cue_id"]] = (c, None, None)
            elif text.endswith("\n" + caption):
                prefix = text[: -len(caption) - 1]
                for sign in hits(signs_idx):
                    key = c["cue_id"] + "/" + sign["cue_id"]
                    options[key] = (c, sign, prefix)
        for sign in hits(signs_idx):
            if displayed(sign) == text:
                options["solo/" + sign["cue_id"]] = (None, sign, text)
        require(options, tr("Combined SRT and split text differ · ") + str(n + 1))
        c, sign, prefix = options[pick("srt/" + str(n + 1), options)]
        if c:
            key = c["cue_id"]
            require(key not in assigned, tr("Duplicate body text"))
            if aligned:
                current = row
            else:
                possible = {v["cue_id"]: v for v in hits(old)}
                exact = {
                    k: v
                    for k, v in possible.items()
                    if displayed(v) in (displayed(c), text)
                }
                if exact:
                    possible = exact
                else:
                    possible["new"] = c
                current = possible[pick("body/" + key, possible)]
            kept = deepcopy(current)
            if displayed(kept) != displayed(c):
                kept.update(lines=deepcopy(c["lines"]), layout=c["layout"])
            kept["display"] = deepcopy(c["display"])
            require(kept["cue_id"] not in used, tr("Duplicate ID"))
            used.add(kept["cue_id"])
            assigned[key] = kept
        if sign:
            key = sign["cue_id"]
            require(key not in rules, tr("Duplicate screen text"))
            rule = dict(
                mode="join" if c else "solo",
                window_ms=[a, z],
                reason=tr("Compare combined SRT and split copy"),
            )
            if c:
                rule["body_cue_id"] = kept["cue_id"]
            if prefix != displayed(sign):
                rule["short_text"] = prefix
            rules[key] = rule
    require(len(assigned) == len(parts), tr("Missing body text"))
    b.update(
        cues=[assigned[c["cue_id"]] for c in parts], serialization=flat["serialization"]
    )
    removed = set(old.rank) - used
    require(
        not any(
            removed.intersection(link["source_ids"] + link["target_ids"])
            for link in state["links"]
        ),
        tr("Linked deletion target. Check links first."),
    )
    for sign in t["cues"]:
        k = sign["cue_id"]
        if k not in rules:
            if "omit/" + k not in remain:
                raise Choice("omit/" + k, [tr("Reason for SRT omission")])
            reason = remain.pop("omit/" + k)
            require(reason.strip(), tr("SRT omission reason required · omit/") + k)
            rules[k] = dict(mode="omit", reason=reason)
    lookup = defaultdict(list)
    for track in [b, t]:
        track["srt_sha256"] = sha(render(track))
        for c in track["cues"]:
            lookup[
                track["track_id"], displayed(c), tuple(x // 10 * 10 for x in bounds(c))
            ].append(c["cue_id"])
    labels = labels or ["Label"]
    report = ass.inspect(raw)
    require(report["status"] == "editable", tr("Check editable ASS range"))
    matches = {}
    for event in report["events"]:
        track = screen if event["style"] in labels else body
        line = str(event["line"])
        exact = lookup[track, event["text"], bounds(event)]
        candidates = tracks(target)[track]["cues"]
        options = (
            exact
            or [
                c["cue_id"]
                for c in candidates
                if displayed(c) == event["text"]
                or (bounds(c)[0] < bounds(event)[1] and bounds(c)[1] > bounds(event)[0])
            ]
            or [c["cue_id"] for c in candidates]
        )
        matches[line] = pick("ass/" + line, options)
    require(not remain, tr("Unused selection"))
    target = ass.attach(
        target, raw, body, screen, labels, matches, confirmations=confirmations
    )
    target["presentation"]["rules"] = rules
    # The imported ASS is a reference, not an observation of the picture.
    target["presentation"]["evidence"] = {}
    require(
        projection.project(target, "srt")[0] == merged, tr("SRT reproduction mismatch")
    )
    old_by_id = {c["cue_id"]: c for c in base}
    changes = [
        dict(before=old_by_id.get(c["cue_id"]), after=c)
        for c in b["cues"]
        if c != old_by_id.get(c["cue_id"])
    ]
    return target, dict(
        registered=len(base),
        merged=len(rows),
        body=len(parts),
        screen=len(t["cues"]),
        links=len(target["links"]),
        removed=sorted(removed),
        changes=changes,
        matches=matches,
        rules=rules,
    )


def prepare(work, s, args):
    from . import document
    from .formats import parse
    from .store import load

    def read(key):
        path = args.pop(key)
        expected = work.verify_inputs([path])[path]
        data = (work.unit / path).read_bytes()
        require(sha(data) == expected, "input changed")
        return data

    import json

    from .formats import _unique

    split = document.validate(json.loads(read("split"), object_pairs_hook=_unique))
    merged = read("merged")
    raw = read("file")
    preview = None
    if "revision" in args:
        plan = parse(read("revision"))
        ref = plan["guard"]["base"]
        original, data = load(work.unit, ref["revision_id"])
        require(
            sha(data) == ref["snapshot_sha256"]
            and original["links"] == s["links"]
            and tracks(original)[args["body"]] == tracks(s)[args["body"]],
            tr("Base version changed"),
        )
        preview = validate(plan["preview"]["snapshot"], "snapshot")
    return convert(s, split, merged, raw, preview=preview, **args)

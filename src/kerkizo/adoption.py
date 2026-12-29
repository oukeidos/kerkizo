"""Build a reviewable cue edit from explicit IDs pinned to one snapshot."""

from copy import deepcopy

from .edit import diff
from .formats import canonical, displayed_line, encode, keyed, require, tracks
from .i18n import tr

FIELDS = ("text", "display", "timing", "speaker", "breaks")
PREFIX = "adopt/v1/"


def copy_fields(a, b, fields, *, legacy=False, allow_drop_speech=False):
    left, right = a["lines"], b["lines"]
    if "display" in fields or "timing" in fields:
        a["display"] = deepcopy(b["display"])
    if "timing" in fields:
        if "speech" in b:
            a["speech"] = deepcopy(b["speech"])
        else:
            require(
                "speech" not in a or allow_drop_speech,
                tr(
                    "Choose display to retain speech timing. Removal requires allow_drop_speech=true."
                ),
            )
            a.pop("speech", None)
    if "breaks" in fields:
        require(
            "text" in fields
            or "".join(v["text"] for v in left) == "".join(v["text"] for v in right),
            tr("Text must match to import only line breaks."),
        )
        if len(left) != len(right):
            require(
                "speaker" in fields or not any("speaker_id" in v for v in left),
                tr("Check speaker layout first."),
            )
        a["layout"] = b["layout"]
        a["lines"] = [dict(text=v["text"]) for v in right]
        if "speaker" not in fields:
            for x, y in zip(a["lines"], left):
                if "speaker_id" in y:
                    x["speaker_id"] = y["speaker_id"]
    if "text" in fields or "speaker" in fields:
        require(
            len(a["lines"]) == len(right),
            tr("Line counts differ. Select line breaks too."),
        )
        for x, y in zip(a["lines"], right, strict=True):
            if "text" in fields:
                x["text"] = (
                    displayed_line(b, y)
                    if not legacy and a["layout"] == "plain"
                    else y["text"]
                )
            if "speaker" in fields:
                x.pop("speaker_id", None)
                if "speaker_id" in y:
                    x["speaker_id"] = y["speaker_id"]


def select(t, ids):
    require(
        isinstance(ids, list) and len(ids) == len(set(ids)), "duplicate cue selection"
    )
    cues = keyed(t["cues"], "cue_id")
    require(set(ids) <= cues.keys(), "unknown cue")
    return [cues[k] for k in ids]


def needs_consent(a, b, fields):
    return a["language"] != b["language"] and bool(
        set(fields) & {"text", "breaks", "structure", "fragments"}
    )


def drops_speech(left, right, fields):
    if "structure" in fields:
        return any("speech" in cue for cue in left)
    return "timing" in fields and any(
        "speech" in a and "speech" not in b for a, b in zip(left, right)
    )


def build(s, raw, spec, *, editor=False, legacy=False, historical=False):
    from .formats import base

    require(isinstance(spec, dict), "adoption spec")
    extra = (
        {"parents", "remove_links"}
        if spec.get("fields") == ["structure"]
        else {"pieces"}
        if spec.get("fields") == ["fragments"]
        else set()
    )
    if "allow_drop_speech" in spec:
        require(spec["allow_drop_speech"] is True, "allow_drop_speech must be true")
        extra.add("allow_drop_speech")
    if "allow_cross_language" in spec:
        require(
            spec["allow_cross_language"] is True,
            tr("Accepting another language requires consent."),
        )
        extra.add("allow_cross_language")
    require(
        set(spec)
        == {"base", "target", "source", "target_ids", "source_ids", "fields", "reason"}
        | extra,
        "adoption spec",
    )
    require(spec["base"] == base(s, raw), "stale base")
    require(
        spec["target"] != spec["source"] and spec["reason"].strip(), "target or reason"
    )
    result = deepcopy(s)
    a, b = tracks(result)[spec["target"]], tracks(s)[spec["source"]]
    require(not a.get("archived") and not b.get("archived"), "archived track")
    left = select(a, spec["target_ids"])
    right = select(b, spec["source_ids"])
    fields = spec["fields"]
    if not legacy and needs_consent(a, b, fields):
        require(
            spec.get("allow_cross_language") is True,
            tr("Set allow_cross_language=true to import another language."),
        )
    allow_drop = historical or spec.get("allow_drop_speech", False)
    if fields == ["structure"]:
        require(
            allow_drop or not drops_speech(left, right, fields),
            tr(
                "Structural changes remove speech timing and require allow_drop_speech=true."
            ),
        )
        replace_group(result, a, left, right, spec)
    elif fields == ["fragments"]:
        fragments(left, right, spec["pieces"])
    else:
        require(
            isinstance(fields, list)
            and fields
            and set(fields) <= set(FIELDS)
            and not {"timing", "display"} <= set(fields)
            and len(fields) == len(set(fields)),
            "invalid fields",
        )
        require(
            left and len(left) == len(right),
            tr("Specify mapping or choose structural changes."),
        )
        for x, y in zip(left, right, strict=True):
            copy_fields(x, y, fields, legacy=legacy, allow_drop_speech=allow_drop)
    from .archival import project_links

    project_links(s, result, result.get("lineage", {}))
    if "presentation" in s and ("breaks" in fields or "structure" in fields):
        from .output_review import adjust

        adjust(s, result, result.get("lineage", {}).get(a["track_id"], []))
    patch = diff(s, raw, result, spec["reason"], editor=editor)
    patch["issues"][0]["evidence"] = [
        dict(kind="source", locator=PREFIX + canonical(spec), sha256=b["srt_sha256"])
    ]
    return patch


def prepare(u, spec, *, editor=False):
    from .store import load, project

    snap, raw = load(u, project("open", u)["base"]["revision_id"])
    patch = build(snap, raw, spec, editor=editor)
    preview = project("editor-preview" if editor else "preview", u, encode(patch))
    return patch, preview


def lost_links(s, ids):
    return [
        r for r in s["links"] if ids.intersection(r["source_ids"] + r["target_ids"])
    ]


def replace_group(result, a, left, right, spec):
    from uuid import NAMESPACE_URL, uuid5

    require(right, "empty replacement")
    if left:
        start = a["cues"].index(left[0])
        require(
            a["cues"][start : start + len(left)] == left, "select contiguous targets"
        )
    old = set(spec["target_ids"])
    require(lost_links(result, old) == spec["remove_links"], "review removed links")
    parents = spec["parents"]
    require(
        isinstance(parents, dict) and set(parents) == set(spec["source_ids"]),
        "specify parents",
    )
    lineage = []
    created = []
    for c in right:
        k = c["cue_id"]
        keys = parents[k]
        require(
            isinstance(keys, list) and len(keys) == len(set(keys)) and set(keys) <= old,
            "unknown parent",
        )
        child = str(uuid5(NAMESPACE_URL, canonical([spec["base"], a["track_id"], k])))
        created.append(dict(deepcopy(c), cue_id=child))
        lineage.extend(dict(parent_id=x, child_id=child) for x in keys)
    require({row["parent_id"] for row in lineage} == old, "unaccounted target")
    result["lineage"] = {a["track_id"]: lineage}
    result["links"] = [
        r
        for r in result["links"]
        if not old.intersection(r["source_ids"] + r["target_ids"])
    ]
    if left:
        a["cues"][start : start + len(left)] = created
    else:
        a["cues"].extend(created)
    a["cues"].sort(key=lambda c: c["display"]["start_ms"])


def fragments(left, right, pieces):
    from .formats import span_check

    require(
        len(left) == 1
        and right
        and len(left[0]["lines"]) == 1
        and isinstance(pieces, list)
        and pieces,
        "choose a single-line target",
    )
    known = keyed(left + right, "cue_id")
    used = set()
    for piece in pieces:
        require(
            set(piece) == {"start", "end", "cue_id", "quote"}
            and type(piece["start"]) is int
            and type(piece["end"]) is int
            and piece["start"] >= 0,
            "invalid piece",
        )
        span_check(piece, known[piece["cue_id"]])
        used.add(piece["cue_id"])
    require(all(c["cue_id"] in used for c in right), "unused source")
    left[0]["lines"][0]["text"] = "".join(piece["quote"] for piece in pieces)


def verify(s, raw, p, *, historical=False):
    from .formats import parse

    for issue in p["issues"]:
        for item in issue["evidence"]:
            locator = item.get("locator", "")
            if locator.startswith(PREFIX + "{"):
                spec = parse(locator.removeprefix(PREFIX).encode())
                for legacy in (True, False) if historical else (False,):
                    try:
                        expected = build(
                            s,
                            raw,
                            spec,
                            editor=p["actor"]["type"] == "human",
                            legacy=legacy,
                            historical=historical,
                        )
                    except ValueError:
                        if historical and legacy:
                            continue
                        raise
                    if p == dict(
                        expected,
                        patch_id=p["patch_id"],
                        next_revision_id=p["next_revision_id"],
                    ):
                        break
                else:
                    raise ValueError("adoption provenance mismatch")

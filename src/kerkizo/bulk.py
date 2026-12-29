"""Fast path for common subsets of the pinned v3 schema.

Anything outside this strict subset goes through the unmodified validator.
The semantic timeline, link, identity and SRT checks always run afterwards.
"""

import re

SCHEMA = "447138669fa5f524244fbcf8f2bc5eb027253c7aac28aafedef9e85b58b94952"
identifier = re.compile("[A-Za-z0-9][A-Za-z0-9_-]{0,95}").fullmatch
fingerprint = re.compile("[0-9a-f]{64}").fullmatch


slug = re.compile("[a-z0-9][a-z0-9-]{0,95}").fullmatch


def _ms(value):
    return type(value) is int and 0 <= value < 2**53


def header(value, kind):
    """Accept only exact common metadata shapes in the pinned schema."""
    if kind == "id":
        return type(value) is str and identifier(value)
    if kind == "ms":
        return _ms(value)
    if kind == "range":
        return (
            type(value) is dict
            and value.keys() == {"start_ms", "end_ms"}
            and all(map(_ms, value.values()))
        )
    if kind != "identity" or type(value) is not dict:
        return False
    names = {"project_id", "unit_id", "edition_id"}
    return (
        value.keys() == names | {"media_sha256", "audio_index"}
        and all(type(value[k]) is str and slug(value[k]) for k in names)
        and type(value["media_sha256"]) is str
        and fingerprint(value["media_sha256"])
        and _ms(value["audio_index"])
    )


def cue(row):
    if not (
        row.keys() <= {"cue_id", "display", "layout", "lines", "origin", "speech"}
        and identifier(row["cue_id"])
    ):
        return False
    for field in ("display", "speech"):
        if field == "speech" and field not in row:
            continue
        d = row[field]
        if d.keys() != {"start_ms", "end_ms"} or any(
            type(v) is not int or not 0 <= v < 2**53 for v in d.values()
        ):
            return False
    lines = row["lines"]
    if not (
        type(lines) is list
        and lines
        and (
            row["layout"] == "plain"
            or (row["layout"] == "dialogue" and len(lines) == 2)
        )
    ):
        return False
    for line in lines:
        t = line["text"]
        if not (
            line.keys() <= {"text", "speaker_id"}
            and type(t) is str
            and t.strip()
            and "\r" not in t
            and "\n" not in t
        ):
            return False
        if "speaker_id" in line and not identifier(line["speaker_id"]):
            return False
    if "origin" in row:
        if type(row["origin"]) is not list or not row["origin"]:
            return False
        for src in row["origin"]:
            if not (
                src.keys() == {"source_sha256", "locator"}
                and fingerprint(src["source_sha256"])
                and type(src["locator"]) is str
                and src["locator"].strip()
            ):
                return False
    return True


def envelope(s, flags):
    """Return an equivalent, smaller schema input, or the original for diagnostics."""
    try:
        if any(type(s[k]) is not list for k in ("tracks", "pending", "links")):
            return s
        tracks = []
        for t in s["tracks"]:
            if type(t["cues"]) is not list or not all(map(cue, t["cues"])):
                return s
            tracks.append(dict(t, cues=[]))
        extra = []
        for link in s["links"]:
            if "spans" in link:
                extra.append(link)
                continue
            if link.keys() != {"source_ids", "target_ids"}:
                return s
            for ids in link.values():
                if not (
                    type(ids) is list
                    and ids
                    and len(set(ids)) == len(ids)
                    and all(map(identifier, ids))
                ):
                    return s
        seen = set()
        for row in s["pending"]:
            if row.keys() != {"track_id", "cue_id", "flags"}:
                return s
            k = row["track_id"], row["cue_id"]
            f = row["flags"]
            if not (
                all(map(identifier, k))
                and type(f) is list
                and f
                and len(f) == len(set(f))
                and set(f) <= flags
            ):
                return s
            item = (k, tuple(f))
            if item in seen:
                return s
            seen.add(item)
        return dict(s, tracks=tracks, links=extra, pending=[])
    except (KeyError, TypeError, AttributeError):
        return s

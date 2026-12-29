"""Strict v3 documents, UTF-8 SRT and byte-based identity checks."""

import hashlib
import json
import os
import re
import uuid
from datetime import datetime
from functools import cache, lru_cache
from importlib.resources import files
from pathlib import Path

from . import bulk, inspection
from .environment import full_verify
from .i18n import tr


def require(ok, message):
    if not ok:
        raise ValueError(message)


def uid():
    return str(uuid.uuid4())


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def digest(path):
    with Path(path).open("rb") as f:
        if not inspection.active():
            return hashlib.file_digest(f, "sha256").hexdigest()
        size = os.fstat(f.fileno()).st_size
        h = hashlib.sha256()
        inspection.report(tr("Checking fingerprint · {percent}%").format(percent=0))
        buf = bytearray(2**20)
        view = memoryview(buf)
        while count := f.readinto(buf):
            h.update(view[:count])
            pct = min(100, 100 * f.tell() // max(size, 1))
            inspection.report(
                tr("Checking fingerprint · {percent}%").format(percent=pct)
            )
        return h.hexdigest()


def encode(data):
    # Only newly created large snapshots and independent documents change layout.
    # Existing input hashes always use the original file bytes.
    if (
        isinstance(data, dict)
        and (
            data.get("schema") == "subwork.snapshot.v3"
            or data.get("format") == "subwork"
        )
        and isinstance(data.get("tracks"), list)
        and any(
            isinstance(t, dict)
            and isinstance(t.get("cues"), list)
            and len(t["cues"]) >= 250
            for t in data["tracks"]
        )
    ):
        return (
            json.dumps(
                data, ensure_ascii=False, separators=(",", ":"), allow_nan=False
            ).encode()
            + b"\n"
        )
    return (
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode() + b"\n"
    )


def _unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def _invalid(number):
    raise ValueError("only integer numbers are accepted")


def parse(raw):
    return json.loads(
        raw.decode("utf8"),
        object_pairs_hook=_unique,
        parse_float=_invalid,
        parse_constant=_invalid,
    )


def base(s, raw):
    return dict(revision_id=s["revision_id"], snapshot_sha256=sha(raw))


schema_raw = files("kerkizo").joinpath("v3.schema.json").read_bytes()
schema = parse(schema_raw)
bulk_enabled = sha(schema_raw) == bulk.SCHEMA
flags = frozenset(schema["$defs"]["flags"]["items"]["enum"])


def date_time(value):
    if not isinstance(value, str):
        return True
    return bool(
        re.fullmatch(
            r"\d{4}-\d\d-\d\d[Tt]\d\d:\d\d:\d\d(?:\.\d+)?(?:[Zz]|[+-]\d\d:\d\d)", value
        )
        and datetime.fromisoformat(value.upper()).tzinfo
    )


@cache
def _validators():
    # A query with known documents and standard metadata needs no schema engine.
    from jsonschema import Draft202012Validator, FormatChecker

    formats = FormatChecker()
    formats.checks("date-time", raises=ValueError)(date_time)
    return {
        kind: Draft202012Validator(
            {"$defs": schema["$defs"], "$ref": "#/$defs/" + kind},
            format_checker=formats,
        )
        for kind in schema["$defs"]
    }


def shape(data, kind):
    checked = data
    fast = bulk_enabled and not full_verify()
    if fast and bulk.header(data, kind):
        return data
    if kind == "snapshot" and fast:
        checked = bulk.envelope(data, flags)
    if (
        kind == "patch"
        and fast
        and isinstance(data, dict)
        and isinstance(data.get("registration"), dict)
    ):
        # The pinned patch definition references exactly $defs/track here.
        # Skip only the cue array already checked by the same fast track path.
        track = data["registration"]
        if isinstance(track.get("cues"), list):
            shape(track, "track")
            checked = dict(data, registration=dict(track, cues=[]))
    if kind == "track" and fast and isinstance(data, dict):
        try:
            if type(data.get("cues")) is list and all(map(bulk.cue, data["cues"])):
                checked = dict(data, cues=[])
        except (KeyError, AttributeError, TypeError):
            pass
    validator = _validators()[kind]
    err = next(validator.iter_errors(checked), None)
    if err and checked is not data:
        err = next(validator.iter_errors(data), None)
    if err:
        raise ValueError(f"{kind} {err.json_path}: {err.validator} validation failed")
    return data


def keyed(rows, key):
    result = {r[key]: r for r in rows}
    require(len(result) == len(rows), f"duplicate {key}")
    return result


def tracks(s):
    return keyed(s["tracks"], "track_id")


def names(cues):
    return [c["cue_id"] for c in cues]


def index(s):
    return {c["cue_id"]: c for t in s["tracks"] for c in t["cues"]}


def text(c):
    return "\n".join(x["text"] for x in c["lines"])


def bounds(c):
    return c["display"]["start_ms"], c["display"]["end_ms"]


def window(l, r):
    return dict(start_ms=l, end_ms=r)


def bound(d, limit):
    require(0 <= d["start_ms"] < d["end_ms"] <= limit, "invalid time range")


def times(t, limit=2**53 - 1):
    last = 0
    for c in t["cues"]:
        bound(c["display"], limit)
        if "speech" in c:
            bound(c["speech"], limit)
        start, _ = bounds(c)
        require(start >= last, "cue order")
        last = start


# Timecodes recur in parallel tracks and in the verification and write passes.
# Keep only integer times and display strings in a bounded process-local cache.
@lru_cache(maxsize=16384, typed=True)
def stamp(m):
    return f"{m // 3600000:02}:{m // 60000 % 60:02}:{m // 1000 % 60:02},{m % 1000:03}"


def ms(s):
    h, m, sec, milli = map(int, re.split("[:,]", s))
    return ((h * 60 + m) * 60 + sec) * 1000 + milli


def displayed_line(c, line):
    value = line["text"]
    if c["layout"] == "plain":
        return value
    while value.startswith("- "):
        value = value[2:]
    return "- " + value


def displayed(c):
    return "\n".join(displayed_line(c, v) for v in c["lines"])


def display_count(c):
    """Visible Unicode characters, including spaces and rendered speaker dashes."""
    return sum(len(displayed_line(c, v)) for v in c["lines"])


def stored_render(t):
    """Recognise exact historical double-prefix bytes without rewriting old files."""
    current = render(t)
    if sha(current) == t["srt_sha256"]:
        return current
    legacy = render(t, legacy=True)
    require(sha(legacy) == t["srt_sha256"], "SRT hash " + t["track_id"])
    return legacy


def check_nul(value, *, context=""):
    # GTK text buffers stop at the first NUL even when given a longer string.
    pos = value.find("\0")
    if pos >= 0:
        raise ValueError(
            context
            + tr(
                "NUL character on line {line}, column {column}. Check the encoding and correct a copy of the file."
            ).format(
                line=value.count("\n", 0, pos) + 1,
                column=pos - value.rfind("\n", 0, pos),
            )
        )


def render(t, *, legacy=False):
    fmt = t["serialization"]
    blocks = []
    for i, c in enumerate(t["cues"], 1):
        l, r = bounds(c)
        prefix = "- " if c["layout"] == "dialogue" else ""
        blocks.append(
            "\n".join(
                [
                    str(i),
                    f"{stamp(l)} --> {stamp(r)}",
                    *(
                        (prefix + line["text"] if legacy else displayed_line(c, line))
                        for line in c["lines"]
                    ),
                ]
            )
        )
    value = "\n\n".join(blocks)
    if blocks:
        value += "\n" * fmt["trailing_newlines"]
    if fmt["newline"] == "crlf":
        value = value.replace("\n", "\r\n")
    return value.encode("utf-8-sig" if fmt["bom"] else "utf8")


def export(t, path, *, editor_turn=None):
    shape(t, "track")
    times(t)
    raw = render(t)
    from .turns import new_file

    with new_file(path, editor_turn) as f:
        f.write(raw)
    return sha(raw)


def import_srt(raw, tid, lang, role, source=None):
    normalized = raw.decode("utf-8-sig").replace("\r\n", "\n")
    check_nul(normalized)
    value = normalized.rstrip("\n")
    fmt = dict(
        bom=raw.startswith(b"\xef\xbb\xbf"),
        newline="crlf" if b"\r\n" in raw else "lf",
        trailing_newlines=len(normalized) - len(value),
    )
    cues = []
    fingerprint = sha(raw)
    for block in value.split("\n\n") if value else []:
        loc, interval, *lines = block.split("\n")
        l, r = map(ms, interval.split(" --> "))
        cues.append(
            dict(
                cue_id=uid(),
                display=window(l, r),
                layout="plain",
                lines=[dict(text=x) for x in lines],
                origin=[dict(source_sha256=fingerprint, locator=loc)],
            )
        )
    t = dict(
        track_id=tid,
        language=lang,
        role=role,
        srt_sha256=fingerprint,
        serialization=fmt,
        cues=cues,
    )
    if source is not None:
        t["source_track_id"] = source
    shape(t, "track")
    times(t)
    require(render(t) == raw, "noncanonical SRT")
    return t


def span_check(span, c):
    i, j = span["start"], span["end"]
    value = text(c)
    require(
        span["cue_id"] == c["cue_id"]
        and i < j <= len(value)
        and value[i:j] == span["quote"],
        "invalid span",
    )


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False)


def snapshot(s):
    from .catalog import check_catalog

    ts = tracks(s)
    check_catalog(ts)
    if "presentation" in s:
        from .presentation import validate as check

        check(s)
    owner = {}
    for tid, t in ts.items():
        if t["role"] == "translation":
            require(ts[t["source_track_id"]]["role"] == "transcript", "source role")
        times(t, s["duration_ms"])
        stored_render(t)
        for i, c in enumerate(t["cues"]):
            k = c["cue_id"]
            require(k not in owner, "duplicate cue")
            owner[k] = (tid, i, c)
    seen = set()
    mapped = set()
    for link in s["links"]:
        # Shape validation guarantees lists of string IDs. Tuple identity
        # preserves order without serializing each ordinary link to JSON.
        key = (
            (tuple(link["source_ids"]), tuple(link["target_ids"]))
            if link.keys() == {"source_ids", "target_ids"}
            else canonical(link)
        )
        require(key not in seen, "duplicate link")
        seen.add(key)
        src, dest = [owner[link[k][0]][0] for k in ("source_ids", "target_ids")]
        require(
            src != dest
            and (
                ts[dest]["role"] != "translation" or ts[dest]["source_track_id"] == src
            ),
            "link tracks",
        )
        members = set()
        for tid, side in [(src, "source_ids"), (dest, "target_ids")]:
            last = -1
            for k in link[side]:
                track, i, _ = owner[k]
                require(tid == track and i > last, "link order")
                last = i
                members.add(k)
                mapped.add((dest, k))
        for span in link.get("spans", []):
            k = span["cue_id"]
            require(k in members, "span member")
            span_check(span, owner[k][2])
    pending = set()
    for row in s["pending"]:
        tid, k = row["track_id"], row["cue_id"]
        flags = set(row["flags"])
        require(
            (tid, k) not in pending and ts[tid]["role"] == "translation", "pending key"
        )
        pending.add((tid, k))
        if "retired" in flags:
            require(k not in owner, "retired")
            continue
        track = owner[k][0]
        require(track in (tid, ts[tid]["source_track_id"]), "pending owner")
        require(
            all(
                (track != tid) == (f in {"coverage_changed", "untranslated"})
                for f in flags
            ),
            "pending role",
        )
        require(
            not flags & {"unmapped", "untranslated"} or (tid, k) not in mapped,
            "pending mapping",
        )


def validate(obj, kind):
    require(
        kind in {"snapshot", "patch", "response", "request", "receipt"},
        "unknown v3 document",
    )
    shape(obj, kind)
    if kind == "snapshot":
        snapshot(obj)
    return obj


def document(raw, kind):
    return validate(parse(raw), kind)


def request(s, raw, items):
    q = dict(
        schema="subwork.request.v3",
        identity=s["identity"],
        request_id=uid(),
        base=base(s, raw),
        mode="mixed" if items else "playback",
        padding=dict(before_ms=1000, after_ms=1000),
        items=items,
    )
    check_request(s, raw, q)
    return q


def check_request(s, raw, q):
    validate(q, "request")
    request_targets(s, base(s, raw), index(s), q)


def request_targets(s, ref, cues, q):
    """Semantic checks on an already schema-validated request."""
    require(q["identity"] == s["identity"] and q["base"] == ref, "request base")
    for x in keyed(q["items"], "item_id").values():
        bound(x["window"], s["duration_ms"])
        keyed(x.get("options", []), "option_id")
        require(set(x["cue_ids"]) <= cues.keys(), "request cue")


def response(s, q, qraw, r):
    validate(r, "response")
    return response_entries(s, index(s), q, sha(qraw), r)


def response_entries(s, cues, q, fingerprint, r):
    """Check references and completeness even for previously seen bytes."""
    require(
        r["identity"] == s["identity"]
        and r["request_id"] == q["request_id"]
        and r["request_sha256"] == fingerprint,
        "response mismatch",
    )
    items = keyed(q["items"], "item_id")
    answers = keyed(r["answers"], "item_id")
    limit = s["duration_ms"]
    missing = items.keys() - answers.keys()
    require(answers.keys() <= items.keys(), "unknown item")
    require(r.get("resume_ms", 0) <= limit, "resume time")
    if "unanswered_ids" in r:
        require(
            r["status"] == "submitted"
            and answers
            and set(r["unanswered_ids"]) == missing,
            "incomplete",
        )
    elif r["status"] == "submitted":
        require(not missing, "incomplete")
    entries = {}
    ts = tracks(s)
    for x in r["answers"] + r["notes"]:
        if "item_id" in x:
            item = items[x["item_id"]]
            if "option_id" in x:
                require(
                    x["option_id"] in keyed(item.get("options", []), "option_id"),
                    "option",
                )
        k = x.get("answer_id", x.get("note_id"))
        require(k not in entries and x.get("at_ms", 0) <= limit, "entry")
        entries[k] = x
        if "window" in x:
            bound(x["window"], limit)
        require(
            set(x.get("cue_ids", [])) <= cues.keys()
            and set(x.get("check_tracks", [])) <= ts.keys(),
            "entry targets",
        )
        for proposal in x.get("proposals", []):
            require(proposal["track_id"] in ts, "proposal track")
            if "display" in proposal:
                bound(proposal["display"], limit)
    return entries


def verify_receipt(s, b, p, pb, result, rb, qa, r):
    require(
        s["identity"] == p["identity"] == result["identity"] == r["identity"]
        and r["base"] == p["base"] == base(s, b)
        and r["result"] == base(result, rb)
        and p["next_revision_id"] == result["revision_id"]
        and p["patch_id"] == r["patch_id"]
        and sha(pb) == r["patch_sha256"]
        and sha(qa) == r["qa_sha256"],
        "receipt mismatch",
    )
    return True

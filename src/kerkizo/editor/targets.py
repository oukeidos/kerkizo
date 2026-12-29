"""Comment targets. Preserve the existing document scope indices and v3 fields."""

from copy import deepcopy

from ..formats import bounds, require, uid, window
from ..i18n import tr

SCOPES = {
    "cue": tr("Selected cues"),
    "range": tr("Time interval"),
    "gap": tr("Current position"),
    "track": tr("Entire language track"),
    "unit": tr("Entire project"),
}


def scope_of(note):
    return note["category"].removeprefix("scope/")


def capture(scope, track, selected, at, revision, limit, interval=None, note_id=None):
    require(scope in SCOPES, tr("Choose a comment target"))
    cues = selected if scope == "cue" else []
    if scope == "cue":
        require(cues, tr("Select one or more cues in the list"))
        at = min(bounds(c)[0] for c in cues)
    note = dict(
        note_id=note_id or uid(),
        at_ms=at,
        category="scope/" + scope,
        cue_ids=[c["cue_id"] for c in cues],
        quotes=deepcopy(cues),
        revision=revision,
    )
    if scope != "unit":
        note["check_tracks"] = [track["track_id"]]
    if scope == "range":
        require(interval is not None, tr("Specify start and end times"))
        note["window"] = window(*interval)
        note["at_ms"] = interval[0]
    validate_target(note, [track], limit)
    return note


def validate_target(note, tracks, limit):
    scope = scope_of(note)
    require(
        type(note["at_ms"]) is int and 0 <= note["at_ms"] <= limit,
        tr("Check comment time"),
    )
    keys = note.get("check_tracks", [])
    by_id = {t["track_id"]: t for t in tracks}
    require(all(k in by_id for k in keys), tr("Target track missing. Choose again."))
    if scope == "track":
        require(len(keys) == 1, tr("Choose a language track"))
    if scope == "range" or "window" in note:
        w = note.get("window") or {}
        a, b = w.get("start_ms"), w.get("end_ms")
        require(
            type(a) is int and type(b) is int and 0 <= a < b <= limit,
            tr("Check start < end ≤ video length"),
        )
    if scope == "cue" or note.get("quotes"):
        quotes = note.get("quotes", [])
        live = {
            c["cue_id"]: c
            for t in tracks
            if not keys or t["track_id"] in keys
            for c in t["cues"]
        }
        require(
            quotes
            and [c["cue_id"] for c in quotes] == note.get("cue_ids")
            and all(live.get(c["cue_id"]) == c for c in quotes),
            tr("Target changed · Reselect cues and change the comment target"),
        )


def parse_time(value):
    import re

    match = re.fullmatch(r"(\d+):([0-5]\d)(?:[.,](\d{1,3}))?", value.strip())
    if not match:
        raise ValueError(tr("Use time format 00:02.320"))
    m, s, f = match.groups()
    return int(m) * 60000 + int(s) * 1000 + int((f or "").ljust(3, "0"))


def changed_targets(notes, tracks):
    """Offer a refresh only if all quoted fields except display times still match."""
    cues = {c["cue_id"]: c for t in tracks for c in t["cues"]}
    changes = []
    for note in notes:
        old = note.get("quotes", [])
        if not old:
            continue
        current = [cues.get(c["cue_id"]) for c in old]
        if old == current:
            continue
        safe = all(
            new and dict(prior, display=new["display"]) == new
            for prior, new in zip(old, current)
        )
        updated = (
            dict(
                note, quotes=deepcopy(current), at_ms=min(bounds(c)[0] for c in current)
            )
            if safe
            else None
        )
        changes.append((note, updated))
    return changes

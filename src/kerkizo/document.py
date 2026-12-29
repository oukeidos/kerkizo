"""Portable, independent Kerkizo documents. Never interpret a file as project authority."""

import fcntl
import json
import math
import os
import tempfile
from pathlib import Path

from .formats import (
    _unique,
    bound,
    digest,
    encode,
    keyed,
    render,
    require,
    sha,
    shape,
    times,
)
from .i18n import tr

UNLIMITED = 2**53 - 1


def replace_file(path, data, expected=None):
    """Serialize cooperating writers and refuse stale overwrites."""
    from .turns import output_path

    output_path(path)
    require(not path.is_symlink(), tr("Cannot save to a symbolic link"))
    directory = os.open(path.parent, os.O_DIRECTORY)
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            temp = Path(f.name)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        fcntl.flock(directory, fcntl.LOCK_EX)
        if expected is None:
            os.link(temp, path)
        else:
            require(
                path.is_file() and digest(path) == expected,
                tr("External change detected. Use Save as."),
            )
            temp.replace(path)
        os.fsync(directory)
    finally:
        os.close(directory)
        if "temp" in locals():
            temp.unlink(missing_ok=True)
    return sha(data)


def validate_note(note, *, draft=False):
    # Retired cues may legitimately occur here. Validate the saved quote itself,
    # leaving the comparison against the current track to the retargeting UI.
    require(
        isinstance(note, dict)
        and (draft or isinstance(note.get("memo"), str))
        and type(note.get("at_ms")) is int
        and 0 <= note["at_ms"] <= UNLIMITED
        and isinstance(note.get("quotes"), list)
        and isinstance(note.get("category"), str)
        and note.get("output_format", "ass") in ("ass", "srt")
        and isinstance(note.get("note_id"), str)
        and "response_id" not in note,
        tr("Invalid note format"),
    )
    for key in ("cue_ids", "check_tracks"):
        ids = note.get(key, [])
        require(
            isinstance(ids, list) and all(isinstance(i, str) for i in ids),
            tr("Invalid note target"),
        )
    if note["category"] == "scope/range" or "window" in note:
        span = note.get("window")
        require(
            isinstance(span, dict)
            and all(type(span.get(k)) is int for k in ("start_ms", "end_ms")),
            tr("Invalid note interval"),
        )
        bound(span, UNLIMITED)
    for cue in note["quotes"]:
        shape(cue, "cue")
        bound(cue["display"], UNLIMITED)
    if note["category"] == "scope/cue":
        require(
            note["quotes"]
            and [c["cue_id"] for c in note["quotes"]] == note.get("cue_ids"),
            tr("Invalid note quote"),
        )


def validate(doc, *, generating=False):
    require(
        doc["format"] == "subwork"
        and type(doc["version"]) is int
        and doc["version"] in (1, 2)
        and (
            doc["version"] == 2
            and "links" in doc
            or doc["version"] == 1
            and "presentation" not in doc
            and "links" not in doc
        ),
        tr("Unsupported work file"),
    )
    tracks = doc["tracks"]
    require(tracks and isinstance(tracks, list), tr("Empty work file"))
    keyed(tracks, "track_id")
    keyed([c for t in tracks for c in t["cues"]], "cue_id")
    for track in tracks:
        shape(track, "track")
        times(track)
        if not generating:
            from .formats import stored_render

            try:
                stored_render(track)
            except ValueError as exc:
                raise ValueError(tr("Subtitle fingerprint mismatch")) from exc
    if doc["version"] == 2:
        from .formats import snapshot

        require(type(doc["links"]) is list, "links")
        for link in doc["links"]:
            shape(link, "link")
        snapshot(dict(doc, duration_ms=UNLIMITED, pending=[]))
        require(
            doc.get("content_sha256") == content_hash(doc),
            tr("Work fingerprint mismatch"),
        )
    view = doc["view"]
    require(isinstance(view, dict), tr("Invalid view data"))
    require(
        isinstance(view.get("compare_track", ""), str)
        and type(view.get("sub_mode", 0)) is int
        and view.get("sub_mode", 0) in range(5),
        tr("Invalid comparison view"),
    )
    pending = view.get("pending")
    require(
        pending is None
        or (
            isinstance(pending, list)
            and len(pending) == 4
            and all(isinstance(v, str) for v in pending[:3])
            and isinstance(pending[3], bool)
        ),
        tr("Invalid text draft"),
    )
    require(
        isinstance(view.get("note", ""), str)
        and isinstance(view.get("selection", []), list),
        tr("Invalid selection or note"),
    )
    require(
        type(view.get("pane", 0)) is int and 0 <= view.get("pane", 0) <= 100000,
        tr("Invalid split position"),
    )
    require(
        type(view.get("scope", 0)) is int and 0 <= view.get("scope", 0) < 5,
        tr("Invalid note range"),
    )
    for k in ("at", "start", "pane", "track", "zoom"):
        v = view.get(k, 0)
        require(
            type(v) in (int, float) and math.isfinite(v) and 0 <= v <= UNLIMITED,
            tr("Invalid view settings"),
        )
    require(
        0.1 <= view.get("zoom", 200) <= 4000
        and type(view.get("track", 0)) is int
        and view.get("track", 0) < len(tracks),
        tr("Invalid track or zoom"),
    )
    require(
        isinstance(doc["notes"], list) and isinstance(doc["bookmarks"], list),
        tr("Invalid note or bookmark"),
    )
    for note in doc["notes"]:
        validate_note(note)
    keyed(doc["notes"], "note_id")
    if view.get("anchor") is not None:
        validate_note(view["anchor"], draft=True)
    for at in doc["bookmarks"]:
        require(type(at) is int and 0 <= at <= UNLIMITED, tr("Invalid bookmark time"))
    media = doc["media"]
    if media:
        require(
            isinstance(media["path"], str)
            and type(media["audio"]) is int
            and media["audio"] >= 0
            and isinstance(media["sha256"], str)
            and len(media["sha256"]) == 64,
            tr("Invalid video details"),
        )
    return doc


def read(path):
    raw = path.read_bytes()
    doc = validate(json.loads(raw.decode("utf8"), object_pairs_hook=_unique))
    return doc, sha(raw)


def content_hash(doc):
    return sha(encode([doc["tracks"], doc["links"], doc.get("presentation")]))


def serialize(session, path):
    # Only the derived SRT digest is replaced. Rendering and validation read cues.
    tracks = [dict(track) for track in session.state["tracks"]]
    for t in tracks:
        t["srt_sha256"] = sha(render(t))
    media = None
    ref = session.media or session.missing
    if ref:
        media = dict(
            path=os.path.relpath(ref, path.parent),
            audio=session.audio,
            sha256=session.base["media_sha256"],
        )
    doc = dict(
        format="subwork",
        version=1,
        tracks=tracks,
        media=media,
        notes=session.notes,
        bookmarks=session.ui.get("bookmarks", []),
        view={k: v for k, v in session.ui.items() if k != "bookmarks"},
    )
    if "presentation" in session.state or session.state.get("links"):
        doc.update(version=2, links=session.state.get("links", []))
        if "presentation" in session.state:
            doc["presentation"] = session.state["presentation"]
        doc["content_sha256"] = content_hash(doc)
    return encode(validate(doc, generating=True))

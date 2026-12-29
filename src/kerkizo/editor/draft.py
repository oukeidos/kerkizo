"""Incremental encoding, with a single self-contained atomic recovery file."""

import json

from ..environment import full_verify


def compact(value):
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


def blocks(values, previous):
    chunks = []
    for pos in range(0, len(values), 128):
        part = values[pos : pos + 128]
        old = previous.get(pos)
        if (
            old
            and len(part) == len(old[0])
            and all(x is y for x, y in zip(part, old[0]))
        ):
            chunks.append(old)
        else:
            chunks.append((part, compact(part)[1:-1]))
    return b"[" + b",".join(raw for _, raw in chunks) + b"]", {
        i * 128: chunk for i, chunk in enumerate(chunks)
    }


def encode_state(state, previous):
    # Cues and links are copy-on-write. Outer track metadata and UI stay mutable.
    cache = {}
    tracks = []
    for i, track in enumerate(state["tracks"]):
        cues, cache[i] = blocks(track["cues"], previous.get(i, {}))
        meta = compact({k: v for k, v in track.items() if k != "cues"})
        tracks.append(meta[:-1] + b',"cues":' + cues + b"}")
    links, cache["links"] = blocks(state["links"], previous.get("links", {}))
    rest = compact({k: v for k, v in state.items() if k not in ("links", "tracks")})
    return (
        rest[:-1] + b',"links":' + links + b',"tracks":[' + b",".join(tracks) + b"]}",
        cache,
    )


def pack(s):
    incremental = s.longform() and not full_verify()
    if incremental:
        state, s._blocks = encode_state(s.state, getattr(s, "_blocks", {}))
    else:
        state = compact(s.state)
    if not s.unit or getattr(s, "_encoded_source", None) is not s.base:
        # Reuse encoded blocks only for identical cue/link objects. The base
        # has independent metadata and need not match the editable state.
        if incremental:
            s._encoded_base, _ = encode_state(s.base, s._blocks)
        else:
            s._encoded_base = compact(s.base)
        s._encoded_source = s.base
    fields = dict(
        locks=s.locks, notes=s.notes, ui=s.ui, recover=s.recovery(), saving=s.saving
    )
    if s.turn:
        fields["journal"] = s.turn.journal
    if hasattr(s, "_followup"):
        fields["followup"] = s._followup
    details = compact(fields)
    return b"".join(
        [b'{"base":', s._encoded_base, b',"state":', state, b",", details[1:]]
    )

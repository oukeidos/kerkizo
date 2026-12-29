"""Read Segmentwright v1 artifacts offline. No project writes or model dependencies."""

import json
from math import isfinite

from .formats import _unique, import_srt, require

TRANSCRIPT = "segmentwright.transcript_chunks.v1"
INTEGRATED = "segmentwright.integrated.v1"
SPEAKERS = "segmentwright.speakers.v1"
ALIGNMENT = "segmentwright.alignment.v1"


def parse(raw):
    # External diagnostics contain decimal seconds and model scores, unlike v3.
    def number(value):
        n = float(value)
        require(isfinite(n), "invalid number")
        return n

    return json.loads(
        raw, object_pairs_hook=_unique, parse_float=number, parse_constant=number
    )


def array(obj, key):
    value = obj.get(key)
    require(type(value) is list and all(type(c) is dict for c in value), key)
    return value


def seconds(value):
    require(type(value) in (int, float) and isfinite(value), "seconds")
    return round(value * 1000)


def row(key, chunk, a, b, text, clock, **extra):
    require(type(a) is type(b) is int and 0 <= a < b, "timeline interval")
    require(type(text) is str and (clock == "chunk" or text.strip()), "text")
    require(type(chunk) is str and chunk.strip(), "chunk_id")
    return dict(
        id=key,
        chunk_id=chunk,
        start_ms=a,
        end_ms=b,
        text=text,
        kind="speech",
        clock=clock,
        **extra,
    )


def cue_row(cue, chunk, offset, key, fallback=False):
    lines = cue.get("lines")
    require(
        type(lines) is list
        and 1 <= len(lines) <= 2
        and all(
            type(v) is str and v and "\n" not in v and "\r" not in v for v in lines
        ),
        "cue lines",
    )
    count, review = cue.get("speaker_count"), cue.get("needs_review")
    require(count is None or (type(count) is int and count in (1, 2)), "speaker_count")
    require(review is None or type(review) is bool, "needs_review")
    warning = cue.get("timing_warning")
    require(warning is None or type(warning) is str, "timing_warning")
    a, b = cue.get("start_ms"), cue.get("end_ms")
    require(type(a) is type(b) is int and a >= 0, "cue milliseconds")
    # Internal single-line predictions may set needs_review without a speaker decision.
    two = len(lines) == 2
    flags = []
    guess, score = cue.get("best_guess"), cue.get("two_speaker_score")
    require(guess is None or (type(guess) is int and guess in (1, 2)), "best_guess")
    require(
        score is None or type(score) in (int, float) and 0 <= score <= 1,
        "two_speaker_score",
    )
    require(
        two or (count is None and guess is None and score is None),
        "single-line speaker",
    )
    if two and (review is not False or count is None):
        flags.append("speaker_uncertain")
    if two and count == 2:
        flags.append("two_speakers")
    if warning:
        flags.append(warning)
    if fallback:
        flags.append("fallback")
    return row(
        key,
        chunk,
        offset + a,
        offset + b,
        "\n".join(lines),
        "display",
        speaker_count=count if two else None,
        needs_review=review if two else None,
        best_guess=cue.get("best_guess"),
        two_speaker_score=cue.get("two_speaker_score"),
        timing_warning=warning,
        flags=flags,
    )


def read(data):
    require(type(data) is dict, "expected document")
    schema = data.get("schema")
    if schema == SPEAKERS:
        rows = []
        for i, c in enumerate(array(data, "cues"), 1):
            require(type(c.get("index")) is int and c["index"] == i, "speaker index")
            rows.append(cue_row(c, c.get("chunk_id"), 0, i))
        return rows
    transcript = schema in (None, TRANSCRIPT)
    if transcript:
        require(
            type(data.get("version")) is int and data["version"] == 1,
            "transcript version",
        )
    else:
        require(schema in (INTEGRATED, ALIGNMENT), "unsupported Segmentwright schema")
    rows, seen = [], set()
    chunks = array(data, "chunks")
    require(chunks, "empty chunk list")
    for i, c in enumerate(chunks, 1):
        key = (c.get("id") or f"chunk_{i:04d}") if transcript else c.get("chunk_id")
        require(
            type(key) is str and key.strip() and key not in seen,
            "duplicate or invalid chunk",
        )
        seen.add(key)
        if transcript:
            rows.append(
                row(
                    key,
                    key,
                    seconds(c.get("start")),
                    seconds(c.get("end")),
                    c.get("text"),
                    "chunk",
                )
            )
            continue
        if schema == ALIGNMENT and c.get("backend") != "integrated":
            require(not c.get("failed"), "failed alignment")
            if c.get("schema") == "segmentwright.empty_alignment_noop.v1":
                continue
            require(
                c.get("schema") == "segmentwright.timestamp_alignment.v1",
                "unsupported alignment",
            )
            for j, r in enumerate(array(c, "records"), 1):
                pair = r.get("new")
                require(type(pair) is list and len(pair) == 2, "alignment time")
                rows.append(
                    row(
                        f"{key}/{j}",
                        key,
                        seconds(pair[0]),
                        seconds(pair[1]),
                        r.get("line"),
                        "alignment",
                    )
                )
            continue
        offset = c.get("offset_ms")
        pred = c if schema == INTEGRATED else c.get("segmentation")
        require(
            type(offset) is int and offset >= 0 and type(pred) is dict, "chunk offset"
        )
        require(type(pred.get("fallback", False)) is bool, "fallback")
        for j, v in enumerate(array(pred, "cues"), 1):
            rows.append(
                cue_row(v, key, offset, f"{key}/{j}", pred.get("fallback", False))
            )
    return rows


def merged_chunks(source, log):
    """Replay only explicitly documented contiguous input groups (0.3.1+)."""
    require(
        type(log) is dict and log.get("original_count") == len(source), "original count"
    )
    result = []
    i = 0
    for item in array(log, "merges"):
        sources = array(item, "sources")
        require(
            len(sources) >= 2 and item.get("id") == sources[0].get("id"), "merge ID"
        )
        while i < len(source) and source[i]["chunk_id"] != item["id"]:
            result.append(source[i])
            i += 1
        group = source[i : i + len(sources)]
        for part, doc in zip(group, sources, strict=True):
            require(
                part["chunk_id"] == doc.get("id")
                and part["start_ms"] == seconds(doc.get("start"))
                and part["end_ms"] == seconds(doc.get("end"))
                and len("".join(v.strip() for v in part["text"].splitlines()))
                == doc.get("characters"),
                "merge source mismatch",
            )
        require(
            all(
                abs(a["end_ms"] - b["start_ms"]) <= 50 for a, b in zip(group, group[1:])
            ),
            "merge gap",
        )
        result.append(
            dict(
                group[0],
                text="\n".join(v["text"] for v in group),
                end_ms=group[-1]["end_ms"],
            )
        )
        i += len(group)
    result.extend(source[i:])
    require(len(result) == log.get("effective_count"), "effective count")
    return result


def inspect_integrated(transcript, integrated, speakers, srt, *, merges=None):
    """Require all four inputs to describe the same ordered, unedited export."""
    require(
        integrated.get("schema") == INTEGRATED and speakers.get("schema") == SPEAKERS,
        "expected integrated and speakers v1",
    )
    require(transcript.get("schema") in (None, TRANSCRIPT), "expected transcript")
    require(transcript.get("language") in (None, "ja"), "expected Japanese")
    require(
        isinstance(integrated.get("engine"), dict)
        and integrated["engine"] == speakers.get("engine"),
        "engine mismatch",
    )
    source, draft, final = map(read, (transcript, integrated, speakers))
    if merges is not None:
        source = merged_chunks(source, merges)
    cues = import_srt(srt, "ja", "ja", "transcript")["cues"]
    require(
        len(source) == len(integrated["chunks"]),
        "chunk count mismatch (check --merges)",
    )
    require(len(cues) == len(draft) == len(final), "cue count mismatch")
    changes, candidates, connected = [], [], 0
    for src, chunk in zip(source, integrated["chunks"], strict=True):
        key = src["chunk_id"]
        require(
            key == chunk["chunk_id"] and src["start_ms"] == chunk["offset_ms"],
            "chunk mismatch",
        )
        lines = [v.strip() for v in src["text"].splitlines() if v.strip()]
        new = ["".join(c["lines"]) for c in chunk["cues"]]
        require("".join(lines) == "".join(new), f"text mismatch in {key}")
        pos = 0
        clocks = []
        for c, content in zip(chunk["cues"], new, strict=True):
            end = pos + len(content)
            cut = pos + len(c["lines"][0]) if len(c["lines"]) == 2 else 0
            if any(k in c for k in ("i", "j", "p")):
                require(
                    [c.get(k) for k in ("i", "j", "p")] == [pos, end, cut],
                    "character offsets",
                )
            require(c["end_ms"] <= src["end_ms"] - src["start_ms"] + 1, "outside chunk")
            clocks.append([pos, end, cut, c["start_ms"], c["end_ms"]])
            pos = end
        if "clock" in chunk:
            require(chunk["clock"] == clocks, "connected timing")
        if "F4" in chunk:
            for before, after in zip(chunk["F4"], clocks, strict=True):
                require(before[:3] == after[:3] and len(before) == 5, "draft mapping")
                connected += int(before != after)
        if new != lines or any(len(c["lines"]) > 1 for c in chunk["cues"]):
            changes.append(
                dict(chunk_id=key, input_lines=len(lines), output_cues=len(new))
            )
    previous = 0
    for a, b, c in zip(draft, final, cues, strict=True):
        for k in (
            "chunk_id",
            "text",
            "start_ms",
            "end_ms",
            "speaker_count",
            "needs_review",
            "best_guess",
            "two_speaker_score",
        ):
            require(a[k] == b[k], f"speaker mismatch {b['id']} {k}")
        require(
            previous <= b["start_ms"]
            and all(c["display"][k] == b[k] for k in ("start_ms", "end_ms")),
            "SRT timing mismatch",
        )
        previous = b["end_ms"]
        plain = b["text"].split("\n")
        shown = [v["text"] for v in c["lines"]]
        marked = [v if v.startswith("- ") else "- " + v for v in plain]
        require(
            shown == plain
            or (
                b["speaker_count"] == 2
                and b["needs_review"] is False
                and shown == marked
            ),
            "SRT text mismatch",
        )
        flags = list(dict.fromkeys(b["flags"] + a["flags"]))
        if flags:
            candidates.append(dict(b, flags=flags))
    return dict(
        engine=integrated.get("engine"),
        cue_count=len(cues),
        layout_changes=changes,
        connected_changes=connected,
        merged_groups=[
            dict(id=g["id"], sources=[c["id"] for c in g["sources"]])
            for g in merges["merges"]
        ]
        if merges
        else [],
        review=candidates,
    )

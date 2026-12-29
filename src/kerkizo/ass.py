"""Conservative, static ASS v4+ reader and deterministic writer."""

import re
from copy import deepcopy

from . import presentation as pr
from .formats import (
    bounds,
    displayed,
    import_srt,
    render,
    require,
    sha,
    tracks,
    uid,
    window,
)
from .i18n import tr

EVENT = "Layer Start End Style Name MarginL MarginR MarginV Effect Text".split()
HEADER = "[Script Info]"
STYLES = "[V4+ Styles]"
EVENTS = "[Events]"
UNSAFE_BREAK = re.compile(r"[\x00\v\f\x1c\x1d\x1e\x85\u2028\u2029]|\r(?!\n)")


def stamp(ms):
    seconds, ticks = divmod(ms // 10, 100)
    hours, rem = divmod(seconds, 3600)
    return f"{hours}:{rem // 60:02}:{rem % 60:02}.{ticks:02}"


def time(value):
    require(
        re.fullmatch(r"[0-9]{1,8}:[0-5][0-9]:[0-5][0-9]\.[0-9]{2}", value), "ASS time"
    )
    h, m, s, t = map(int, re.split(r"[:.]", value))
    return ((h * 60 + m) * 60 + s) * 1000 + t * 10


def safe(text):
    require(
        not re.search(r"[{}\x00\r]|\\[Nnh]", text)
        and all(v.strip() for v in text.split("\n")),
        "unsafe ASS text",
    )


def _prefix(line):
    """Read consecutive override blocks only at the start of a physical line."""
    attrs = {}
    while line.startswith("{"):
        block, sep, line = line[1:].partition("}")
        require(sep and block, "ASS tag")
        while block:
            m = re.match(
                r"\\(?:an([1-9])|pos\(([0-9]+),([0-9]+)\)|fs([1-9][0-9]{0,2})?)",
                block,
            )
            require(m, "unsupported tag " + block[:48])
            if m[1]:
                k, v = "an", int(m[1])
            elif m[2]:
                k, v = "pos", [int(m[2]), int(m[3])]
            else:
                k, v = "fs", int(m[4]) if m[4] else None
            require(k not in attrs, "repeated tag")
            attrs[k] = v
            block = block[m.end() :]
    return attrs, line


def decode(text):
    attrs = {}
    lines = []
    sizes = []
    size = None
    for line in text.split(r"\N"):
        tags, line = _prefix(line)
        # A hard break alone does not end an ASS font size override.
        size = tags.pop("fs", size)
        require(not lines or not tags, "misplaced ASS positioning")
        attrs.update(tags)
        lines.append(line)
        sizes.append(size)
    text = "\n".join(lines)
    safe(text)
    if any(sizes):
        attrs["line_sizes"] = sizes
    return attrs, text


def inspect(raw):
    report = dict(sha256=sha(raw), status="editable", issues=[], styles=[], events=[])

    def issue(i, message, fatal=False):
        if fatal:
            report["status"] = "invalid"
        elif report["status"] == "editable":
            report["status"] = "preserve"
        report["issues"].append(dict(line=i, reason=message))

    if len(raw) > pr.LIMIT:
        issue(0, "size limit", True)
        return report
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError:
        issue(0, "UTF-8", True)
        return report
    if UNSAFE_BREAK.search(text):
        issue(0, "control or unsupported line break", True)
        return report
    p = pr.new("body")
    p["styles"] = {}
    info = {}
    section = None
    seen = set()
    cols = {}
    styles = {}
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        if line.startswith(";"):
            p["comments"].append(line)
            continue
        if line.startswith("["):
            section = line.strip()
            if section not in (HEADER, STYLES, EVENTS) or section in seen:
                issue(n, section)
            seen.add(section)
            continue
        if section not in (HEADER, STYLES, EVENTS):
            if section is None:
                issue(n, "missing section", True)
            continue
        key, sep, v = line.partition(":")
        v = v.lstrip()
        try:
            require(sep, "missing field")
            if section == HEADER:
                if key not in p["info"]:
                    issue(n, key)
                else:
                    require(key not in info, "duplicate header")
                    info[key] = v
            elif key == "Format":
                fields = [f.strip() for f in v.split(",")]
                spec = pr.FIELDS if section == STYLES else EVENT
                require(
                    section not in cols
                    and len(fields) == len(spec)
                    and set(fields) == set(spec)
                    and (section != EVENTS or fields[-1] == "Text"),
                    "Format",
                )
                cols[section] = fields
            elif section == STYLES and key == "Style":
                fields = cols[section]
                row = dict(zip(fields, (x.strip() for x in v.split(",")), strict=True))
                name = row["Name"]
                require(name.casefold() not in styles, "duplicate style")
                try:
                    pr.style(row)
                except ValueError as e:
                    issue(n, str(e))
                sid = f"S{len(styles)}"
                styles[name.casefold()] = sid
                report["styles"].append(name)
                p["styles"][sid] = row
            elif section == EVENTS and key == "Comment":
                p["comments"].append(line)
            elif section == EVENTS and key == "Dialogue":
                fields = cols[section]
                row = dict(zip(fields, v.split(",", len(fields) - 1), strict=True))
                start, end = time(row["Start"]), time(row["End"])
                require(start < end, "invalid duration")
                if row["Effect"]:
                    issue(n, "Effect")
                name = row["Style"]
                require(name.casefold() in styles, "undefined style")
                at = dict(
                    style=styles[name.casefold()],
                    layer=int(row["Layer"]),
                    name=row["Name"],
                    margins=[int(row["Margin" + k]) for k in "LRV"],
                )
                try:
                    require(
                        all(pr.number(n) for n in [at["layer"], *at["margins"]]),
                        "event bounds",
                    )
                    tags, body = decode(row["Text"])
                    at.update(tags)
                    require(all(map(pr.number, tags.get("pos", []))), "position")
                except ValueError as e:
                    issue(n, str(e))
                    continue
                report["events"].append(
                    dict(
                        line=n,
                        style=p["styles"][at["style"]]["Name"],
                        display=window(start, end),
                        attrs=at,
                        text=body,
                    )
                )
            else:
                issue(n, key)
        except (KeyError, ValueError) as e:
            issue(n, str(e), True)
    if (
        not {"ScriptType", "PlayResX", "PlayResY"} <= info.keys()
        or len(cols) != 2
        or not styles
    ):
        issue(0, "incomplete ASS", True)
    # An omitted ASS WrapStyle uses smart wrapping. New profiles instead
    # default to explicit line breaks only, which can clip imported dialogue.
    info.setdefault("WrapStyle", "0")
    p["info"].update(info)
    if report["status"] == "editable":
        try:
            pr.validate(
                dict(presentation=p, tracks=[import_srt(b"", "body", "und", "other")])
            )
        except ValueError as e:
            issue(0, str(e), True)
    report["profile"] = p
    report["counts"] = {}
    for row in report["events"]:
        by_layer = report["counts"].setdefault(row["style"], {})
        layer = str(row["attrs"]["layer"])
        by_layer[layer] = by_layer.get(layer, 0) + 1
    return report


def read(raw, body="body", screen="signs", language="en", labels=None):
    parsed = inspect(raw)
    require(parsed["status"] == "editable", str(parsed["issues"][:3]))
    if labels is None:
        labels = ["Label"] if "Label" in parsed["counts"] else []
    require(
        isinstance(labels, (list, tuple))
        and set(labels) <= set(parsed["styles"])
        and (not labels or screen and screen != body),
        "screen styles",
    )
    profile = parsed["profile"]
    profile.update(
        body=body,
        screen=screen if labels else None,
        source=dict(raw=raw.decode(), sha256=sha(raw)),
    )
    main = import_srt(b"", body, language, "other")
    signs = dict(import_srt(b"", screen or "signs", language, "other"), content="signs")
    for row in parsed["events"]:
        key = uid()
        t = signs if row["style"] in labels else main
        t["cues"].append(
            dict(
                cue_id=key,
                display=row["display"],
                layout="plain",
                lines=[dict(text=x) for x in row["text"].split("\n")],
                origin=[dict(source_sha256=parsed["sha256"], locator=str(row["line"]))],
            )
        )
        profile["events"][key] = row["attrs"]
        profile["order"].append(key)
        if t is signs:
            profile["evidence"][key] = (
                "observed/" + parsed["sha256"] + "/" + str(row["line"])
            )
    result = dict(
        tracks=[main, signs] if labels else [main], links=[], presentation=profile
    )
    for t in result["tracks"]:
        t["cues"].sort(key=lambda c: bounds(c)[0])
        t["serialization"]["trailing_newlines"] = 1
        t["srt_sha256"] = sha(render(t))
    pr.validate(result)
    return result


class MappingConfirmation(ValueError):
    def __init__(self, issues):
        self.issues = issues
        super().__init__("ASS mapping confirmation required " + str(issues))


def attach(state, raw, body, screen, labels, matches=None, *, confirmations=None):
    """Explicit source line -> existing cue ID. Never replace existing dialogue."""
    target = deepcopy(state)
    ts = tracks(target)
    require(
        body in ts
        and (not labels or screen in ts)
        and isinstance(labels, list)
        and bool(screen) == bool(labels),
        "profile mapping",
    )
    parsed = read(raw, body, screen, ts[body]["language"], labels)
    p = parsed["presentation"]
    if "presentation" in state:
        require(
            state["presentation"].get("source", {}).get("sha256") != sha(raw),
            "already imported",
        )
    require(matches is None or type(matches) is dict, "line mapping")
    issues = mapping_issues(state, inspect(raw), body, screen, labels, matches or {})
    if (confirmations or {}) != {line: v["token"] for line, v in issues.items()}:
        raise MappingConfirmation(issues)
    mapping = {}
    remaining = dict(matches or {})
    for t in parsed["tracks"]:
        dest = ts[t["track_id"]]
        if not dest["cues"]:
            dest.update(cues=t["cues"])
            dest["serialization"]["trailing_newlines"] = 1
            dest["srt_sha256"] = sha(render(dest))
            continue
        existing = {c["cue_id"] for c in dest["cues"]}
        for c in t["cues"]:
            k = remaining.pop(c["origin"][0]["locator"], None)
            require(k in existing, "explicit line mapping required")
            existing.remove(k)
            mapping[c["cue_id"]] = k
        require(not existing, "partial import")
    require(not remaining, "unknown ASS line")
    target["presentation"] = pr.rename(p, mapping)
    pr.validate(target)
    return target


def write(p, rows):
    lines = [
        HEADER,
        *[f"{k}: {p['info'][k]}" for k in pr.new("body")["info"]],
        "",
        STYLES,
        "Format: " + ", ".join(pr.FIELDS),
    ]
    for row in sorted(
        p["styles"].values(), key=lambda r: (r["Name"] != "Main", r["Name"])
    ):
        lines.append("Style: " + ",".join(row[f] for f in pr.FIELDS))
    lines.extend(["", EVENTS, "Format: " + ", ".join(EVENT), *p["comments"]])
    for c, a in rows:
        value = displayed(c)
        safe(value)
        prefix = ""
        if "an" in a:
            prefix += r"\an" + str(a["an"])
        if "pos" in a:
            prefix += r"\pos(%d,%d)" % tuple(a["pos"])
        parts = value.split("\n")
        if "line_sizes" in a:
            sizes = a["line_sizes"]
            pr.validate_line_sizes(sizes, len(parts))
            previous = None
            for i, size in enumerate(sizes):
                if size is not None:
                    parts[i] = rf"{{\fs{size}}}" + parts[i]
                elif previous is not None:
                    parts[i] = r"{\fs}" + parts[i]
                previous = size
        text = ("{" + prefix + "}" if prefix else "") + r"\N".join(parts)
        start, end = map(stamp, bounds(c))
        require(start != end, "zero duration after quantization")
        lines.append(
            "Dialogue: "
            + ",".join(
                [
                    str(a["layer"]),
                    start,
                    end,
                    p["styles"][a["style"]]["Name"],
                    a["name"],
                    *map(str, a["margins"]),
                    "",
                    text,
                ]
            )
        )
    text = "\n".join(lines) + "\n"
    require(not UNSAFE_BREAK.search(text), "control or unsupported line break")
    return text.encode()


def compare(report, state, track):
    """Candidates only. Text and neighbours distinguish repeated times."""
    from .editor.cue_index import CueIndex

    require(report["status"] == "editable", "uneditable ASS")
    cues = tracks(state)[track]["cues"]
    idx = CueIndex(cues)
    links = {}
    for item in state["links"]:
        for k in item["target_ids"]:
            links.setdefault(k, []).extend(item["source_ids"])
    rows = []
    for event in report["events"]:
        a, b = bounds(event)
        candidates = []
        for i in idx.intersect(max(0, a - 10), b + 10):
            c = cues[i]
            k = c["cue_id"]
            l, r = bounds(c)
            candidates.append(
                dict(
                    cue_id=k,
                    text=displayed(c),
                    overlap_ms=max(0, min(b, r) - max(a, l)),
                    same=displayed(c) == event["text"],
                    delta_ms=[l - a, r - b],
                    source_ids=links.get(k, []),
                    before=displayed(cues[i - 1]) if i else None,
                    after=displayed(cues[i + 1]) if i + 1 < len(cues) else None,
                )
            )
        rows.append(dict(line=event["line"], candidates=candidates))
    return rows


def mapping_issues(state, report, body, screen, labels, matches):
    """Inspect proposed links before mutating any track. Keys are ASS line numbers."""
    from .editor.cue_index import CueIndex

    result = {}
    for tid in (body, screen):
        if not tid:
            continue
        cues = tracks(state)[tid]["cues"]
        if not cues:
            continue
        idx = CueIndex(cues)
        rows = []
        for row in report["events"]:
            if (row["style"] in labels) != (tid == screen):
                continue
            line = str(row["line"])
            k = matches.get(line)
            require(k in idx.rank, "explicit line mapping required " + line)
            c = cues[idx.rank[k]]
            if "line_sizes" in row["attrs"]:
                require(
                    len(row["attrs"]["line_sizes"]) == len(c["lines"]),
                    tr("ASS sizes and line count differ · ") + line,
                )
            l, r = bounds(row)
            a, b = bounds(c)
            warnings = []
            if a >= r or l >= b:
                warnings.append("time")
            if displayed(c) != row["text"]:
                warnings.append("text")
            hits = [cues[i] for i in idx.intersect(l, r)]
            same = [v for v in hits if displayed(v) == row["text"]]
            if len(same) > 1 or not same and len(hits) > 1:
                warnings.append("ambiguous")
            rows.append((l, a, line, row, c, warnings))
        rows.sort(key=lambda pair: pair[:2])
        previous = -1
        for _, a, _, _, _, warnings in rows:
            if a < previous:
                warnings.append("order")
            previous = max(previous, a)
        following = float("inf")
        for _, a, line, row, c, warnings in reversed(rows):
            if a > following and "order" not in warnings:
                warnings.append("order")
            following = min(following, a)
            if warnings:
                result[line] = dict(
                    warnings=warnings,
                    cue_id=c["cue_id"],
                    source=row["text"],
                    target=displayed(c),
                    source_ms=bounds(row),
                    target_ms=bounds(c),
                    token=pr.digest([report["sha256"], line, tid, c, warnings]),
                )
    return result

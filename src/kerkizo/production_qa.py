"""Optional per-track diagnostics, kept separate from v3 release gates."""

import re
import tomllib
from unicodedata import is_normalized

from .formats import bounds, display_count, displayed, render, require, sha, tracks


def profile(unit, track):
    config = tomllib.loads((unit.parent.parent / "project.toml").read_text("utf8"))
    p = config.get("production_qa", {}).get(track, {})
    require(
        p.keys()
        <= {
            "max_lines",
            "max_line_chars",
            "speed_cps",
            "min_ms",
            "paired_marks",
            "forbidden",
            "required_counts",
            "exceptions",
            "nfc",
            "check_japanese",
            "no_bom",
            "lf",
        },
        "unknown production QA option",
    )
    for k in ("max_lines", "max_line_chars", "speed_cps", "min_ms"):
        if k in p:
            require(type(p[k]) is int and p[k] > 0, "positive QA limit")
    for k in ("paired_marks", "nfc", "check_japanese", "no_bom", "lf"):
        if k in p:
            require(type(p[k]) is bool, "boolean QA option")
    require(
        isinstance(p.get("forbidden", []), list)
        and all(isinstance(x, str) and x for x in p.get("forbidden", [])),
        "forbidden terms",
    )
    require(
        all(
            word and type(count) is int and count >= 0
            for word, count in p.get("required_counts", {}).items()
        ),
        "required counts",
    )
    return p


def paired(s):
    stack = []
    marks = dict(zip("“‘『「(", "”’』」)", strict=True))
    for ch in s:
        if ch in marks:
            stack.append(marks[ch])
        elif ch in marks.values() and (not stack or stack.pop() != ch):
            return False
    return not stack


def audit(snapshot, track, policy, mapping=None):
    t = tracks(snapshot)[track]
    raw = render(t)
    problems = []
    metrics = []
    exceptions = policy.get("exceptions", {})

    def warn(k, rule, detail):
        reason = exceptions.get(k, {}).get(rule) if k else None
        if reason is not None:
            require(isinstance(reason, str) and reason.strip(), "exception reason")
        problems.append(dict(cue_id=k, rule=rule, detail=detail, exception=reason))

    if policy.get("no_bom") and raw.startswith(b"\xef\xbb\xbf"):
        warn(None, "bom", True)
    if policy.get("lf") and b"\r" in raw:
        warn(None, "newline", "crlf")
    previous = 0
    for c in t["cues"]:
        k = c["cue_id"]
        l, r = bounds(c)
        value = displayed(c)
        lines = value.split("\n")
        width = max(map(len, lines))
        count = display_count(c)
        duration = r - l
        cps = count * 1000 / duration
        metrics.append(
            dict(
                cue_id=k,
                duration_ms=duration,
                cps=round(cps, 3),
                width=width,
                lines=len(lines),
            )
        )
        if l < previous:
            warn(k, "overlap", previous - l)
        previous = max(previous, r)
        for key, n in [
            ("max_lines", len(lines)),
            ("max_line_chars", width),
            ("speed_cps", cps),
        ]:
            if key in policy and n > policy[key]:
                warn(k, key, n)
        if duration < policy.get("min_ms", 0):
            warn(k, "min_ms", duration)
        if policy.get("paired_marks") and not paired(value):
            warn(k, "paired_marks", value)
        if policy.get("nfc") and not is_normalized("NFC", value):
            warn(k, "nfc", value)
        if policy.get("check_japanese") and re.search("[ぁ-ヿ一-鿿]", value):
            warn(k, "source_residue", value)
        for word in policy.get("forbidden", []):
            if word in value:
                warn(k, "forbidden", word)
    for word, n in policy.get("required_counts", {}).items():
        actual = sum(displayed(c).count(word) for c in t["cues"])
        if actual != n:
            warn(None, "required_counts", dict(word=word, expected=n, actual=actual))
    if mapping is not None:
        from .formats import index, names

        live = index(snapshot)
        require(track == mapping["track"], "mapping track")
        if mapping["sha256"] != sha(raw) or names(t["cues"]) != [
            x["target_id"] for x in mapping["rows"]
        ]:
            warn(None, "track_changed", track)
        actual = {i: l for l in snapshot["links"] for i in l["target_ids"]}
        for row in mapping["rows"]:
            k = row["target_id"]
            if (
                live.get(k) != row["cue"]
                or actual.get(k) != row["link"]
                or [live.get(i) for i in row["source_ids"]] != row["sources"]
            ):
                warn(k, "mapping", k)
            if row["sample_id"] and (
                not live.get(row["sample_id"])
                or dict(live[row["sample_id"]], cue_id=k) != live.get(k)
            ):
                warn(k, "sample", k)
            if row["display_id"] and live.get(row["display_id"]) != row["view"]:
                warn(k, "view", k)
            if row["screen_id"] and live.get(row["screen_id"]) != row["screen"]:
                warn(k, "screen", k)
        covered = {k for row in mapping["rows"] for k in row["source_ids"]}
        omit = set(mapping["omissions"])
        if (
            any(live.get(k) != v for k, v in mapping["omitted_sources"].items())
            or set(mapping["omitted_sources"]) != omit
            or covered.intersection(omit)
            or covered | omit | set(mapping["missing"])
            != set(names(tracks(snapshot)[mapping["source"]]["cues"]))
        ):
            warn(None, "omissions", track)
    return dict(
        track=track,
        sha256=sha(raw),
        metrics=metrics,
        issues=problems,
        open_count=sum(not x["exception"] for x in problems),
        policy=policy,
    )

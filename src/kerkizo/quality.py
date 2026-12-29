"""Project thresholds and narrowly scoped, immutable review decisions."""

from .formats import (
    base,
    bounds,
    canonical,
    display_count,
    index,
    parse,
    require,
    sha,
    tracks,
)
from .intervals import intersections

DEFAULT = dict(min_ms=1, short_ms=500, speed_cps=20)
PREFIX = "qa-approval/v1/"


def policy(config):
    require(
        type(config) is dict and config.keys() <= DEFAULT.keys(), "invalid qa policy"
    )
    result = {**DEFAULT, **config}
    require(
        all(type(v) is int and 0 < v <= 9007199254740991 for v in result.values())
        and result["min_ms"] <= result["short_ms"],
        "invalid qa thresholds",
    )
    return result


def approval(p):
    entries = [
        e
        for i in p["issues"]
        for e in i["evidence"]
        if e.get("locator", "").startswith(PREFIX + "{")
    ]
    if entries:
        require(
            len(entries) == 1
            and len(p["issues"]) == 1
            and p["operation"] == "decision",
            "one warning per decision",
        )
        entry = entries[0]
        return parse(entry["locator"][len(PREFIX) :].encode()), entry["sha256"]


def fingerprint(c, policy):
    return sha(canonical([c, policy]).encode())


def approved(past):
    records = {}
    for i, p in enumerate(past):
        if record := approval(p):
            spec, digest = record
            records.setdefault(
                (spec["track"], spec["cue_id"], spec["warning"]), (digest, i)
            )
    if records:
        # Even an edit followed by a reverse requires a new decision.
        touched = {}
        for i, p in enumerate(past):
            for edit in p["edits"]:
                for c in edit["put"]:
                    touched.setdefault(c["cue_id"], i)
        return {
            k: v for k, (v, i) in records.items() if touched.get(k[1], len(past)) > i
        }
    return {}


def warnings(s, config, past):
    done = approved(past)
    for t in s["tracks"]:
        later = {k for _, k, _ in intersections(t["cues"])}
        for c in t["cues"]:
            l, r = bounds(c)
            duration = r - l
            for bad, kind in [
                (c["cue_id"] in later, "overlap"),
                (duration < config["min_ms"], "minimum"),
                (config["min_ms"] <= duration < config["short_ms"], "short"),
                (display_count(c) * 1000 > config["speed_cps"] * duration, "speed"),
            ]:
                if not bad:
                    continue
                k = c["cue_id"]
                hard = kind in ("overlap", "minimum")
                digest = done.get((t["track_id"], k, kind))
                if hard or not digest or digest != fingerprint(c, config):
                    yield dict(
                        cue_id=k, warning=kind, severity="error" if hard else "review"
                    )


def build(s, raw, config, past, spec):
    from .edit import decision

    require(
        type(spec) is dict
        and set(spec) == {"base", "track", "cue_id", "warning", "reason", "evidence"}
        and spec["base"] == base(s, raw),
        "QA decision base or fields",
    )
    require(
        all(isinstance(spec[k], str) and spec[k].strip() for k in spec if k != "base"),
        "QA evidence and reason required",
    )
    track = tracks(s)[spec["track"]]
    k = spec["cue_id"]
    require(
        not track.get("archived") and any(c["cue_id"] == k for c in track["cues"]),
        "invalid QA target",
    )
    require(
        any(
            w["cue_id"] == k
            and w["warning"] == spec["warning"]
            and w["severity"] == "review"
            for w in warnings(s, config, past)
        ),
        "no reviewable warning",
    )
    ev = dict(
        kind="agent",
        locator=PREFIX + canonical(spec),
        sha256=fingerprint(index(s)[k], config),
    )
    return decision(
        s,
        raw,
        dict(
            base=spec["base"],
            issues=[
                dict(
                    issue_id="qa",
                    decision="keep",
                    certainty="confirmed",
                    reason=spec["reason"],
                    evidence=[ev],
                )
            ],
        ),
    )


def verify(s, raw, config, past, p):
    if record := approval(p):
        expected = build(s, raw, config, past, record[0])
        require(
            p
            == dict(
                expected, patch_id=p["patch_id"], next_revision_id=p["next_revision_id"]
            ),
            "QA decision changed",
        )

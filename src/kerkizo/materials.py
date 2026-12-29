"""Prepare local evidence, listening requests and a human-readable review script."""

import re
import subprocess
import tempfile
from fractions import Fraction
from html import escape
from pathlib import Path

from .api import core
from .formats import (
    bounds,
    digest,
    displayed,
    index,
    parse,
    render,
    require,
    sha,
    stamp,
    tracks,
    window,
)
from .i18n import tr
from .production import _read, run_path
from .raw_media import extract, info
from .rounds import compare_edits


def listening(work, items, *, pad_ms=0, require_readings=False, send=False):
    require(
        items
        and type(pad_ms) is int
        and pad_ms >= 0
        and type(send) is bool
        and type(require_readings) is bool,
        "question settings",
    )
    cues = index(work.snapshot)
    prepared = []
    for raw in items:
        q = dict(raw)
        q.setdefault("kind", "listening")
        q.setdefault("blind_first", True)
        times = [bounds(cues[k]) for k in q["cue_ids"]]
        require(times and q["kind"] == "listening", "listening cues")
        a = min(t[0] for t in times)
        b = max(t[1] for t in times)
        q.setdefault(
            "window",
            window(max(0, a - pad_ms), min(work.snapshot["duration_ms"], b + pad_ms)),
        )
        require(
            q["window"]["start_ms"] <= a and q["window"]["end_ms"] >= b,
            "cue outside window",
        )
        if require_readings:
            for option in q.get("options", []):
                if re.search("[ぁ-ヿ一-鿿]", option["text"]):
                    require(
                        re.search("[가-힣]", option.get("pronunciation", "")),
                        "missing Korean reading",
                    )
        prepared.append(q)
    work.check()
    path = work.unit / work.intake["brief"]["handoff"]["snapshot_file"]
    request = core("request", path, prepared)
    require(request["base"] == work.base, "question base")
    if not send:
        return dict(items=prepared, base=work.base)
    existing = [
        x["request"]
        for x in core("open", work.unit)["reviews"]
        if x["request"]["base"] == work.base
    ]
    match = next((q for q in existing if q["items"] == prepared), None)
    if match is None:
        require(
            not any(
                q["item_id"] == i["item_id"]
                or (q["cue_ids"] == i["cue_ids"] and q["prompt"] == i["prompt"])
                for q in prepared
                for old in existing
                for i in old["items"]
            ),
            "partly repeated request",
        )
        work.check()
        match = core("ask", work.unit, prepared)
    fresh = _read(lambda: core("open", work.unit))
    require(
        fresh["base"] == work.base
        and match["items"] == prepared
        and any(r["request"] == match for r in fresh["reviews"]),
        "question verification",
    )
    return dict(request=match, count=len(prepared), reused=match in existing)


def evidence(work, run, cue_id, *, pad_ms=0, frames=None, channel="mono", speed=1):
    work.check()
    a, b = bounds(index(work.snapshot)[cue_id])
    media = core("unit", work.unit)
    result = extract(
        media["path"],
        run_path(work.unit, run),
        a,
        b,
        audio=media["identity"]["audio_index"],
        channel=channel,
        pad=pad_ms,
        speed=speed,
        frames=frames or [],
    )
    require(
        result["source_sha256"] == work.snapshot["identity"]["media_sha256"],
        "media mismatch",
    )
    work.check()
    return result


def selected(work, track, plan=None, plan_sha256=None):
    work.check()
    if plan is None:
        return work.snapshot, []
    raw = (run_path(work.unit, plan) / "plan.json").read_bytes()
    require(sha(raw) == plan_sha256, "plan digest")
    p = parse(raw)
    require(p["patch"]["base"] == work.base, "stale plan")
    preview = core("preview", work.unit, p["patch"])
    require(preview == p["preview"], "preview changed")
    s = preview["snapshot"]
    return s, compare_edits(p["patch"]["edits"], work.snapshot, s)


def report(work, run, track, *, scenes=None, plan=None, plan_sha256=None):
    s, changes = selected(work, track, plan, plan_sha256)
    t = tracks(s)[track]

    def fmt(x):
        return escape(x).replace("|", "&#124;").replace("\n", "<br>")

    lines = [
        f"# {track} · {s['revision_id']}",
        "",
        tr("Cues · {cues} · Changes in plan · {changes}").format(
            cues=len(t["cues"]), changes=len(changes)
        ),
    ]
    for event in changes:
        before, after = [
            fmt((event[side] or {}).get("text", "")) for side in ("before", "after")
        ]
        lines.append(f"- {event['track_id']} · {before} → {after}")
    for scene in scenes or [
        dict(title=tr("Entire track"), start_ms=0, end_ms=s["duration_ms"])
    ]:
        a, b = scene["start_ms"], scene["end_ms"]
        require(0 <= a < b <= s["duration_ms"], "scene window")
        lines.extend(
            [
                "",
                "## " + fmt(scene["title"]),
                "",
                "| " + " | ".join([tr("Start"), tr("End"), tr("Text")]) + " |",
                "|---|---|---|",
            ]
        )
        for c in t["cues"]:
            l, r = bounds(c)
            if l < b and a < r:
                lines.append(f"| {stamp(l)} | {stamp(r)} | {fmt(displayed(c))} |")
    out = work.run(run)
    out.save("script.md", ("\n".join(lines) + "\n").encode())
    out.save_json("changes.json", changes)
    out.save_srt("track.srt", t)
    return out.report()


def media_check(
    work,
    run,
    track,
    *,
    frames=None,
    plan=None,
    plan_sha256=None,
    check=False,
    output_format=None,
):
    s, _ = selected(work, track, plan, plan_sha256)
    t = tracks(s)[track]
    path = Path(core("unit", work.unit)["path"]).resolve(strict=True)
    video = next(
        (
            v
            for v in info(path)["streams"]
            if v["codec_type"] == "video" and not v["disposition"].get("attached_pic")
        ),
        None,
    )
    require(video, "no video")
    duration = s["duration_ms"]
    require(check or frames, "select frames")
    out = work.run(run)
    with tempfile.TemporaryDirectory() as tmp:
        regions = {}
        if output_format is None:
            payload = render(t)
            windows = [(bounds(c), [c["cue_id"]], None) for c in t["cues"]]
        else:
            from .projection import project

            require(
                "presentation" in s and track == s["presentation"]["body"],
                "select profile body",
            )
            payload, meta = project(s, output_format)
            windows = []
            p = s["presentation"]
            for row in meta["rows"]:
                area = None
                if a := row.get("event"):
                    align = int(a.get("an", p["styles"][a["style"]]["Alignment"]))
                    area = (align - 1) // 3
                    if "pos" in a:
                        y = a["pos"][1] / int(p["info"]["PlayResY"])
                        area = 2 if y < 1 / 3 else 0 if y > 2 / 3 else 1
                    regions.setdefault(area, set()).update(row["ids"])
                windows.append((row["window_ms"], row["ids"], area))
        source = Path(tmp) / ("track." + (output_format or "srt"))
        source.write_bytes(payload)

        def ff(*args):
            return subprocess.check_output(
                ["ffmpeg", "-nostdin", "-v", "error", *args], cwd=tmp
            )

        for at in frames or []:
            require(type(at) is int and 0 <= at < duration, "preview time")
            frame = ff(
                "-protocol_whitelist",
                "file",
                "-ss",
                str(at / 1000),
                "-i",
                path,
                "-map",
                "0:V:0",
                "-vf",
                f"setpts=PTS+{at}/1000/TB,subtitles={source.name}",
                "-frames:v",
                "1",
                "-f",
                "image2pipe",
                "-c:v",
                "png",
                "-",
            )
            require(frame.startswith(b"\x89PNG"), "missing preview")
            out.save(f"{at}.png", frame)
        if check:
            rate = Fraction(video["avg_frame_rate"])
            require(0 < rate <= 240, "unsupported frame rate")

            def crc(seconds, filters):
                data = ff(
                    "-f",
                    "lavfi",
                    "-i",
                    f"color=black:s=640x360:r={rate}:d={seconds}",
                    *filters,
                    "-f",
                    "framecrc",
                    "-",
                )
                return [
                    line.split(b",")[-1]
                    for line in data.splitlines()
                    if not line.startswith(b"#")
                ]

            missing = []
            signals = {}
            for area in regions or {None}:
                crop = (
                    f"crop=640:120:0:{(2 - area) * 120}" if area is not None else "null"
                )
                blank = crc(1, ["-vf", crop, "-frames:v", "1"])[0]
                framesums = crc(
                    duration / 1000, ["-vf", f"subtitles={source.name},{crop}"]
                )
                isolated = framesums
                if len(regions) > 1:
                    selected_rows = iter(meta["rows"])
                    lines = [
                        line
                        for line in payload.splitlines()
                        if not line.startswith(b"Dialogue:")
                        or next(selected_rows)["ids"][0] in regions[area]
                    ]
                    single = Path(tmp) / f"region{area}.ass"
                    single.write_bytes(b"\n".join(lines) + b"\n")
                    isolated = crc(
                        duration / 1000, ["-vf", f"subtitles={single.name},{crop}"]
                    )
                signals[area] = [
                    a != blank and b != blank
                    for a, b in zip(framesums, isolated, strict=True)
                ]
            for (a, b), ids, area in windows:
                lo, hi = [
                    -(-x * rate.numerator // (1000 * rate.denominator)) for x in (a, b)
                ]
                if not any(signals[area][lo:hi]):
                    missing.extend(ids)
            out.save_json(
                "render.json",
                dict(
                    rate=str(rate),
                    frames=len(framesums),
                    regions={str(k): sum(v) for k, v in signals.items()},
                    missing=missing,
                    sha256=digest(source),
                ),
            )
    return dict(manifest=out.report(), missing=missing if check else [])

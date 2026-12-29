"""Shared output boundary. Working exports have no release authority."""

from pathlib import Path
from tempfile import TemporaryDirectory

from . import ass, document, output_review, presentation, projection, turns
from .formats import base, encode, require, sha
from .i18n import tr
from .production_qa import profile


def checked(s, name, fmt):
    require(
        "presentation" in s
        and name == s["presentation"]["profile_id"]
        and fmt in ("ass", "srt"),
        "unknown profile or format",
    )
    return s["presentation"]


def policy_for(state, unit):
    return profile(unit, state["presentation"]["body"]) if unit else {}


def export(state, name, fmt, dest, turn=None, *, unit=None):
    if fmt == "original":
        p = checked(state, name, "ass")
        presentation.validate(state)
        require("source" in p, "no original ASS")
        raw = p["source"]["raw"].encode()
        meta = dict(format="original", sha256=sha(raw))
        fmt = "ass"
    else:
        checked(state, name, fmt)
        raw, meta = projection.project(state, fmt, policy_for(state, unit))
    path = Path(dest)
    require(path.suffix.lower() == "." + fmt, "wrong output suffix")
    with turns.new_file(path, turn) as f:
        f.write(raw)
    return dict(meta, file=str(path), working_copy=True)


def from_input(path, name, fmt, dest):
    from .api import core

    path = Path(path)
    s = document.read(path)[0] if path.is_file() else core("open", path)["snapshot"]
    return export(s, name, fmt, dest, unit=None if path.is_file() else path)


def note_changes(s, args):
    """Apply only the specified bindings, sizes and anchored SRT rules to a draft."""
    from .formats import index

    require("presentation" in s, "create a presentation first")
    require(
        args
        and args.keys()
        <= {"line_styles", "line_links", "rename_styles", "line_sizes", "inline"}
        and all(type(v) is dict and v for v in args.values()),
        tr("Check changes to line formats or inline text"),
    )
    p = s["presentation"].copy()
    rules = args.get("inline", {})
    changes = {k: v for k, v in args.items() if k != "inline"}
    if changes:
        presentation.change_styles(p, **changes)
    if rules:
        from . import inline

        cues = index(s)
        p["rules"] = p["rules"].copy()
        for k, rule in rules.items():
            require(type(rule) is dict and rule.get("mode") == "inline", "inline rule")
            inline.validate_rule(rule)
            body = rule["body_cue_id"]
            require(k in cues and body in cues, "missing inline cue")
            inline.insert(cues[body], cues[k], rule)
            p["rules"][k] = rule
    return p


def prepare(work, spec):
    from .api import core
    from .edit import diff
    from .store import load

    s, raw = load(work.unit, work.base["revision_id"])
    require(base(s, raw) == work.base, "changed")
    args = dict(spec["args"])
    name = spec["run"]
    work.verify_inputs(spec.get("inputs", []))
    conversion = None
    if spec["operation"] == "presentation-review":
        patch = output_review.decide(s, raw, **args)
    else:
        reason = args.pop("reason")
        evidence = args.pop("evidence", None)
        require(reason.strip(), "reason")
        if spec["operation"] == "convert-profile":
            from . import migration

            target, conversion = migration.prepare(work, s, args)
        elif "file" in args:
            source = args.pop("file")
            digest = work.verify_inputs([source])[source]
            content = (work.unit / source).read_bytes()
            require(sha(content) == digest, "ASS changed")
            target = ass.attach(s, content, **args)
        else:
            if args.keys() == {"profile"}:
                p = args["profile"]
            elif args.keys() == {"create"}:
                p = presentation.new(**args["create"])
            else:
                p = note_changes(s, args)
            target = dict(s, presentation=p)
            presentation.validate(target)
        patch = diff(s, raw, target, reason)
        if evidence:
            require(evidence.strip(), "empty proof")
            patch["issues"][0].update(
                certainty="confirmed", evidence=[dict(kind="agent", locator=evidence)]
            )
    preview = core("preview", work.unit, patch)["snapshot"]
    run = work.run(name + "-files")
    run.save_json("spec.json", spec)
    if conversion:
        run.save_json("conversion.json", conversion)
    old = presentation.style_usage(s.get("presentation", {}))
    new = presentation.style_usage(preview.get("presentation", {}))
    impact = {
        k: dict(before=old.get(k), after=new.get(k))
        for k in sorted(old.keys() | new.keys())
        if old.get(k) != new.get(k)
    }
    if impact:
        run.save_json("line-styles.json", impact)
    reports = save_outputs(work, preview, run, "preview")
    run.report()
    paths = [
        str((run.folder / k).relative_to(work.unit))
        for k in [*run.files, "manifest.json"]
    ]
    return dict(
        patch=patch,
        **({"line_style_changes": impact} if impact else {}),
        **({"conversion": conversion} if conversion else {}),
        artifacts=paths,
        outputs=reports,
        presentation_pending=output_review.pending(preview),
        plan_sha256=work.prepare(name, patch, paths),
    )


def save_outputs(work, preview, run, prefix):
    reports = {}
    for fmt in ("ass", "srt"):
        try:
            content, meta = projection.project(
                preview, fmt, profile(work.unit, preview["presentation"]["body"])
            )
        except ValueError as e:
            reports[fmt] = dict(blocked=str(e))
            continue
        run.save(prefix + "." + fmt, content)
        reports[fmt] = meta
    run.save_json("outputs.json", reports)
    return reports


def verify_outputs(u, plan, name):
    """Plans pin the converter result as well as its saved preview."""
    from json import loads as parse

    s = plan["preview"]["snapshot"]
    for f in plan["inputs"]:
        if f != f"runs/{name}-files/outputs.json":
            continue
        reports = parse((u / f).read_bytes())
        require(reports.keys() == {"ass", "srt"}, "incomplete report")
        for fmt, expected in reports.items():
            try:
                raw, meta = projection.project(
                    s, fmt, profile(u, s["presentation"]["body"])
                )
            except ValueError as e:
                require(expected == dict(blocked=str(e)), "projection changed")
            else:
                require(
                    sha(raw) == expected.get("sha256")
                    and presentation.digest(meta) == presentation.digest(expected),
                    "projection changed",
                )


def release(op, u, s, ref, reviews, past, read, policy, data, verify, *, cited=None):
    from .store import persist

    name, fmt = data
    p = checked(s, name, fmt)
    report = output_review.status(s, reviews, past, read, policy, fmt, cited=cited)
    raw = None
    config = profile(u, p["body"])
    if not report.get("invalid"):
        raw, meta = projection.project(s, fmt, config)
        if fmt == "srt":
            report["output_qa"] = [
                x for x in meta["warnings"] if not x.get("exception")
            ]
            from .formats import bounds, display_count, import_srt

            for c, row in zip(
                import_srt(raw, "check", "und", "other")["cues"],
                meta["rows"],
                strict=True,
            ):
                l, r = bounds(c)
                require([l, r] == row["window_ms"], "SRT roundtrip")
                if r - l < policy["min_ms"]:
                    report["output_qa"].append(dict(ids=row["ids"], rule="minimum"))
                elif len(row["ids"]) > 1 or row["ids"][0] in p["rules"]:
                    if r - l < policy["short_ms"] or display_count(c) * 1000 > policy[
                        "speed_cps"
                    ] * (r - l):
                        report["output_qa"].append(
                            dict(ids=row["ids"], rule="short or speed")
                        )
        else:
            from .formats import displayed, index

            parsed = ass.inspect(raw)
            require(parsed["status"] == "editable", "ASS roundtrip")
            cues = index(s)
            for item, row in zip(parsed["events"], meta["rows"], strict=True):
                k = row["ids"][0]
                a = row["event"]
                x, y = row["window_ms"]
                require(
                    item["text"] == displayed(cues[k])
                    and item["display"] == dict(start_ms=x, end_ms=y)
                    and item["style"] == p["styles"][a["style"]]["Name"]
                    and dict(item["attrs"], style=a["style"]) == a,
                    "ASS event mismatch",
                )
                if y - x < policy["min_ms"]:
                    report.setdefault("output_qa", []).append(
                        dict(ids=[k], rule="minimum")
                    )
            for w in meta["warnings"]:
                if w["rule"] != "placement" and not w.get("exception"):
                    report.setdefault("output_qa", []).append(w)
    if op == "status":
        return report
    for key, items in report.items():
        require(not items, "blocked " + key)
    require(raw and meta["rows"], "empty output")
    dest = u / "final" / f"{name}-{s['revision_id']}-{fmt}"
    require(
        not dest.parent.is_symlink() and not dest.exists() and not dest.is_symlink(),
        "final exists or unsafe",
    )
    dest.parent.mkdir(exist_ok=True)
    filename = "subtitle." + fmt
    manifest = encode(dict(meta, base=ref, policy=config))
    with TemporaryDirectory(dir=dest.parent) as tmp:
        d = Path(tmp)
        persist(d / filename, raw)
        persist(d / "manifest.json", manifest)
        require(
            (d / filename).read_bytes() == raw
            and (d / "manifest.json").read_bytes() == manifest
            and verify()
            and profile(u, p["body"]) == config
            and not dest.exists(),
            "concurrent edit",
        )
        d.rename(dest)
    return dict(
        file=str(dest / filename), sha256=sha(raw), manifest=str(dest / "manifest.json")
    )

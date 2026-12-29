"""Production CLI. Only named operations with structured inputs are exposed."""

from .formats import parse, require, sha, tracks
from .production import run_path, session


def produce(unit, spec):
    op = spec["operation"]
    with session(unit) as work:
        if op == "inspect":
            from .corrections import opinion_refs
            from .output_review import pending
            from .presentation import style_usage

            usage = style_usage(work.snapshot.get("presentation", {}))
            return dict(
                **({"line_styles": usage} if usage else {}),
                **(
                    {"presentation_pending": pending(work.snapshot)}
                    if "presentation" in work.snapshot
                    else {}
                ),
                base=work.base,
                blockers=work.intake["brief"]["handoff"]["blockers"],
                locks=work.intake["brief"]["handoff"]["locks"],
                previous=work.intake["previous"],
                recheck=work.intake["recheck"],
                pending_summary=work.intake["brief"]["pending_summary"],
                opinion_refs=list(opinion_refs(unit)),
                opinions=[
                    dict(row, requires_reassessment=row["base"] != work.base)
                    for row in work.opinions
                ],
                manual=work.manual_changes,
            )
        if op == "publish":
            require(
                set(spec) == {"operation", "run", "approved_sha256"},
                "publication fields",
            )
            return work.publish(spec["run"], approved_sha256=spec["approved_sha256"])
        require(
            spec.keys() <= {"operation", "base", "args", "run", "inputs"}
            and spec["base"] == work.base,
            "wrong production base or fields",
        )
        require(isinstance(spec["args"], dict), "object arguments")
        if op in ("presentation", "presentation-review", "convert-profile"):
            from .profile_io import prepare

            return prepare(work, spec)
        args = dict(spec["args"])
        for key in ("mapping", "sample"):
            ref = args.get(key)
            if isinstance(ref, dict) and set(ref) == {"run", "plan_sha256"}:
                args[key] = saved_mapping(work, **ref)
        if op == "listening":
            return work.listening(**args)
        if op in ("evidence", "report", "preview-media", "render-check"):
            from .materials import evidence, media_check, report

            if op == "evidence":
                return evidence(work, spec["run"], **args)
            if op == "report":
                return report(work, spec["run"], **args)
            return media_check(work, spec["run"], check=op == "render-check", **args)
        if op == "correspondence":
            return work.correspondence(**args)
        if op == "qa":
            return work.audit(**args)
        if op == "pending":
            return work.pending_review(**args)
        if op == "suggest-links":
            return work.suggest_links(**args)
        if op == "decide":
            result = work.decide(**args)
        elif op == "edit":
            result = work.edit(**args)
        elif op == "translation":
            result = work.translation(**args)
        else:
            raise ValueError("unknown production operation")
        from .api import core
        from .production_qa import audit, profile

        name = spec["run"]
        require(not run_path(work.unit, name).exists(), "run exists")
        work.verify_inputs(spec.get("inputs", []))
        preview = core("preview", work.unit, result["patch"])["snapshot"]
        track = args["target"] if op == "translation" else args["track"]
        result["audit"] = audit(
            preview, track, profile(work.unit, track), result.get("mapping")
        )
        run = work.run(name + "-files")
        run.save_json("spec.json", spec)
        run.save_json("qa.json", result["audit"])
        run.save_srt("preview.srt", tracks(preview)[track])
        if "presentation" in preview:
            from .output_review import pending
            from .profile_io import save_outputs

            result["outputs"] = save_outputs(work, preview, run, "profile")
            result["presentation_pending"] = pending(preview)
        if "mapping" in result:
            run.save_json("mapping.json", result["mapping"])
        run.report()
        paths = [
            str((run.folder / f).relative_to(work.unit))
            for f in [*run.files, "manifest.json"]
        ]
        result["artifacts"] = paths
        result["plan_sha256"] = work.prepare(name, result["patch"], paths)
        return result


def saved_mapping(work, run, plan_sha256):
    """Resolve only a unit-local mapping pinned by the reviewed plan."""
    path = run_path(work.unit, run) / "plan.json"
    artifact = run_path(work.unit, run + "-files") / "mapping.json"
    require(not path.is_symlink() and not artifact.is_symlink(), "unsafe mapping path")
    raw = path.read_bytes()
    require(sha(raw) == plan_sha256, "wrong mapping plan")
    local = str(artifact.relative_to(work.unit))
    expected = parse(raw)["inputs"][local]
    work.verify_inputs({local: expected})
    data = artifact.read_bytes()
    require(sha(data) == expected, "changed mapping")
    return parse(data)

"""Shared callable interface. File inputs retain their original bytes."""

from pathlib import Path

from .agent import compare, trace
from .edit import apply, decision, diff
from .formats import (
    check_request,
    document,
    encode,
    export,
    import_srt,
    parse,
    request,
    require,
    response,
    schema,
    sha,
    shape,
    tracks,
    uid,
    verify_receipt,
)
from .store import project, registered, unit

HELP = [
    "help [--json]",
    "capabilities",
    "produce UNIT SPEC",
    "log UNIT",
    "project-log PROJECT",
    "project-plan PROJECT SPEC",
    "project-commit PROJECT SPEC --approve HASH",
    "project-diff PROJECT FROM TO [UNIT_ID]",
    "project-copy PROJECT ID UNIT_ID NEW_FILE",
    "branch UNIT REF NEW_FILE",
    "restore-plan UNIT SPEC",
    "restore-apply UNIT SPEC --approve HASH",
    "commit UNIT SPEC",
    "tag UNIT SPEC",
    "compare-commits UNIT FROM TO [OPTIONS]",
    "inspect-ass FILE [INPUT TRACK]",
    "export-profile INPUT PROFILE FORMAT DEST",
    "begin|turn|finish UNIT",
    "reclaim UNIT --confirm TURN_ID",
    "schema [KIND]",
    "handoff UNIT [--brief | --context [--human-changes]] [--progress]",
    "changes UNIT [--since-last-handoff | --since REVISION] [--actor TYPE] [--track TRACK] [--summary]",
    "acknowledge UNIT --through REVISION [--token TOKEN] [--name NAME]",
    "editor [--media FILE] [--srt LANG=FILE] [--unit UNIT]",
    "final UNIT TRACK | --profile ID --format FORMAT",
    "compose UNIT MANIFEST NEW_FILE",
    "start UNIT TRACK_JSON...",
    "init UNIT SNAPSHOT",
    "add-track UNIT (TRACK_JSON | --id ID --language LANG --role ROLE [--source ID] [--srt FILE | --clone TRACK] [--label NAME] [--content KIND]) [--links JSON] [--reason TEXT] [--base REVISION] [--preview]",
    "propose SNAPSHOT PATCH AUTHOR",
    "offer UNIT FILE",
    "proposals UNIT [ID]",
    "proposal-plan UNIT SPEC",
    "adopt UNIT SPEC",
    "tracks UNIT [--all]",
    "compare-tracks UNIT LEFT RIGHT [--base REVISION] [--kind KIND] [--from-ms N] [--to-ms N] [--offset N] [--limit N]",
    "track-state UNIT ID archive|restore [--base REVISION] [--preview]",
    "open|history|reverse UNIT",
    "status UNIT [--track TRACK | --profile ID --format FORMAT]",
    "qa-approve UNIT SPEC",
    "pending UNIT [--base REVISION] [--track TRACK] [--flag FLAG] [--cue ID] [--from-ms N] [--to-ms N] [--offset N] [--limit N] [--evidence]",
    "trace UNIT CUE",
    "ask UNIT (ITEMS | --conflicts PATCH)",
    "withdraw UNIT REQUEST ITEM REASON",
    "notice UNIT MESSAGE_JSON",
    "notices UNIT",
    "comments UNIT",
    "draft|submit|correct UNIT RESPONSE",
    "diff SNAPSHOT TARGET",
    "decide SNAPSHOT DECISIONS",
    "compare SNAPSHOT TRACK SRT",
    "preview|apply UNIT PATCH",
    "simulate SNAPSHOT PATCH (isolated)",
    "receipt BASE PATCH RESULT QA RECEIPT",
    "render TRACK_JSON NEW_FILE",
    "check KIND FILE",
    "unit UNIT",
    "import FILE ID LANG ROLE [SOURCE]",
    "export SNAPSHOT TRACK NEW_FILE",
    "request SNAPSHOT [ITEMS_JSON]",
    "review SNAPSHOT REQUEST RESPONSE",
]


KINDS = ("snapshot", "request", "response", "patch", "receipt")


def commands():
    result = {}
    for line in HELP:
        names, _, args = line.partition(" ")
        for name in names.split("|"):
            effect = "read"
            if name in {
                "begin",
                "produce",
                "commit",
                "tag",
                "restore-apply",
                "project-commit",
                "finish",
                "reclaim",
                "offer",
                "acknowledge",
                "init",
                "track-state",
                "add-track",
                "start",
                "ask",
                "withdraw",
                "notice",
                "draft",
                "submit",
                "correct",
                "apply",
                "final",
            }:
                effect = "project"
            elif name in {
                "project-copy",
                "branch",
                "render",
                "export",
                "compose",
                "export-profile",
            }:
                effect = "new_file"
            elif name == "editor":
                effect = "interactive"
            result[name] = dict(arguments=args, effect=effect)
    return result


def raw(x):
    if isinstance(x, bytes):
        return x
    if isinstance(x, (dict, list)):
        return encode(x)
    return Path(x).read_bytes()


def data(x):
    return x if isinstance(x, (dict, list)) else parse(raw(x))


def add_track(u, args):
    from .registration import build

    before = project("open", u)
    opts = {}
    given = None
    if args and not str(args[0]).startswith("--"):
        given, *args = args
    flags = iter(args)
    for key in flags:
        require(
            key not in opts
            and key
            in {
                "--id",
                "--clone",
                "--label",
                "--content",
                "--language",
                "--role",
                "--source",
                "--srt",
                "--links",
                "--reason",
                "--base",
                "--preview",
            },
            "invalid add-track option",
        )
        val = True if key == "--preview" else next(flags, None)
        require(
            val is not None and not str(val).startswith("--"), "missing option value"
        )
        opts[key] = val
    ref = before["base"]
    require(opts.get("--base", ref["revision_id"]) == ref["revision_id"], "stale base")
    require(
        "--clone" not in opts or (given is None and "--srt" not in opts),
        "ambiguous input",
    )
    if given is not None:
        require(
            not opts.keys()
            & {
                "--id",
                "--language",
                "--role",
                "--source",
                "--srt",
                "--label",
                "--content",
            },
            "track and metadata conflict",
        )
        track = shape(data(given), "track")
    else:
        require(
            opts.get("--role")
            in ("transcript", "translation", "candidate", "reference", "other")
            and ("--source" in opts) == (opts["--role"] == "translation")
            and all(k in opts for k in ("--id", "--language")),
            "track metadata or source",
        )
        track = import_srt(
            raw(opts["--srt"]) if "--srt" in opts else b"",
            opts["--id"],
            opts["--language"],
            opts["--role"],
            opts.get("--source"),
        )
        for k in ("label", "content"):
            if "--" + k in opts:
                track[k] = opts["--" + k]
    if "--clone" in opts:
        from .registration import clone

        track = clone(track, tracks(before["snapshot"])[opts["--clone"]])
    links = data(opts.get("--links", []))
    p = build(
        before["snapshot"]["identity"],
        ref,
        track,
        links,
        opts.get("--reason", "register track"),
    )
    if "--clone" in opts:
        p["clone_from"] = opts["--clone"]
    if opts.get("--preview"):
        project("preview", u, encode(p))
        return p
    return project("apply", u, encode(p))


def core(op, *args):
    match op, args:
        case "branch", (u, ref, path):
            return project(op, u, (ref, path))
        case "restore-plan", (u, spec):
            return project(op, u, data(spec))
        case "restore-apply", (u, spec, "--approve", approval):
            return project(op, u, (data(spec), approval))
        case "project-log", (path,):
            from .series import Series

            rows = Series(path).history()
            return [dict(v, id=k) for k, v in reversed(rows.items())]
        case "project-plan", (path, spec):
            from .series import Series

            return Series(path).record(data(spec))
        case "project-commit", (path, spec, "--approve", approval):
            from .series import Series

            require(isinstance(approval, str), "approval")
            return Series(path).record(data(spec), approval)
        case "project-diff", (path, a, b, *member) if len(member) <= 1:
            from .series import Series

            return Series(path).diff(a, b, *member)
        case "project-copy", (path, key, name, dest):
            from .series import Series

            return Series(path).copy(key, name, dest)
        case "log", (u,):
            return project(op, u)
        case "commit" | "tag", (u, spec):
            return project(op, u, data(spec))
        case "compare-commits", (u, a, b, *opt) if len(opt) <= 1:
            opts = data(opt[0]) if opt else {}
            require(
                isinstance(opts, dict)
                and opts.keys() <= {"track", "kind", "pair", "pad", "gap"},
                "comparison options",
            )
            return project(op, u, (a, b, opts))
        case "inspect-ass", (path, source, track):
            from . import ass
            from . import document as independent

            result = core("inspect-ass", path)
            s = (
                independent.read(Path(source))[0]
                if Path(source).is_file()
                else core("open", source)["snapshot"]
            )
            result["comparison"] = ass.compare(result, s, track)
            return result
        case "inspect-ass", (path,):
            from .ass import inspect
            from .presentation import LIMIT

            with Path(path).open("rb") as f:
                return inspect(f.read(LIMIT + 1))
        case "export-profile", (source, name, fmt, dest):
            from .profile_io import from_input

            return from_input(source, name, fmt, dest)
        case "status" | "final", (u, "--profile", name, "--format", fmt):
            return project(op, u, (name, fmt))
        case "produce", (u, spec):
            from .workflow import produce

            return produce(u, data(spec))
        case "help" | "--help", ():
            return HELP
        case "help" | "--help", ("--json",):
            return dict(
                schema="subwork.help.v1",
                commands=commands(),
                success=0,
                error=2,
                stdout="JSON",
                stderr="JSON error",
                start="handoff UNIT",
                write_start="begin UNIT",
            )
        case "capabilities", ():
            return dict(
                schema="subwork.capabilities.v1",
                documents={k: f"subwork.{k}.v3" for k in KINDS},
                features=[
                    "unit_turns",
                    "commits_v1",
                    "project_commits_v1",
                    "restore_commit_v1",
                    "handoff",
                    "handoff_human_changes",
                    "handoff_brief",
                    "pending_pages",
                    "add_track",
                    "track_roles",
                    "track_visibility",
                    "compare_tracks",
                    "adopt",
                    "offers_v1",
                    "composition_v1",
                    "presentation_v1",
                    "line_sizes",
                    "line_styles",
                    "srt_inline",
                    "multiple_screens",
                    "qa_approval_v1",
                    "changes",
                    "acknowledge",
                    "entry_fingerprints",
                    "withdraw",
                    "actor",
                    "protection",
                    "conflict_questions",
                    "partial_responses",
                    "unanswered_ids",
                    "notices",
                    "comments",
                    "preview",
                    "correct",
                ],
                commands=commands(),
            )
        case "begin" | "turn" | "finish", (u,):
            from .turns import command

            return command(op, u)
        case "reclaim", (u, "--confirm", turn_id):
            from .turns import command

            return command(op, u, turn_id)
        case "schema", ():
            return schema
        case "schema", (kind,):
            require(kind in KINDS, "unknown document kind")
            return {
                "$schema": schema["$schema"],
                "$ref": "#/$defs/" + kind,
                "$defs": schema["$defs"],
            }
        case "handoff", (u, "--context", "--human-changes"):
            return project(op, u, "--human-changes")
        case "pending", (u, *args):
            from .brief import options

            return project(op, u, options(args))
        case "handoff", (u, "--brief"):
            return project(op, u, "--brief")
        case "handoff", (u, "--context"):
            return project(op, u, "--context")
        case "changes" | "acknowledge", (u, *args):
            from .rounds import options

            return project(op, u, options(args, op == "acknowledge"))
        case "withdraw", (u, qid, key, reason):
            return project(op, u, (qid, key, reason))
        case "compare-tracks", (u, left, right, *rest):
            return project(op, u, (left, right, rest))
        case "offer" | "proposal-plan" | "qa-approve", (u, path):
            return project(op, u, data(path))
        case "proposals", (u, *rest) if len(rest) <= 1:
            return project(op, u, rest[0] if rest else None)
        case "propose", (snapshot, patch, author):
            from .offers import make

            original = raw(snapshot)
            return make(document(original, "snapshot"), original, data(patch), author)
        case "adopt", (u, spec):
            from .adoption import prepare

            return prepare(Path(u), data(spec))[0]
        case "tracks", (u,):
            return project(op, u, False)
        case "tracks", (u, "--all"):
            return project(op, u, True)
        case "track-state", (u, tid, action, *rest):
            from .registration import visibility

            opened = project("open", u)
            preview = rest[-1:] == ["--preview"]
            if preview:
                rest.pop()
            require(
                not rest or rest == ["--base", opened["base"]["revision_id"]],
                "stale base or invalid options",
            )
            p = visibility(opened["snapshot"], opened["base"], tid, action)
            if preview:
                project("preview", u, encode(p))
                return p
            return project("apply", u, encode(p))
        case "add-track", (u, *args):
            return add_track(u, args)
        case "status", (u, "--track", tid):
            return project(op, u, tid)
        case "unit", (u,):
            return unit(u)
        case (
            "handoff"
            | "open"
            | "comments"
            | "notices"
            | "history"
            | "status"
            | "reverse",
            (u,),
        ):
            return project(op, u)
        case "trace", (u, key):
            return trace(project("history", u), key)
        case "start", (u, first, *rest):
            info = registered(u)
            s = dict(
                schema="subwork.snapshot.v3",
                identity=info["identity"],
                duration_ms=info["duration_ms"],
                revision_id=uid(),
                tracks=[data(x) for x in [first, *rest]],
                links=[],
                pending=[],
                deferred=[],
            )
            return project("init", u, encode(s))
        case "ask", (u, "--conflicts", x):
            return project("conflicts", u, raw(x))
        case "notice" | "ask", (u, items):
            return project(op, u, data(items))
        case "compose", (u, manifest, path):
            return project(op, u, (data(manifest), Path(path)))
        case "final", (u, tid):
            return project(op, u, tid)
        case "init" | "apply" | "preview" | "draft" | "submit" | "correct", (u, x):
            return project(op, u, raw(x))
        case "check", (kind, x):
            b = raw(x)
            document(b, kind)
            return dict(sha256=sha(b))
        case "render", (t, path):
            return export(data(t), path)
        case "import", (f, tid, lang, role, *src) if len(src) <= 1:
            return import_srt(raw(f), tid, lang, role, *src)
        case "receipt", (a, b, c, d, e):
            s, p, out, log, r = map(raw, (a, b, c, d, e))
            return verify_receipt(
                document(s, "snapshot"),
                s,
                document(p, "patch"),
                p,
                document(out, "snapshot"),
                out,
                log,
                document(r, "receipt"),
            )
    if (
        op in {"export", "diff", "decide", "simulate", "compare", "request", "review"}
        and args
    ):
        b = raw(args[0])
        s = document(b, "snapshot")
        match op, args[1:]:
            case "export", (tid, path):
                return export(tracks(s)[tid], path)
            case "diff", (x,):
                target = data(x)
                require(s["revision_id"] == target["revision_id"], "revision")
                return diff(s, b, target)
            case "decide", (x,):
                return decision(s, b, data(x))
            case "simulate", (x,):
                return apply(s, b, data(x))
            case "compare", (tid, x):
                return compare(s, tid, raw(x))
            case "request", items if len(items) <= 1:
                return request(s, b, data(items[0]) if items else [])
            case "review", (q, r):
                qb = raw(q)
                obj = parse(qb)
                check_request(s, b, obj)
                response(s, obj, qb, data(r))
                return True
    raise ValueError("invalid command or argument count, see kerkizo help")

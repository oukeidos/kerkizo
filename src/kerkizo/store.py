"""Serial, immutable unit history. The current pointer is published last."""

import fcntl
import json
import os
import subprocess
import tempfile
import time
import tomllib
from collections import defaultdict
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from copy import deepcopy
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from pathlib import Path

from . import (
    brief,
    catalog,
    history_cache,
    inspection,
    media_cache,
    offers,
    protection,
    quality,
    registration,
    rounds,
)
from .agent import evidence, handoff, qa, status
from .comment_history import (
    annotate,
    collect_notes,
    resolve_notes,
    review_token,
    signatures,
)
from .edit import actor_of, apply, reverse, verify_inverse
from .environment import full_verify
from .finalization import track_status
from .formats import (
    base,
    check_request,
    digest,
    document,
    encode,
    index,
    parse,
    render,
    request,
    request_targets,
    require,
    response,
    response_entries,
    sha,
    shape,
    stored_render,
    tracks,
    validate,
    verify_receipt,
)
from .i18n import tr
from .impact import impact, pending_rows
from .media_cache import stamp
from .notices import notice, read_notices

_query = ContextVar("query", default=None)
_waiting = ContextVar("waiting", default=None)


class ReadCheck:
    """Accumulate the input and history dependencies of one optimistic read."""

    def __init__(self):
        self.files = {}
        self.prefix = None
        self.human_events = None
        self.since = None

    def include(self, files):
        for path, key in files.items():
            stable(self.files.setdefault(path, key) == key)


class StaleRead(ValueError):
    """An optimistic read could not get a consistent inventory."""


def stable(ok):
    if not ok:
        raise StaleRead(stale_message())


def stale_message():
    return tr("Version or reviews changed while reading. Refresh.")


def observe(path):
    if check := _query.get():
        check.include({path: stamp(path)})
    return path


def checked_read(path, proof):
    if proof is None:
        return path.read_bytes()
    key = stamp(path)
    raw = path.read_bytes()
    require(stamp(path) == key, "file changed during verification")
    proof[path] = key
    return raw


def unchanged(proof):
    try:
        return all(stamp(path) == key for path, key in proof.items())
    except OSError:
        return False


@lru_cache(maxsize=8)
def probe_media(media, key, fingerprint=None):
    fingerprint = fingerprint or digest(media)
    inspection.report(tr("Checking media duration and audio tracks"))
    raw = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a",
            "-show_entries",
            "stream=index:format=duration",
            "-of",
            "json",
            media,
        ],
        stderr=subprocess.PIPE,
    )
    probe = json.loads(raw)
    actual = (Decimal(probe["format"]["duration"]) * 1000).to_integral_value(
        rounding=ROUND_HALF_UP
    )
    require(key == stamp(media), media_cache.changed_message())
    return fingerprint, actual, len(probe["streams"])


def registered(path):
    u = Path(path).resolve(strict=True)
    inspection.report(tr("Checking project and input"))
    project = u.parent.parent
    root = project.parent.parent
    config = tomllib.loads(observe(project / "project.toml").read_text("utf8"))
    pid = config["id"]
    entry = tomllib.loads(observe(root / "workspace.toml").read_text("utf8"))[
        "projects"
    ][pid]
    require(
        project.name == pid
        and u.parent == project / "units"
        and entry["layout"] == "standard"
        and entry["read_only"] is False
        and (root / entry["path"]).resolve() == project,
        "registration",
    )
    require(
        config["kind"] in ("film", "series")
        and config["source_language"]
        and config["target_language"],
        "project metadata",
    )
    inputs = u / "inputs"
    identity = tomllib.loads(observe(inputs / "media.toml").read_text("utf8"))
    media = inputs / identity.pop("path")
    duration = identity.pop("duration_ms")
    identity.update(project_id=pid, unit_id=u.name)
    shape(identity, "identity")
    shape(duration, "ms")
    inspection.report(tr("Comparing registered version and specification"))
    require(
        identity["media_sha256"] in observe(inputs / "manifest.md").read_text("utf8"),
        "manifest or media digest",
    )
    require(duration > 0, "media duration or audio index")
    return dict(
        identity=identity,
        duration_ms=duration,
        path=str(media),
        qa=quality.policy(config.get("qa", {})),
    )


def media_digest(media, key, *, full=False, exclude=None):
    return media_cache.fingerprint(
        media,
        key,
        digest,
        full=full or full_verify(),
        exclude=exclude,
    )


def media_info(media, key, fingerprint, *, full=False):
    probe = probe_media.__wrapped__ if full or full_verify() else probe_media
    _, actual, streams = probe(media, key, fingerprint)
    require(key == stamp(media), media_cache.changed_message())
    return actual, streams


def unit(path, *, recorded=False, publication=False):
    info = registered(path)
    source = Path(info["path"])
    strict = full_verify()
    if recorded and not strict:
        return info
    media = observe(source).resolve(strict=True)
    info["path"] = str(media)
    key = stamp(observe(media))
    identity = info["identity"]
    fingerprint = media_digest(
        media, key, full=publication, exclude=Path(path).resolve().parent.parent
    )
    require(fingerprint == identity["media_sha256"], "manifest or media digest")
    actual, streams = media_info(media, key, fingerprint, full=publication)
    require(
        info["duration_ms"] == actual and identity["audio_index"] < streams,
        "media duration or audio index",
    )
    if publication:
        info["_verified"] = key
    return info


def still_verified(u, info):
    # The full scan precedes the writer lock. Pin its exact file and inputs
    # through publication instead of scanning a second time under the lock.
    current = registered(u)
    media = Path(current["path"]).resolve(strict=True)
    return dict(current, path=str(media), _verified=stamp(media)) == info


def persist(path, raw, replace=False, *, publication=None):
    if publication is None:
        path.parent.mkdir(parents=True, exist_ok=True)
    if not replace and path.exists():
        require(path.read_bytes() == raw, f"immutable collision {path}")
        return
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=".save-", delete=False
    ) as f:
        tmp = Path(f.name)
        try:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
            with publication(path, tmp) if publication else nullcontext():
                if replace:
                    os.replace(tmp, path)
                else:
                    os.link(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def stop(stage):
    if os.getenv("KERKIZO_FAIL", os.getenv("SUBWORK_FAIL")) == stage:
        os._exit(91)


def revision(u, rid):
    return u / "history/revisions" / shape(rid, "id")


def patch_dir(u, pid):
    return u / "history/patches" / shape(pid, "id")


# A read-only snapshot is shared only within one operation. Each reuse
# rechecks the original read set, including when entering the unit lock.
_transaction = ContextVar("loaded", default=None)
_review_basis = ContextVar("review_basis", default=None)


@contextmanager
def snapshot_reads(basis=None):
    full = full_verify()
    token = _transaction.set(None if full else {})
    review_token = _review_basis.set(None if full else basis)
    try:
        yield
    finally:
        _review_basis.reset(review_token)
        _transaction.reset(token)


@lru_cache(maxsize=16)
def validated_snapshot(fingerprint):
    # Cache only the validation result, never a caller-owned mutable object.
    return {}


def load(u, rid, proof=None):
    folder = revision(u, rid)
    cache = _transaction.get()
    if cache is not None and folder in cache:
        saved, data = cache[folder]
        if unchanged(saved):
            if proof is not None:
                proof.update(saved)
            if check := _query.get():
                check.include(saved)
            return data
    files = {}
    raw = checked_read(folder / "snapshot.json", files)
    fingerprint = sha(raw)
    known = {} if full_verify() else validated_snapshot(fingerprint)
    reuse = known or history_cache.matches("snapshot", fingerprint)
    s = json.loads(raw) if reuse else document(raw, "snapshot")
    require(s["revision_id"] == rid, "revision")
    for t in s["tracks"]:
        data = checked_read(folder / "tracks" / (t["track_id"] + ".srt"), files)
        require(
            sha(data) == t["srt_sha256"] if reuse else data == stored_render(t),
            "track file",
        )
    if not reuse:
        known["validated"] = True
    history_cache.confirmed("snapshot", fingerprint)
    if check := _query.get():
        check.include(files)
    if proof is not None:
        proof.update(files)
    if cache is not None:
        if len(cache) >= 4:
            cache.pop(next(iter(cache)))
        cache[folder] = (files, (s, raw))
    return s, raw


def stage_file(staged, path, raw):
    persist(path, raw)
    staged[path] = sha(raw)


def verify_staged(staged):
    proof = {}
    for path, expected in staged.items():
        require(sha(checked_read(path, proof)) == expected, "staged file changed")
    require(unchanged(proof), "staged files changed")
    return proof


def write_revision(u, s, pid, staged):
    folder = revision(u, s["revision_id"])
    stage_file(staged, folder / "parent", pid.encode())
    raw = encode(s)
    stage_file(staged, folder / "snapshot.json", raw)
    stop("snapshot")
    for t in s["tracks"]:
        stage_file(
            staged, folder / "tracks" / (t["track_id"] + ".srt"), stored_render(t)
        )
    stop("tracks")
    return raw


@lru_cache(maxsize=4)
def verified(u):
    return {"prefix": history_cache.restore(u, unchanged)}


def archive_reverse(s, p):
    return p.get("operation") == "reverse" and any(
        t.get("archived") for t in s["tracks"]
    )


def history(u, s, raw):
    proof = {}
    start = sha(raw)
    cache = verified(u) if not full_verify() else {}
    prior = cache.get("prefix")

    query = _query.get()
    compare = query is not None and query.human_events is not None
    past = []
    ever = set()
    revisions = set()
    while True:
        inspection.report(
            tr("Checking history · Checked {count}").format(count=len(past))
        )
        rid = s["revision_id"]
        require(rid not in revisions, "history cycle")
        if prior and prior[0] == sha(raw) and unchanged(prior[1]):
            require(not revisions.intersection(prior[4]), "history cycle")
            past.extend(deepcopy(prior[2]))
            ever.update(prior[3])
            revisions.update(prior[4])
            proof.update(prior[1])
            break
        revisions.add(rid)
        ever.update(index(s))
        pid = checked_read(revision(u, rid) / "parent", proof).decode("utf8")
        if not pid:
            require(
                checked_read(u / "runs" / rid / "initial.json", proof) == raw,
                "initial hash",
            )
            break
        folder = patch_dir(u, pid)
        pb = checked_read(folder / "patch.json", proof)
        p = history_cache.checked_patch(pb)
        receipt = document(checked_read(folder / "receipt.json", proof), "receipt")
        require(p["patch_id"] == pid, "patch id")
        previous, b = load(u, p["base"]["revision_id"], proof)
        verify_receipt(
            previous, b, p, pb, s, raw, checked_read(folder / "qa.txt", proof), receipt
        )
        from .adoption import verify

        verify(previous, b, p, historical=True)
        if archive_reverse(previous, p):
            parent_id = checked_read(
                revision(u, previous["revision_id"]) / "parent", proof
            ).decode("utf8")
            require(
                parent_id and parent_id == p.get("reverts_patch_id"), "reverse parent"
            )
            parent = history_cache.checked_patch(
                checked_read(patch_dir(u, parent_id) / "patch.json", proof)
            )
            original, orig_raw = load(u, parent["base"]["revision_id"], proof)
            require(
                sha(orig_raw) == parent["base"]["snapshot_sha256"], "reverse origin"
            )
            verify_inverse(previous, b, p, parent, original)
        offers.check_file(u, p, proof)
        if "registration" in p or "visibility" in p:
            require(
                registration.transition(previous, p, ()) == s,
                "registration history mismatch",
            )
        if compare:
            if rid == query.since:
                compare = False
            elif actor_of(p)["type"] == "human":
                query.human_events[rid] = rounds.compare_edits(p["edits"], previous, s)
        past.append(p)
        s, raw = previous, b
    if not full_verify() and (not prior or prior[0] != start or proof != prior[1]):
        entry = (start, proof, deepcopy(past), ever.copy(), revisions.copy())
        if check := _query.get():
            check.prefix = cache, entry
        else:
            cache["prefix"] = entry
            history_cache.remember(u, entry)
    if check := _query.get():
        check.include(proof)
    return past, ever, revisions, proof


@lru_cache(maxsize=4096)
def _review_schema(kind, fingerprint):
    # Cache only successful validation of exact bytes, never mutable documents.
    return {}


def _read_review(raw, kind):
    fingerprint = sha(raw)
    known = {} if full_verify() else _review_schema(kind, fingerprint)
    if known or history_cache.matches(kind, fingerprint):
        value = json.loads(raw)
    else:
        value = document(raw, kind)
        known["validated"] = True
    history_cache.confirmed(kind, fingerprint)
    return value, fingerprint


def chain(s, cues, q, fingerprint, files, cited=None):
    successors = {}
    items = {i["item_id"]: i for i in q["items"]} if cited else {}
    for r, digest_value in files:
        entries = response_entries(s, cues, q, fingerprint, r)
        # Preserve the exact original target of a cited entry. A correction
        # can break decision carry-over without changing the earlier evidence.
        if cited:
            for key, entry in entries.items():
                token = r["response_id"], key, digest_value
                if token in cited:
                    target = items[entry["item_id"]] if "item_id" in entry else entry
                    cited[token] = q["base"], target, entry
        prev = r.get("supersedes")
        require(
            r["status"] == "submitted" and prev not in successors, "response branch"
        )
        successors[prev] = (dict(response=r, sha256=digest_value), entries)
    last = None
    key = None
    entries = {}
    previous = {}
    while key in successors:
        prior = last
        last, entries = successors.pop(key)
        if prior and "unanswered_ids" in last["response"]:
            answered = {a["item_id"] for a in prior["response"]["answers"]}
            require(
                not answered.intersection(last["response"]["unanswered_ids"]),
                "missing prior answer",
            )
        key = last["response"]["response_id"]
        previous = signatures(entries, key, last["sha256"], previous)
    require(not successors, "broken chain")
    return last, entries, {x["key"]: x for x in previous.values()}


def review_origin(u, rid, current, proof):
    # One private historical snapshot per editing session. This is never
    # the writable snapshot, and returned quotes are detached by collect_notes.
    basis = _review_basis.get() if rid != current else None
    if basis and (u, rid) in basis:
        files, origin, ref, cues = basis[u, rid]
        if unchanged(files):
            # Keep the historical digest active for subsequent in-process
            # reads. Looking up a missing digest never marks it validated.
            validated_snapshot(ref["snapshot_sha256"])
            proof.update(files)
            return origin, ref, cues
        basis.clear()
    files = {}
    origin, raw = load(u, rid, files)
    proof.update(files)
    ref = base(origin, raw)
    if basis is not None and not basis:
        # Do not retain a reference to a public result or a working copy.
        origin = json.loads(raw)
        cues = index(origin)
        basis[u, rid] = (files, origin, ref, cues)
    else:
        cues = index(origin)
    return origin, ref, cues


def collect(u, s, revs, extra=None, notes=None, *, cited=None):
    submitted = set()
    reviews = []
    entries = {}
    add = document(extra, "response") if extra is not None else None
    previous_id = None
    origin_proof = {}
    inspection.report(tr("Checking requests and replies"))
    for directory in sorted((u / "reviews").iterdir()):
        inspection.report(
            tr("Checking reviews · Checked {count}").format(count=len(reviews))
        )
        path = directory / "request.json"
        if not path.is_file():
            continue
        qb = path.read_bytes()
        q, fingerprint = _read_review(qb, "request")
        rid = q["base"]["revision_id"]
        require(
            directory.name == q["request_id"]
            and rid in revs
            and q["identity"] == s["identity"],
            "request origin",
        )
        if previous_id != rid or full_verify():
            origin, ref, cues = review_origin(u, rid, s["revision_id"], origin_proof)
            previous_id = rid
        request_targets(origin, ref, cues, q)
        files = {
            f.stem: f.read_bytes() for f in (directory / "responses").glob("*.json")
        }
        if add and q["request_id"] == add["request_id"]:
            require(add["response_id"] not in files, "duplicate response")
            files[add["response_id"]] = extra
            add = None
        parsed = {}
        for k, raw in files.items():
            parsed[k] = _read_review(raw, "response")
            response_data = parsed[k][0]
            require(
                k not in submitted and response_data["response_id"] == k,
                "response id",
            )
            submitted.add(k)
        head, current, fingerprints = chain(
            origin, cues, q, fingerprint, parsed.values(), cited
        )
        if notes is not None:
            collect_notes(notes, q, origin, head, parsed, cues)
        if head and rid == s["revision_id"]:
            for k, x in current.items():
                entries[head["response"]["response_id"], k] = (head["sha256"], x)
        withdrawn = {}
        for path in (directory / "withdrawn").glob("*.json"):
            w = parse(path.read_bytes())
            require(
                w["request_sha256"] == sha(qb)
                and w["item_id"] == path.stem
                and any(i["item_id"] == path.stem for i in q["items"])
                and w["reason"].strip(),
                "invalid withdrawal",
            )
            withdrawn[path.stem] = w["reason"]
        if head:
            require(
                not any(a["item_id"] in withdrawn for a in head["response"]["answers"]),
                "withdrawn question",
            )
        reviews.append(
            dict(
                fingerprints=fingerprints,
                withdrawn=withdrawn,
                submissions={k: v[1] for k, v in parsed.items()},
                request=q,
                sha256=fingerprint,
                head=head,
            )
        )
    require(unchanged(origin_proof), "review origin changed")
    require(add is None, "unknown request")
    return entries, reviews


def check_history(past, cited):
    earlier = set()
    for p in reversed(past):
        for e in evidence(p):
            token = review_token(e)
            if token is None:
                continue
            original = cited.get(token)
            require(
                original is not None,
                f"missing or modified historical response {token[0]} (entry {token[1]})",
            )
            origin = original[0]
            require(
                origin == p["base"]
                if e["kind"] == "review"
                else origin["revision_id"] in earlier,
                "wrong historical review base",
            )
        earlier.add(p["base"]["revision_id"])


def reassessment(p, reviews):
    allowed = set()
    for row in reviews:
        head = row["head"]
        if not head or row["request"]["base"] == p["base"]:
            continue
        r = head["response"]
        for x in r["answers"] + r["notes"]:
            k = x.get("answer_id", x.get("note_id"))
            allowed.add((f"reassess/{r['response_id']}/{k}", head["sha256"]))
    for issue in p["issues"]:
        for e in issue["evidence"]:
            if e.get("locator", "").startswith("reassess/"):
                require(
                    e["kind"] == "agent"
                    and issue.get("certainty") == "confirmed"
                    and (e["locator"], e.get("sha256")) in allowed,
                    "reassessment requires current evidence",
                )


def initialize(u, info, raw):
    ptr = u / "state/current.txt"
    require(not ptr.exists(), "already initialized")
    s = document(raw, "snapshot")
    require(
        s["identity"] == info["identity"]
        and s["duration_ms"] == info["duration_ms"]
        and not s.get("presentation_approvals")
        and not s["pending"]
        and not s["deferred"],
        "initial identity or tasks",
    )
    empty = dict(s, tracks=[dict(t, cues=[]) for t in s["tracks"]], links=[])
    s["pending"] = pending_rows(impact(empty, s, defaultdict(set), set()))
    validate(s, "snapshot")
    rid = s["revision_id"]
    staged = {}
    stage_file(staged, u / "runs" / rid / "initial.json", encode(s))
    write_revision(u, s, "", staged)
    require(still_verified(u, info), "concurrent edit")
    verify_staged(staged)
    persist(ptr, (rid + "\n").encode())
    return s


@contextmanager
def wait_for_writer(on_busy):
    """Only the background editor opts into bounded lock acquisition."""
    token = _waiting.set(on_busy)
    try:
        yield
    finally:
        _waiting.reset(token)


@contextmanager
def unit_lock(u, *, shared=False):
    flags = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
    with (u / "state/subwork.lock").open("a") as lock:
        notify = _waiting.get()
        deadline = None
        while True:
            try:
                fcntl.flock(lock, flags | fcntl.LOCK_NB)
                break
            except BlockingIOError as exc:
                if notify is None:
                    raise BlockingIOError(
                        exc.errno,
                        tr("Another operation is running. Try again shortly."),
                    ) from exc
                if deadline is None:
                    deadline = time.monotonic() + 3
                    notify()
                left = deadline - time.monotonic()
                if left <= 0:
                    raise BlockingIOError(
                        exc.errno, tr("Busy. Keep the draft and save again.")
                    ) from exc
                time.sleep(min(0.05, left))
        yield


def inventory(u):
    """Include membership, replacements and removals, even without a new revision."""
    state = u / "state"
    reviews = u / "reviews"
    files = {
        state / "current.txt": stamp(state / "current.txt"),
        reviews: stamp(reviews),
    }

    def children(folder):
        if folder.is_dir():
            files[folder] = stamp(folder)
            for path in folder.iterdir():
                if path.name.endswith(".json"):
                    files[path] = stamp(path)

    cursor = state / "agent-checkpoint.json"
    if cursor.exists():
        files[cursor] = stamp(cursor)
    children(state / "commits")
    children(state / "notices")
    children(state / "proposals")
    for folder in reviews.iterdir():
        if folder.is_dir():
            files[folder] = stamp(folder)
            request_file = folder / "request.json"
            if request_file.exists():
                files[request_file] = stamp(request_file)
            children(folder / "responses")
            children(folder / "withdrawn")
    return files


def query_project(op, u, data, reuse):
    check = ReadCheck()
    token = _query.set(check)
    try:
        info = unit(u, recorded=op not in {"open", "handoff"})
        with unit_lock(u, shared=True):
            before = inventory(u)
        if op == "handoff" and data in ("--human-changes", "--brief"):
            check.human_events = {}
            cursor = u / "state/agent-checkpoint.json"
            if cursor in before:
                # A hint for the comparison only. rounds.checkpoint validates it.
                check.since = (
                    parse(cursor.read_bytes()).get("base", {}).get("revision_id")
                )
        with history_cache.document_proofs(u, reuse), snapshot_reads():
            try:
                result = _locked(op, u, info, data)
            except (OSError, ValueError, KeyError):
                # A newer question can refer to a revision outside the old chain.
                # Report that race without hiding corruption in an unchanged unit.
                with unit_lock(u, shared=True):
                    stable(before == inventory(u) and unchanged(check.files))
                raise
            inspection.report(tr("Checking for version and review changes"))
            with unit_lock(u, shared=True):
                stable(before == inventory(u) and unchanged(check.files))
                inspection.complete()
                if check.prefix:
                    cache, entry = check.prefix
                    cache["prefix"] = entry
                    history_cache.remember(u, entry)
            return result
    finally:
        _query.reset(token)


def project(op, path, data=None, *, editor_turn=None):
    u = Path(path).resolve(strict=True)
    reuse = op in {
        "handoff",
        "pending",
        "changes",
        "status",
        "comments",
        "notices",
        "result-changes",
        "review-log",
        "log",
        "compare-commits",
        "series-diff",
    }
    if reuse or op in {"open", "history", "reverse", "tracks", "compare-tracks"}:
        return query_project(op, u, data, reuse)
    info = unit(u, publication=op in {"init", "final"})
    from .turns import writing

    readonly = op in {
        "preview",
        "editor-preview",
        "branch",
        "restore-plan",
        "editor-restore",
        "qa-approve",
        "proposal-plan",
        "editor-plan",
        "proposals",
    }
    batch = data[0] if op == "editor-save" and editor_turn is not None else None
    access = nullcontext() if readonly else writing(u, op, editor_turn, batch)
    with unit_lock(u), access, history_cache.document_proofs(u, False):
        if op == "editor-save":
            # Recheck the editor's prepared base under the writer lock.
            return _save_editor(u, info, *data)
        with snapshot_reads():
            if op == "editor-preview":
                return _locked("preview", u, info, data, editor=True)
            return _locked(
                op,
                u,
                info,
                data,
                editor=op in ("commit", "tag") and editor_turn is not None,
            )


def read_context(u, info, with_notes):
    ptr = u / "state/current.txt"
    inspection.report(tr("Checking current version and cues"))
    current = ptr.read_text("utf8").strip()
    s, raw = load(u, current)
    require(
        s["identity"] == info["identity"] and s["duration_ms"] == info["duration_ms"],
        "media identity",
    )
    past, ever, revs, proof = history(u, s, raw)
    notes = [] if with_notes else None
    cited = {
        token: None
        for patch in past
        for ev in evidence(patch)
        if (token := review_token(ev)) is not None
    }
    entries, reviews = collect(u, s, revs, notes=notes, cited=cited)
    check_history(past, cited)
    original = reviews
    reviews = annotate(reviews, past, lambda rid: load(u, rid)[0])
    return (
        current,
        s,
        raw,
        past,
        ever,
        revs,
        notes,
        entries,
        original,
        cited,
        reviews,
        proof,
    )


def _locked(op, u, info, data, *, editor=False, stage=False, context=None):
    expanded = op == "handoff" and data in ("--context", "--human-changes")
    if op == "init":
        return initialize(u, info, data)
    ctx = context or read_context(u, info, expanded or op in ("open", "comments"))
    (
        current,
        s,
        raw,
        past,
        ever,
        revs,
        notes,
        entries,
        original,
        cited,
        reviews,
        proof,
    ) = ctx
    if op in ("branch", "restore-plan", "editor-restore", "restore-apply"):
        from .commits import Journal
        from .restore_commit import branch, plan

        journal = Journal(u, s, raw, past, reviews)
        if op == "branch":
            return branch(journal, *data, info["path"])
        human = op == "editor-restore"

        def preview(patch):
            return _locked("preview", u, info, encode(patch), editor=human, context=ctx)

        spec = data[0] if op == "restore-apply" else data
        proposal = plan(journal, spec, preview, human)
        if op != "restore-apply":
            return proposal
        require(
            proposal["approval"] == data[1],
            tr("Restore plan changed. Review it again."),
        )
        receipt = _locked("apply", u, info, encode(proposal["patch"]), context=ctx)
        after = Journal(
            u,
            *load(u, receipt["result"]["revision_id"]),
            [proposal["patch"], *past],
            reviews,
        )
        record = after.append(
            "commit",
            dict(
                token=after.token,
                start=journal.head,
                title=spec["title"],
                description=tr("Restore plan {digest}").format(
                    digest=proposal["approval"]
                ),
            ),
            "cli",
        )
        return dict(receipt=receipt, commit=record)
    if op in ("log", "commit", "tag", "compare-commits", "series-diff"):
        from .commits import Journal

        journal = Journal(u, s, raw, past, reviews)
        if op == "log":
            return journal.describe()
        if op == "series-diff":
            for ref in data:
                require(s["identity"] == ref["identity"], "different edition")
                if ref["ref"] != "HEAD":
                    require(
                        journal.resolve(ref["ref"]) == ref["point"],
                        "commit reference changed",
                    )
            return journal.compare_points(data[0]["point"], data[1]["point"], {})
        if op == "compare-commits":
            return journal.compare(*data)
        require(
            unchanged(proof)
            and (u / "state/current.txt").read_text().strip() == current
            and load(u, current)[1] == raw
            and collect(u, s, revs)[1] == original,
            "concurrent edit",
        )
        return journal.append(op, data, "editor" if editor else "cli")
    if op == "result-changes":
        from .result_changes import compare

        return compare(past, lambda rid: load(u, rid)[0], *data, unit=u)
    if op == "qa-approve":
        return quality.build(s, raw, info["qa"], past, data)
    if op in ("offer", "proposals", "proposal-plan", "editor-plan"):
        return offers.Review(u, s, raw, past, revs, reviews, ever).run(op, data)
    if op == "withdraw":
        qid, item, reason = data
        row = next((r for r in reviews if r["request"]["request_id"] == qid), None)
        require(
            row
            and isinstance(reason, str)
            and reason.strip()
            and any(i["item_id"] == item for i in row["request"]["items"]),
            "unknown question or empty reason",
        )
        require(
            not row["head"]
            or item in row["head"]["response"].get("unanswered_ids", []),
            "already answered",
        )
        record = dict(request_sha256=row["sha256"], item_id=item, reason=reason)
        persist(u / "reviews" / qid / "withdrawn" / (item + ".json"), encode(record))
        return record
    if op == "compose":
        from .compose import compose

        return compose(u, s, revs, proof, *data)
    if op == "compare-tracks":
        from .alignment import compare_tracks

        return compare_tracks(s, base(s, raw), *data)
    if op == "tracks":
        ts = tracks(s)
        return dict(
            base=base(s, raw),
            tracks=[registration.describe(ts[k]) for k in catalog.visible(ts, data)],
        )
    if op == "pending":
        return brief.page(s, base(s, raw), past, data, lambda rid: load(u, rid)[0])
    if op in ("handoff", "changes", "acknowledge", "review-log"):
        ref = base(s, raw)
        path, cursor, heads, previous = rounds.checkpoint(u, s, ref, reviews, past)
        if op == "review-log":
            return rounds.review_log(
                past, ref, cursor, len(s["pending"]), len(s["deferred"])
            )
        if op == "acknowledge":
            record = rounds.acknowledge(s, ref, cursor, heads, data)
            persist(path, encode(record), replace=True)
            return record
        if op == "changes":
            return rounds.changes(
                s, ref, past, cursor, data, lambda rid: load(u, rid)[0]
            )
        notices = read_notices(u, s)
        result = dict(
            handoff(s, ref, reviews, past, notices, info["qa"]),
            checkpoint=cursor,
            locks=protection.locks(past),
        )
        if "presentation" in s:
            from .output_review import pending

            waiting = pending(s)
            result["presentation_pending"] = len(waiting)
            result["pending_by_format"] = {
                fmt: sum(k.startswith(fmt + "/") for k in waiting)
                for fmt in ("ass", "srt")
            }
        if data in ("--human-changes", "--brief"):
            manual = rounds.changes(
                s,
                ref,
                past,
                cursor,
                {"--actor": "human", "--since-last-handoff": True},
                lambda rid: load(u, rid)[0],
                human_events=_query.get().human_events,
            )
            if data == "--brief":
                report = brief.summary(result, manual, reviews, previous)
                if (u / "state/proposals").is_dir():
                    items = offers.Review(u, s, raw, past, revs, reviews, ever).run(
                        "proposals", None
                    )
                    if items:
                        report["proposals"] = [
                            {
                                k: v
                                for k, v in row.items()
                                if k not in ("base", "sha256")
                            }
                            for row in items
                        ]
                return report
        if expanded:
            context_data = dict(
                handoff=result,
                status=status(s, reviews, past, info["qa"]),
                comments=resolve_notes(notes, past, reviews),
                notices=notices,
            )
            if data == "--human-changes":
                context_data["changes"] = manual
            return context_data
        return result
    if op == "comments":
        return resolve_notes(notes, past, reviews)
    if op == "open":
        return dict(
            snapshot=s,
            qa_policy=info["qa"],
            locks=protection.locks(past),
            base=base(s, raw),
            path=info["path"],
            reviews=reviews,
            comments=resolve_notes(notes, past, reviews),
        )
    if op == "history":
        return past
    if op in ("status", "final") and isinstance(data, tuple):
        from .profile_io import release

        def verify():
            return (
                still_verified(u, info)
                and collect(u, s, revs)[1] == original
                and load(u, current)[1] == raw
                and unchanged(proof)
                and (u / "state/current.txt").read_text("utf8").strip() == current
            )

        return release(
            op,
            u,
            s,
            base(s, raw),
            reviews,
            past,
            lambda rid: load(u, rid)[0],
            info["qa"],
            data,
            verify,
            cited=cited,
        )
    if op in ("status", "final") and data is not None:
        if (
            "presentation" in s
            and data
            in (
                s["presentation"]["body"],
                s["presentation"]["screen"],
                *s["presentation"].get("extra_screens", []),
            )
            and op == "final"
        ):
            raise ValueError("use profile final")
        report = track_status(
            s, reviews, past, data, lambda rid: load(u, rid)[0], info["qa"], cited=cited
        )
        if op == "status":
            return report
        for key, items in report.items():
            require(not items, "blocked " + key)
        t = tracks(s)[data]
        require(catalog.deliverable(t), "empty or candidate")
        dest = u / "final" / f"{data}-{current}.srt"
        require(not dest.exists(), "final exists")
        content = render(t)
        require(
            sha(content) == t["srt_sha256"],
            tr("Edit the old two-speaker format and save again."),
        )
        require(
            sha(content) == t["srt_sha256"]
            and still_verified(u, info)
            and collect(u, s, revs)[1] == original
            and load(u, current)[1] == raw
            and unchanged(proof)
            and (u / "state/current.txt").read_text("utf8").strip() == current,
            "concurrent edit",
        )
        persist(dest, content)
        return dict(file=str(dest), sha256=t["srt_sha256"])
    if op == "status":
        return status(s, reviews, past, info["qa"])
    if op == "reverse":
        require(past, "no history")
        last = past[0]
        inverse = reverse(s, raw, load(u, last["base"]["revision_id"])[0], last)
        if "registration" in inverse:
            registration.check_history(inverse, past, reviews)
        return inverse
    if op == "notice":
        msg = notice(s, data)
        persist(u / "state/notices" / (msg["notice_id"] + ".json"), encode(msg))
        return msg
    if op == "notices":
        return read_notices(u, s)
    if op == "ask":
        q = request(s, raw, data)
        persist(u / "reviews" / q["request_id"] / "request.json", encode(q))
        return q
    if op in ("submit", "draft", "correct"):
        r = document(data, "response")
        directory = u / "reviews" / r["request_id"]
        require(
            r["identity"] == s["identity"] and (directory / "request.json").is_file(),
            "unknown request or different unit",
        )
        qb = (directory / "request.json").read_bytes()
        q = document(qb, "request")
        if op == "correct":
            require("supersedes" in r, "correction needs predecessor")
        else:
            check_request(s, raw, q)
            response(s, q, qb, r)
        if op == "draft":
            require(r["status"] == "draft", "draft")
            persist(directory / "draft.json", data, replace=True)
        else:
            collect(u, s, revs, data)
            persist(directory / "responses" / (r["response_id"] + ".json"), data)
        return dict(sha256=sha(data))
    require(op in ("preview", "apply", "conflicts"), "unknown project operation")
    p = history_cache.checked_patch(data)
    pid = p["patch_id"]
    folder = patch_dir(u, pid)
    ids = {item["patch_id"] for item in past}
    if pid in ids:
        require(op != "conflicts", "already applied")
        require((folder / "patch.json").read_bytes() == data, "patch collision")
        return document((folder / "receipt.json").read_bytes(), "receipt")
    require(
        p["next_revision_id"] not in revs
        and ("reverts_patch_id" not in p or p["reverts_patch_id"] in ids),
        "revision or revert",
    )
    if "registration" in p:
        registration.check_history(p, past, reviews)
    if spec := offers.record(p):
        expected = offers.Review(u, s, raw, past, revs, reviews, ever).plan(
            spec, editor
        )
        expected.update(patch_id=pid, next_revision_id=p["next_revision_id"])
        require(expected == p, "proposal plan changed")
        offers.check_file(u, p, proof)
    quality.verify(s, raw, info["qa"], past, p)
    reassessment(p, reviews)
    reversal = None
    if archive_reverse(s, p):
        require(
            past and p.get("reverts_patch_id") == past[0]["patch_id"], "reverse parent"
        )
        last = past[0]
        previous, orig_raw = load(u, last["base"]["revision_id"], proof)
        require(sha(orig_raw) == last["base"]["snapshot_sha256"], "reverse origin")
        reversal = last, previous
    out = apply(
        s, raw, p, ever, entries, private_source=op == "apply", reversal=reversal
    )
    questions = protection.validate_change(
        s, out, p, past, lambda rid: load(u, rid)[0], editor, op == "conflicts"
    )
    if op == "conflicts":
        q = request(s, raw, questions)
        persist(u / "reviews" / q["request_id"] / "request.json", encode(q))
        return q
    report = qa(out, info["qa"], [p, *past])
    if op == "preview":
        return dict(snapshot=out, qa=report)
    if stage:
        return out, lambda hook: publish(
            u, info, current, s, raw, revs, original, p, data, out, report, proof, hook
        )
    return publish(
        u, info, current, s, raw, revs, original, p, data, out, report, proof
    )


def publish(
    u, info, current, s, raw, revs, original, p, data, out, report, proof, hook=None
):
    ptr = u / "state/current.txt"
    pid = p["patch_id"]
    folder = patch_dir(u, pid)
    staged = {}
    stage_file(staged, folder / "patch.json", data)
    stop("patch")
    result_raw = write_revision(u, out, pid, staged)
    log = encode(report)
    stage_file(staged, folder / "qa.txt", log)
    stop("qa")
    receipt = dict(
        schema="subwork.receipt.v3",
        identity=info["identity"],
        patch_id=pid,
        patch_sha256=sha(data),
        base=p["base"],
        result=base(out, result_raw),
        qa_sha256=sha(log),
    )
    validate(receipt, "receipt")
    stage_file(staged, folder / "receipt.json", encode(receipt))
    stop("receipt")
    require(
        ptr.read_text("utf8").strip() == current
        and load(u, current)[1] == raw
        and collect(u, s, revs)[1] == original
        and unit(u) == info,
        "concurrent edit",
    )
    verified_files = verify_staged(staged)
    if (cache := _transaction.get()) is not None:
        # Only reuse the validated object when every serialized track still
        # matches its declared hash and all staged bytes have been read back.
        directory = revision(u, out["revision_id"])
        for t in out["tracks"]:
            require(
                staged[directory / "tracks" / (t["track_id"] + ".srt")]
                == t["srt_sha256"],
                "staged SRT hash",
            )
        cache[directory] = (
            {k: v for k, v in verified_files.items() if k.is_relative_to(directory)},
            (out, result_raw),
        )
        result_hash = sha(result_raw)
        validated_snapshot(result_hash)["validated"] = True
        history_cache.confirmed("snapshot", result_hash)
        rounds.confirm_edit(p, receipt["result"], s, out)
    # The read set belongs to this verification, including when cross-call
    # caches are disabled or evicted. Recheck it just before pointer publication.
    require(
        unchanged(proof) and ptr.read_text("utf8").strip() == current, "concurrent edit"
    )
    persist(ptr, (out["revision_id"] + "\n").encode(), replace=True, publication=hook)
    stop("pointer")
    return receipt


def _save_editor(u, info, plan, checkpoint):
    """Preflight all changes under the unit lock and replay only identical writes."""
    context = read_context(u, info, True)
    live = _locked("open", u, info, None, context=context)
    patch = plan["patch"]
    expected = plan["base"]
    current = live["snapshot"]
    publish_patch = None
    if patch:
        require(patch["base"] == expected, tr("Base mismatch"))
        if live["base"] == expected:
            result, publish_patch = _locked(
                "apply",
                u,
                info,
                encode(patch),
                editor=True,
                stage=True,
                context=context,
            )
        else:
            require(
                current["revision_id"] == patch["next_revision_id"]
                and (patch_dir(u, patch["patch_id"]) / "patch.json").read_bytes()
                == encode(patch),
                tr("Base changed. Compare the draft."),
            )
            result = current
    else:
        require(live["base"] == expected, tr("Base changed. Compare the draft."))
        result = current
    by_id = {row["request"]["request_id"]: row for row in live["reviews"]}
    writes = []
    used = {rid for row in live["reviews"] for rid in row["submissions"]}
    for r in plan["replies"]:
        validate(r, "response")
        qid = r["request_id"]
        row = by_id[qid]
        require(
            not any(a["item_id"] in row["withdrawn"] for a in r["answers"]),
            tr("Question withdrawn"),
        )
        rid = r["response_id"]
        if rid in row["submissions"]:
            require(
                row["submissions"][rid] == sha(encode(r))
                and row["head"]["response"]["response_id"] == rid,
                tr("Response fingerprint conflict"),
            )
            continue
        q = row["request"]
        head = row["head"]
        require(
            (head["response"]["response_id"] if head else None) == r.get("supersedes"),
            tr("Another response arrived. Check the review first."),
        )
        origin, _ = load(u, q["base"]["revision_id"])
        response(origin, q, (u / "reviews" / qid / "request.json").read_bytes(), r)
        require(r["status"] == "submitted" and rid not in used, "response id")
        if head:
            require(
                {x["item_id"] for x in head["response"]["answers"]}
                <= {x["item_id"] for x in r["answers"]},
                "missing prior answer",
            )
        used.add(rid)
        writes.append((u / "reviews" / qid / "responses" / (rid + ".json"), encode(r)))
    if plan["comments"]:
        q, r = plan["comments"]
        check_request(
            result, encode(result) if patch else load(u, current["revision_id"])[1], q
        )
        response(result, q, encode(q), r)
        require(q["mode"] == "playback" and r["status"] == "submitted", "comment batch")
        root = u / "reviews" / q["request_id"]
        dest = root / "responses" / (r["response_id"] + ".json")
        require(
            r["response_id"] not in used
            or (dest.is_file() and dest.read_bytes() == encode(r)),
            "comment collision",
        )
        writes.extend([(root / "request.json", encode(q)), (dest, encode(r))])
    for path, raw in writes:
        require(
            not path.exists() or path.read_bytes() == raw,
            tr("Existing response conflict"),
        )

    def remember(path, tmp):
        from .turn_proof import pin

        return pin(u, plan, path, tmp, checkpoint)

    hook = remember if "pins" in plan.get("guard", {}) else None
    checkpoint()
    if publish_patch:
        publish_patch(hook)
    if hook and writes:
        from .turn_proof import prepare_directories

        prepare_directories(u, plan, writes, checkpoint)
    for path, raw in writes:
        persist(path, raw, publication=hook)
        stop("editor-write")
    return _locked("open", u, info, None)

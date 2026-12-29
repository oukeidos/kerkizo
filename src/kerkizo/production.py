"""Production sessions, review preparation and pinned v3 publication."""

import os
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

from . import turns
from .api import core
from .formats import bounds, digest, display_count, encode, parse, require, sha, tracks
from .i18n import tr
from .protection import locks
from .store import StaleRead, load, patch_dir, revision


def intake(unit):
    report = core("handoff", unit, "--brief")
    hand = report["handoff"]
    fresh = {
        (o["response_id"], o["entry"].get("note_id") or o["entry"].get("answer_id"))
        for o in report["opinions"]
    }
    backlog = []
    recheck = []
    for row in hand["comments"] + hand["answers"]:
        if row["recheck"]:
            recheck.append(row)
        elif (row["response_id"], row["entry_id"]) not in fresh:
            backlog.append(row)
    return dict(brief=report, previous=backlog, recheck=recheck)


def context(unit, base, target, pad=1000):
    """Compare a request/note at its submitted base against the current snapshot."""
    u = Path(unit)
    now = core("open", u)
    past = core("history", u)
    then, raw = load(u, base["revision_id"])
    require(sha(raw) == base["snapshot_sha256"] and pad >= 0, "review base")
    split = next((i + 1 for i, p in enumerate(past) if p["base"] == base), 0)
    require(base == now["base"] or split, "unknown base")
    keys = set(target.get("cue_ids", []))
    win = target.get("window")
    lo, hi = (win["start_ms"], win["end_ms"]) if win else (target.get("at_ms", 0),) * 2
    lineage = []

    def collect(s, lock):
        selected = {}
        near = {}
        for tid, t in tracks(s).items():
            if target.get("check_tracks") and tid not in target["check_tracks"]:
                continue
            cues = t["cues"]
            for i, c in enumerate(cues):
                a, b = bounds(c)
                if (
                    c["cue_id"] in keys
                    if target.get("cue_ids")
                    else target.get("category") in ("scope/unit", "scope/track")
                    or a < hi + pad
                    and b > lo - pad
                ):
                    selected.setdefault(tid, []).append(c)
                    near[c["cue_id"]] = [
                        cues[j] for j in (i - 1, i + 1) if 0 <= j < len(cues)
                    ]
        ids = {c["cue_id"] for rows in selected.values() for c in rows}
        related = [
            l for l in s["links"] if ids.intersection(l["source_ids"] + l["target_ids"])
        ]
        peers = {
            key for link in related for key in link["source_ids"] + link["target_ids"]
        } - ids
        return dict(
            targets=selected,
            linked_cues=[
                c for t in s["tracks"] for c in t["cues"] if c["cue_id"] in peers
            ],
            neighbors=near,
            locks={k: v for k, v in lock.items() if k in ids or k in peers},
            links=related,
        )

    before = collect(then, locks(past[split:]))
    family = keys | set(before["neighbors"])
    for p in reversed(past[:split]):
        edges = [
            l for e in p["edits"] for l in e["lineage"] if l["parent_id"] in family
        ]
        family.update(l["child_id"] for l in edges)
        lineage.extend(edges)
    keys.update(family)
    after = collect(now["snapshot"], now["locks"])
    require(core("handoff", u)["base"] == now["base"], "changed during review")
    return dict(
        before=before,
        after=after,
        lineage=lineage,
        changed=[k for k in before if k != "linked_cues" and before[k] != after[k]],
        linked_changed=before["linked_cues"] != after["linked_cues"],
    )


def pending_details(unit, base, *options):
    page = core("pending", unit, "--base", base["revision_id"], "--evidence", *options)
    for row in page["evidence"]:
        c = row["cue"]
        a, b = bounds(c)
        row["metrics"] = dict(
            start_ms=a,
            end_ms=b,
            duration_ms=b - a,
            cps=round(1000 * display_count(c) / (b - a), 2),
        )
    return page


def reason(row, observation):
    require(observation.strip(), "individual review required")
    m = row["metrics"]
    return tr("{observation} · {start}–{end} ms · {speed} chars/s").format(
        observation=observation, start=m["start_ms"], end=m["end_ms"], speed=m["cps"]
    )


def guard(u):
    require(turns.agent_token() and turns.check(u), "begin required")
    b = core("handoff", u, "--brief")["handoff"]
    opened = core("open", u)
    require(opened["base"] == b["base"], "changed")
    return dict(
        base=b["base"],
        checkpoint=b["checkpoint"]["token"],
        locks=opened["locks"],
        policy=opened["qa_policy"],
        responses={
            r["request"]["request_id"]: r["head"] and r["head"]["sha256"]
            for r in opened["reviews"]
        },
    )


def run_path(u, name):
    require(name and Path(name).name == name and name not in (".", ".."), "run id")
    root = u / "runs"
    require(not root.is_symlink() and not (root / name).is_symlink(), "unsafe run")
    return root / name


def fingerprints(u, files):
    result = {}
    for path in files:
        p = (u / path).resolve(strict=True)
        require(p.is_relative_to(u) and not Path(path).is_absolute(), "relative input")
        result[str(path)] = digest(p)
    return result


def prepare(unit, name, patch, inputs=(), *, project_digest=None):
    u = Path(unit).resolve()
    folder = run_path(u, name)
    token = guard(u)
    declared = {
        e["locator"]: e["sha256"]
        for i in patch["issues"]
        for e in i["evidence"]
        if e["kind"] == "agent"
        and e["locator"].startswith("runs/")
        and e["locator"].endswith("/effects.json")
        and "sha256" in e
    }
    files = fingerprints(u, [*inputs, *declared])
    require(declared.items() <= files.items(), "effect changed")
    preview = core("preview", u, patch)
    require(guard(u) == token, "changed during preview")
    folder.mkdir(parents=True)
    status = u / "state/STATUS.md"
    status_sha256 = None
    if status.is_file():
        require(status.resolve().is_relative_to(u), "status path")
        copy = status.read_bytes()
        status_sha256 = sha(copy)
        (folder / "STATUS.md").write_bytes(copy)
    raw = encode(
        dict(
            **({"project_sha256": project_digest} if project_digest else {}),
            guard=token,
            inputs=files,
            status_sha256=status_sha256,
            patch=patch,
            preview=preview,
        )
    )
    (folder / "plan.json").write_bytes(raw)
    return sha(raw)


def publish(unit, name, *, approved_sha256):
    u = Path(unit).resolve()
    current = guard(u)
    folder = run_path(u, name)
    require(not (folder / "plan.json").is_symlink(), "unsafe plan")
    raw = (folder / "plan.json").read_bytes()
    require(sha(raw) == approved_sha256, "approval fingerprint")
    plan = parse(raw)
    p = plan["patch"]
    if plan.get("status_sha256"):
        require(
            digest(folder / "STATUS.md") == plan["status_sha256"], "changed status copy"
        )
    require(plan["inputs"] == fingerprints(u, plan["inputs"]), "input changed")
    r = current["base"]["revision_id"]
    if r != p["next_revision_id"]:
        if "project_sha256" in plan:
            require(
                digest(u.parent.parent / "project.toml") == plan["project_sha256"],
                "project changed",
            )
        require(current == plan["guard"], "stale review")
        require(core("preview", u, p) == plan["preview"], "preview changed")
        if "presentation" in plan["preview"]["snapshot"]:
            from .profile_io import verify_outputs

            verify_outputs(u, plan, name)
        core("apply", u, p)
    # Idempotent recovery after publication: compare the exact immutable receipt.
    dest = patch_dir(u, p["patch_id"])
    a, b = [
        revision(u, k) / "snapshot.json"
        for k in (p["base"]["revision_id"], p["next_revision_id"])
    ]
    receipt = dest / "receipt.json"
    core("receipt", a, p, b, dest / "qa.txt", receipt)
    require(
        parse(b.read_bytes()) == plan["preview"]["snapshot"]
        and parse((dest / "qa.txt").read_bytes()) == plan["preview"]["qa"],
        "publication mismatch",
    )
    hand = _read(lambda: core("handoff", u, "--brief"))
    require(
        hand["handoff"]["base"] == parse(receipt.read_bytes())["result"],
        "newer revision",
    )
    return hand


def reviewed_decision(unit, page, selections):
    """Build a decision only for individually reviewed page entries, without applying."""
    u = Path(unit)
    ref = page["base"]
    hand = core("handoff", u)
    require(hand["base"] == ref and selections, "stale or empty review")
    rows = {
        (r["track_id"], r["cue_id"]): (r, ev)
        for r, ev in zip(page["items"], page["evidence"], strict=True)
    }
    issues, resolutions = [], []
    for i, (key, review) in enumerate(selections.items()):
        item, ev = rows[key]
        require(
            key == (ev["track_id"], ev["cue_id"]) and review["evidence"],
            "review evidence",
        )
        require(review["action"] in ("reviewed", "retire", "omit"), "review action")
        iid = f"selected-{i}"
        issues.append(
            dict(
                issue_id=iid,
                decision="keep",
                certainty="confirmed",
                reason=reason(ev, review["reason"]),
                evidence=review["evidence"],
            )
        )
        resolutions.append(dict(item, issue_id=iid, action=review["action"]))
    return core(
        "decide",
        u / hand["snapshot_file"],
        dict(base=ref, issues=issues, resolutions=resolutions),
    )


def _read(query):
    """Only retry a read. Never replay a write or swallow a changed guard."""
    for attempt in range(3):
        try:
            return query()
        except StaleRead:
            if attempt == 2:
                raise


class Work:
    def __init__(self, u):
        self.unit = u
        self._guard = guard(u)
        self.base = self._guard["base"]
        self.intake = intake(u)
        self.snapshot = core("open", u)["snapshot"]
        self.opinions = self.intake["brief"]["opinions"]
        self.manual_changes = self.intake["brief"]["manual"]["patches"]
        self.project_digest = digest(u.parent.parent / "project.toml")
        self.inputs = {}
        self.check()

    def listening(self, items, **options):
        from .materials import listening

        return listening(self, items, **options)

    def run(self, name):
        from .artifacts import Run

        return Run(self, name)

    def audit(self, track, mapping=None):
        from .production_qa import audit, profile

        self.check()
        return audit(self.snapshot, track, profile(self.unit, track), mapping)

    def pending_review(self, track, mapping=None):
        from .review_support import pending_review

        return pending_review(self, track, mapping)

    def decide(self, track, selections):
        from .review_support import decide

        return decide(self, track, selections)

    def suggest_links(self, track):
        from .review_support import suggest_links

        return suggest_links(self, track)

    def edit(self, track, actions, *, mapping=None):
        from .corrections import edit

        return edit(self, track, actions, mapping=mapping)

    def translation(self, **options):
        from .translation import translation

        return translation(self, **options)

    def correspondence(self, source, display, **options):
        from .correspondence import correspondence

        return correspondence(self.snapshot, source, display, **options)

    def verify_inputs(self, paths):
        self.check()
        actual = fingerprints(self.unit, paths)
        if isinstance(paths, dict):
            require(actual == paths, "input fingerprint")
        self.inputs.update(actual)
        return actual

    def check(self):
        require(
            digest(self.unit.parent.parent / "project.toml") == self.project_digest,
            "project changed",
        )
        require(guard(self.unit) == self._guard, "stale session")
        require(self.inputs == fingerprints(self.unit, self.inputs), "input changed")

    def prepare(self, name, patch, inputs=()):
        self.verify_inputs(inputs)
        require(patch["base"] == self.base, "plan base")
        result = prepare(
            self.unit, name, patch, self.inputs, project_digest=self.project_digest
        )
        self.check()
        return result

    def publish(self, name, *, approved_sha256):
        self.check()
        return publish(self.unit, name, approved_sha256=approved_sha256)


_session_lock = Lock()


@contextmanager
def session(unit):
    """Exclusive process-wide because the existing turn API uses os.environ."""
    require(_session_lock.acquire(False), "nested production session")
    try:
        require(turns.agent_token() is None, "existing turn")
        u = Path(unit).resolve()
        os.environ["KERKIZO_TURN"] = core("begin", u)["token"]
        try:
            yield _read(lambda: Work(u))
        finally:
            try:
                core("finish", u)
            finally:
                del os.environ["KERKIZO_TURN"]
    finally:
        _session_lock.release()

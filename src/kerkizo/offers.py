"""Detached patch proposals. Authorship labels are informational."""

import re
from copy import deepcopy

from . import protection
from .edit import apply, decision, diff
from .formats import base, canonical, index, parse, require, sha, tracks, uid
from .intervals import analyze, changes

PREFIX = "proposal/v1/"


def digest(obj):
    return sha(canonical(obj).encode())


def make(s, raw, p, author):
    require(
        isinstance(author, str)
        and 0 < len(author) <= 120
        and author.strip()
        and author.isprintable(),
        "proposal author",
    )
    require(
        p.get("operation") == "edit"
        and p.get("actor", {}).get("type") == "agent"
        and not any(
            k in p
            for k in ("protection", "registration", "visibility", "reverts_patch_id")
        )
        and "presentation_changes" not in p
        and "presentation_decisions" not in p
        and not p["resolutions"]
        and not p["close"],
        "proposal must be an agent edit",
    )
    out = apply(s, raw, p)
    require(
        all(
            i["decision"] == "change"
            and i["reason"].strip()
            and i["evidence"]
            and all(
                not ev.get("locator", "").startswith(PREFIX + "{")
                for ev in i["evidence"]
            )
            for i in p["issues"]
        ),
        "proposal evidence",
    )
    scope = {e["track_id"] for e in p["edits"]}
    for action, snap in [("add", out), ("remove", s)]:
        ids = {
            key
            for row in p["link_changes"][action]
            for side in ("source_ids", "target_ids")
            for key in row[side]
        }
        if ids:
            scope.update(
                t["track_id"]
                for t in snap["tracks"]
                if any(c["cue_id"] in ids for c in t["cues"])
            )
    require(scope, "proposal scope")
    obj = dict(
        schema="subwork.offer.v1",
        offer_id=p["patch_id"],
        identity=s["identity"],
        base=p["base"],
        author=author,
        scope=sorted(scope),
        patch=p,
    )
    return dict(obj, sha256=digest(obj))


def location(u, oid):
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}", oid), "invalid offer id")
    folder = u / "state/proposals"
    path = folder / (oid + ".json")
    require(not folder.is_symlink() and not path.is_symlink(), "proposal symlink")
    return path


def read(u, oid, proof=None):
    from .store import checked_read

    obj = parse(checked_read(location(u, oid), proof))
    value = obj.pop("sha256")
    require(obj["offer_id"] == oid and digest(obj) == value, "proposal hash")
    return dict(obj, sha256=value)


def record(p):
    matches = [
        ev
        for i in p["issues"]
        for ev in i["evidence"]
        if ev.get("locator", "").startswith(PREFIX + "{")
    ]
    if matches:
        require(len(matches) == 1, "ambiguous proposal")
        spec = parse(matches[0]["locator"][len(PREFIX) :].encode())
        require(
            isinstance(spec, dict) and spec.get("offer_id"), "invalid proposal record"
        )
        return spec


def check_file(u, p, proof):
    if spec := record(p):
        obj = read(u, spec["offer_id"], proof)
        require(
            obj["sha256"] == p["issues"][0]["evidence"][0]["sha256"], "proposal changed"
        )


class Review:
    def __init__(self, u, s, raw, past, revs, reviews, ever):
        self.u, self.s, self.raw, self.past, self.revs, self.ever = (
            u,
            s,
            raw,
            past,
            revs,
            ever,
        )
        self.ref = base(s, raw)
        self.heads = {
            r["sha256"]: [r["head"] and r["head"]["sha256"], r["withdrawn"]]
            for r in reviews
        }
        self.log = {}
        for p in past:
            if spec := record(p):
                self.log.setdefault(spec["offer_id"], []).append(
                    dict(
                        spec, revision_id=p["next_revision_id"], patch_id=p["patch_id"]
                    )
                )

    def origin(self, obj):
        from .store import load

        rid = obj["base"]["revision_id"]
        require(
            rid in self.revs and obj["identity"] == self.s["identity"],
            "foreign proposal",
        )
        before, raw = load(self.u, rid)
        require(
            make(before, raw, obj["patch"], obj["author"]) == obj, "invalid proposal"
        )
        return before, raw

    def summary(self, obj):
        result = {k: obj[k] for k in ("offer_id", "author", "scope", "base", "sha256")}
        log = self.log.get(obj["offer_id"], [])
        result["state"] = log[0]["action"] if log else "new"
        if log:
            result["latest"] = {
                k: log[0][k] for k in ("patch_id", "revision_id", "action")
            }
        if log and log[0].get("remaining"):
            result["state"] = "partial"
        return result

    def detail(self, oid):
        obj = read(self.u, oid)
        before, raw = self.origin(obj)
        events = compare(self, before, raw, obj)
        done = {key for entry in self.log.get(oid, []) for key in entry.get("keys", [])}
        state = self.summary(obj)["state"]
        for e in events:
            e["done"] = e["key"] in done or state in ("accept", "structure")
            if state == "reject" and not e["done"]:
                e["rejected"] = True
        return dict(
            self.summary(obj),
            events=events,
            token=digest([obj["sha256"], self.ref, self.heads]),
            history=self.log.get(oid, []),
            patch=obj["patch"],
            current_base=self.ref,
        )

    def plan(self, spec, editor=False):
        row = self.detail(spec["offer_id"])
        require(row["state"] in ("new", "hold", "partial"), "proposal closed")
        require(spec["token"] == row["token"], "stale proposal review")
        action = spec["action"]
        extra = (
            {"keys"}
            if action == "partial"
            else {"keys", "text", "remaining"}
            if action == "correct"
            else set()
        )
        if action == "correct":
            remaining = sum(not e["done"] for e in row["events"]) > 1
            require(spec.get("remaining", remaining) is remaining, "invalid remainder")
            spec = dict(spec, remaining=remaining)
        require(
            set(spec) == {"offer_id", "token", "action", "reason"} | extra
            and action
            in ("hold", "reject", "partial", "accept", "correct", "structure")
            and spec["reason"].strip(),
            "invalid proposal choice",
        )
        evidence = dict(
            kind="agent", locator=PREFIX + canonical(spec), sha256=row["sha256"]
        )
        if action == "structure":
            require(
                len(row["events"]) == 1 and row["events"][0]["status"] == "structure",
                "structure or links changed",
            )
            p = deepcopy(row["patch"])
            p.update(
                base=self.ref,
                patch_id=uid(),
                next_revision_id=uid(),
                issues=[
                    dict(
                        issue_id="proposal",
                        decision="change",
                        reason=spec["reason"],
                        evidence=[evidence],
                    )
                ],
            )
            for edit in p["edits"]:
                edit["issue_ids"] = ["proposal"]
            if p["link_changes"]["issue_ids"]:
                p["link_changes"]["issue_ids"] = ["proposal"]
            if editor:
                p["actor"] = dict(type="human", source="editor")
            return self.validate(p, editor)
        if action in ("partial", "accept", "correct"):
            events = {e["key"]: e for e in row["events"] if not e["done"]}
            keys = spec.get("keys", list(events))
            require(
                isinstance(keys, list)
                and keys
                and len(keys) == len(set(keys))
                and set(keys) <= events.keys()
                and (action != "partial" or len(keys) < len(events)),
                "invalid proposal keys",
            )
            selected = [events[k] for k in keys]
            target = deepcopy(self.s)
            dest = index(target)
            if action == "correct":
                event = selected[0]
                require(
                    len(selected) == 1
                    and event["field"] == "text"
                    and (
                        event["status"] in ("clean", "conflict")
                        or (editor and event["status"] == "human")
                    ),
                    "protected or missing cue",
                )
                cue = dest[event["cue_id"]]
                values = spec["text"].split("\n")
                require(
                    len(values) == len(cue["lines"]) and all(v.strip() for v in values),
                    "preserve line and speaker structure",
                )
                for line, value in zip(cue["lines"], values):
                    line["text"] = value
                require(cue != event["current"], "unchanged correction")
            else:
                for event in selected:
                    require(
                        event["status"] in ("clean", "same")
                        or (editor and event["status"] in ("conflict", "human")),
                        "proposal conflict",
                    )
                    if event["status"] != "same":
                        protection.transfer(
                            dest[event["cue_id"]], event["after"], event["field"]
                        )
            if target != self.s:
                patch = diff(self.s, self.raw, target, spec["reason"], editor=editor)
                patch["issues"][0]["evidence"] = [evidence]
                return self.validate(patch, editor)
        issue = dict(
            issue_id="proposal",
            decision="keep",
            reason=spec["reason"],
            evidence=[evidence],
        )
        p = decision(self.s, self.raw, dict(base=self.ref, issues=[issue]))
        if editor:
            p["actor"] = dict(type="human", source="editor")
        return p

    def validate(self, p, editor):
        from .store import load

        out = apply(self.s, self.raw, p, self.ever)
        protection.validate_change(
            self.s, out, p, self.past, lambda rid: load(self.u, rid)[0], editor
        )
        require(
            not any(c.unsafe for c in changes(analyze(self.s), analyze(out))),
            "new overlap",
        )
        return p

    def run(self, op, data):
        from .store import persist

        if op == "offer":
            self.origin(data)
            persist(location(self.u, data["offer_id"]), canonical(data).encode())
            return self.summary(data)
        if op == "proposals":
            if data is not None:
                return self.detail(data)
            return [
                self.summary(read(self.u, path.stem))
                for path in sorted((self.u / "state/proposals").glob("*.json"))
            ]
        return self.plan(data, op == "editor-plan")


def compare(review, before, raw, obj):
    from .presentation import resolved
    from .store import load

    p = obj["patch"]
    now = review.s
    then, live = index(before), index(now)
    presentation = now.get("presentation")

    def size_conflict(k, cue):
        sizes = presentation and resolved(presentation, k).get("line_sizes")
        return sizes and (cue is None or len(sizes) != len(cue["lines"]))

    scope = obj["scope"]
    frozen = {t["track_id"] for t in now["tracks"] if t.get("archived")}
    links = p["link_changes"]
    structural = (
        links["add"]
        or links["remove"]
        or any(
            e["lineage"]
            or e["remove"]
            or "order" in e
            or "serialization" in e
            or any(
                c.get("origin") != then.get(c["cue_id"], {}).get("origin")
                for c in e["put"]
            )
            for e in p["edits"]
        )
    )
    if structural:

        def portion(s):
            ts = tracks(s)
            return dict(tracks=[ts[k] for k in scope], links=s["links"])

        old = portion(before)
        cur = portion(now)
        new = portion(apply(before, raw, p))
        if frozen.intersection(scope):
            status = "archived"
        elif cur == new:
            status = "same"
        elif cur["links"] != old["links"]:
            status = "link_conflict"
        elif cur != old:
            status = "lineage_conflict"
        elif any(
            size_conflict(k, None) for e in p["edits"] for k in e["remove"]
        ) or any(size_conflict(c["cue_id"], c) for e in p["edits"] for c in e["put"]):
            status = "line_size_conflict"
        else:
            status = "structure"
        return [
            dict(
                key="structure",
                field="structure",
                scope=scope,
                status=status,
                before=old,
                current=cur,
                after=new,
                diverged=cur != old,
            )
        ]
    target = deepcopy(now)
    dest = index(target)
    events = []
    for edit in p["edits"]:
        tid = edit["track_id"]
        for cue in edit["put"]:
            key = cue["cue_id"]
            prior, cur = then[key], live.get(key)
            for field in sorted(protection.changed(prior, cue)):
                if cur:
                    protection.transfer(dest[key], cue, field)
                events.append(
                    dict(
                        key=key + "/" + field,
                        field=field,
                        cue_id=key,
                        scope=[tid],
                        before=prior,
                        current=cur,
                        after=cue,
                        diverged=field in protection.changed(prior, cur),
                    )
                )
    locks = protection.locks(review.past)
    human = protection.human_conflicts(
        now, target, p, review.past, lambda rid: load(review.u, rid)[0]
    )
    for event in events:
        key, field = event["cue_id"], event["field"]
        if event["scope"][0] in frozen:
            status = "archived"
        elif key not in live:
            status = "missing"
        elif field not in protection.changed(live[key], event["after"]):
            status = "same"
        elif field in locks.get(key, []):
            status = "locked"
        elif field == "text" and size_conflict(key, event["after"]):
            status = "line_size_conflict"
        elif field in human.get(key, []):
            status = "human"
        elif event["diverged"]:
            status = "conflict"
        else:
            status = "clean"
        event["status"] = status
    return events


def overlaps(s):
    """Diagnostic pair identities. Review policy uses full interval changes."""
    return set(analyze(s).pairs)

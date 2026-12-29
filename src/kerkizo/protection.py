"""Project-level field locks and review of changes to human-edited cues."""

from copy import deepcopy

from .edit import actor_of
from .formats import index, require, text
from .i18n import tr


def locks(past):
    active = {}
    for p in reversed(past):
        for rule in p.get("protection", []):
            key = rule["cue_id"]
            if rule["fields"]:
                active[key] = rule["fields"]
            else:
                active.pop(key, None)
    return active


FIELDS = {"text": ("lines", "layout"), "timing": ("display", "speech")}


def changed(a, b):
    if not a or not b:
        return set(FIELDS)
    return {
        f for f, names in FIELDS.items() if any(a.get(k) != b.get(k) for k in names)
    }


def transfer(dst, src, field):
    for name in FIELDS[field]:
        if name in src:
            dst[name] = deepcopy(src[name])
        else:
            dst.pop(name, None)


def check_fields(old, new, active):
    if not active:
        return
    if any("presentation" in fields for fields in active.values()):
        from .output_review import bindings

        a, b = bindings(old), bindings(new)
        for k, fields in active.items():
            if "presentation" in fields:
                require(a.get(k) == b.get(k), tr("Layout locked ") + k)
    before, after = index(old), index(new)
    for key, fields in active.items():
        if key not in before:
            continue
        blocked = changed(before[key], after.get(key)).intersection(fields)
        require(
            not blocked, tr("Locked cue. Unlock it under Cue protection first. ") + key
        )


def human_conflicts(s, out, p, past, read):
    old, new = index(s), index(out)
    todo = {k: changed(v, new.get(k)) for k, v in old.items() if v != new.get(k)}
    # Only the most recent editor of each changed field owns that change.
    found = {}
    for prev in past:
        if not todo:
            break
        if prev.get("operation") == "add_track" and actor_of(prev)["type"] == "human":
            for c in prev["registration"]["cues"]:
                key = c["cue_id"]
                if key in todo:
                    found.setdefault(key, set()).update(todo.pop(key))
        for e in prev["edits"]:
            relevant = [c for c in e["put"] if c["cue_id"] in todo]
            if not relevant:
                continue
            origin = index(read(prev["base"]["revision_id"]))
            for c in relevant:
                key = c["cue_id"]
                fields = todo[key] & changed(origin.get(key), c)
                if fields and actor_of(prev)["type"] == "human":
                    found.setdefault(key, set()).update(fields)
                todo[key] -= fields
                if not todo[key]:
                    del todo[key]
    return found


def validate_change(s, out, p, past, read, editor=False, asking=False):
    active = locks(past)
    if not editor:
        require(
            actor_of(p)["type"] != "human" and "protection" not in p,
            "use editor to change locks or save human edits",
        )
    else:
        require(actor_of(p)["type"] == "human" or "actor" not in p, "editor actor")
        target = index(out)
        relocked = {
            item.get("locator")
            for issue in p["issues"]
            for item in issue["evidence"]
            if item["kind"] == "user" and actor_of(p)["type"] == "human"
        }
        seen = set()
        for rule in p.get("protection", []):
            key = rule["cue_id"]
            require(
                key not in seen
                and (key in target or (key in active and not rule["fields"])),
                "invalid lock target",
            )
            seen.add(key)
            if key in active:
                active[key] = [
                    f
                    for f in active[key]
                    if f in rule["fields"]
                    and f"editor/relock/{f}/{key}" not in relocked
                ]
    check_fields(s, out, active)
    if editor:
        return
    if "presentation_changes" in p:
        from .output_review import bindings

        old, new = bindings(s), bindings(out)
        changed_keys = {k for k in old if old[k] != new.get(k)}
        for prev in past:
            if not changed_keys:
                break
            if "presentation_changes" not in prev:
                continue
            before = bindings(read(prev["base"]["revision_id"]))
            touched = {k for k in changed_keys if old.get(k) != before.get(k)}
            if touched and actor_of(prev)["type"] == "human":
                issue = next(
                    i
                    for i in p["issues"]
                    if i["issue_id"] == p["presentation_changes"]["issue_id"]
                )
                require(
                    issue.get("certainty") == "confirmed"
                    and any(
                        e["kind"] == "review"
                        or e.get("locator") not in (None, "cli", "editor")
                        for e in issue["evidence"]
                    ),
                    tr("Provide evidence for manual layout changes"),
                )
            changed_keys -= touched
    conflicts = human_conflicts(s, out, p, past, read)
    if asking:
        before, after = index(s), index(out)
        require(conflicts, "no manual edit conflict")

        def detail(c):
            if not c:
                return tr("Delete")
            t = c["display"]
            return f"{t['start_ms']}–{t['end_ms']} ms · {text(c)}"

        return [
            dict(
                item_id=f"edit-{i}",
                kind="translation" if "text" in fields else "timing",
                cue_ids=[k],
                window=before[k]["display"],
                prompt=tr("Allow changes to a manually edited cue?"),
                context=tr("Current {current}\nProposed {proposed}").format(
                    current=detail(before[k]), proposed=detail(after.get(k))
                ),
            )
            for i, (k, fields) in enumerate(conflicts.items())
        ]
    issues = {i["issue_id"]: i for i in p["issues"]}
    for edit in p["edits"]:
        affected = set(edit["remove"]) | {c["cue_id"] for c in edit["put"]}
        if not affected.intersection(conflicts):
            continue
        for issue_id in edit["issue_ids"]:
            issue = issues[issue_id]
            require(
                issue.get("certainty") == "confirmed"
                and issue["reason"].strip()
                not in ("", "direct edit", "reverse latest edit")
                and any(
                    ev["kind"] == "review"
                    or (
                        ev["kind"] == "agent"
                        and ev["locator"].strip() not in ("", "cli", "editor")
                    )
                    for ev in issue["evidence"]
                ),
                tr(
                    "Conflicts with a manual edit. Provide verified evidence and a reason. ask UNIT --conflicts PATCH"
                ),
            )

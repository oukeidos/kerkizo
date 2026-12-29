"""Plan a forward patch. Historical approvals, locks and retired IDs never roll back."""

import os
from copy import deepcopy
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from . import document, presentation
from .commit_diff import compare
from .commits import fingerprint, title
from .edit import diff, reverse
from .formats import encode, index, parse, require, sha, tracks
from .i18n import tr
from .store import load


def branch(journal, ref, dest, media):
    path = Path(dest).absolute()
    require(
        path.suffix == ".subwork" and not path.exists(),
        tr("Choose a new .subwork path"),
    )
    point = journal.resolve(ref)
    s = load(journal.u, point["base"]["revision_id"])[0]
    identity = s["identity"]
    doc = dict(
        format="subwork",
        version=2,
        tracks=s["tracks"],
        links=s["links"],
        media=dict(
            path=os.path.relpath(media, path.parent),
            audio=identity["audio_index"],
            sha256=identity["media_sha256"],
        ),
        view={},
        bookmarks=[],
        notes=[],
    )
    if "presentation" in s:
        doc["presentation"] = s["presentation"]
    doc["content_sha256"] = document.content_hash(doc)
    raw = encode(document.validate(doc))
    origin = dict(
        schema="subwork.branch.v1", identity=identity, point=point, initial=sha(raw)
    )
    meta = path.with_suffix(".subwork.origin.json")
    document.replace_file(meta, encode(origin))
    document.replace_file(path, raw)
    return origin


def candidate(j, path):
    path = Path(path)
    require(path.suffix == ".subwork" and path.is_file(), tr("Review copy path"))
    origin = parse(path.with_suffix(".subwork.origin.json").read_bytes())
    require(
        origin["schema"] == "subwork.branch.v1"
        and origin["identity"] == j.s["identity"]
        and origin["point"] == j.head,
        tr("Review base or response changed"),
    )
    doc, digest = document.read(path)
    media = doc["media"]
    require(
        media
        and media["sha256"] == j.s["identity"]["media_sha256"]
        and media["audio"] == j.s["identity"]["audio_index"],
        tr("Review copy video changed"),
    )
    return doc, digest


def select(current, old, fields):
    target = deepcopy(current)
    before, after = index(old), index(target)
    require(type(fields) is dict and fields, tr("Selection is empty"))
    for key, parts in fields.items():
        require(
            key in before
            and key in after
            and type(parts) is list
            and parts
            and set(parts) <= {"text", "display", "speech", "format", "links"},
            tr("Check restore target or property"),
        )
        for part in parts:
            if part == "format":
                p, q = target["presentation"], old["presentation"]
                for attr in ("events", "rules", "evidence"):
                    p[attr].pop(key, None)
                    if key in q[attr]:
                        p[attr][key] = deepcopy(q[attr][key])
                if key in p["events"] and "line_style" in p["events"][key]:
                    p["events"][key] = presentation.resolved(q, key)
            elif part == "links":

                def has(row):
                    return key in row["source_ids"] + row["target_ids"]

                target["links"] = [r for r in target["links"] if not has(r)] + [
                    r for r in old["links"] if has(r)
                ]
            else:
                for attr in ("lines", "layout") if part == "text" else (part,):
                    after[key].pop(attr, None)
                    if attr in before[key]:
                        after[key][attr] = before[key][attr]
    return target


def inverse_later(current, end, start):
    """Only subtract an older commit where the later edits are disjoint."""
    target = deepcopy(current)
    c, e, a = map(index, (target, end, start))
    require(
        e.keys() == a.keys() and list(tracks(start)) == list(tracks(end)),
        tr("Choose the version manually after structural changes"),
    )

    def revert(dst, new, old, key):
        if new.get(key) != old.get(key):
            require(dst.get(key) == new.get(key), tr("Conflicts with later changes"))
            dst.pop(key, None)
            if key in old:
                dst[key] = old[key]

    for tid, t in tracks(start).items():
        other = tracks(end)[tid]
        require(
            [x["cue_id"] for x in t["cues"]] == [x["cue_id"] for x in other["cues"]],
            tr("Check later order changes"),
        )
        for name in ("archived", "serialization"):
            revert(tracks(target)[tid], other, t, name)
    for k in e:
        if a[k] != e[k]:
            require(k in c, tr("Cue deleted later"))
            for key in e[k].keys() | a[k].keys():
                revert(c[k], e[k], a[k], key)
    for key in ("presentation", "links"):
        revert(target, end, start, key)
    return target


def remap(target, current, later, seed):
    # Traverse lineage backwards across all intervening revisions.
    live = index(current)
    rename = {
        k: str(uuid5(NAMESPACE_URL, seed + "/" + k))
        for k in index(target)
        if k not in live
    }
    sources = {k: {k} for k in rename}
    for patch in later:
        for edit in patch["edits"]:
            for edge in edit["lineage"]:
                for keys in sources.values():
                    if edge["parent_id"] in keys:
                        keys.add(edge["child_id"])
    target["lineage"] = {}
    for tid, t in tracks(target).items():
        for cue in t["cues"]:
            k = cue["cue_id"]
            if k in rename:
                cue["cue_id"] = rename[k]
                for parent in sorted(sources[k].intersection(live)):
                    target["lineage"].setdefault(tid, []).append(
                        dict(parent_id=parent, child_id=rename[k])
                    )
    for row in target["links"]:
        for side in ("source_ids", "target_ids"):
            row[side] = [rename.get(k, k) for k in row[side]]
        for span in row.get("spans", []):
            k = span["cue_id"]
            span["cue_id"] = rename.get(k, k)
    if rename and "presentation" in target:
        target["presentation"] = presentation.rename(target["presentation"], rename)


def build(j, spec, editor=False):
    require(
        spec.keys()
        <= {
            "title",
            "source",
            "branch",
            "revert",
            "fields",
            "token",
            "reason",
            "evidence",
        }
        and len({"branch", "source", "revert"} & spec.keys()) == 1
        and spec["token"] == j.token,
        tr("Restore specification or base changed"),
    )
    current = j.s
    raw = load(j.u, current["revision_id"])[1]
    name = title(spec["title"])
    digest = None
    notes = []
    later = []
    if "branch" in spec:
        doc, digest = candidate(j, spec["branch"])
        old = dict(current, tracks=doc["tracks"], links=doc.get("links", []))
        old.pop("presentation", None)
        if "presentation" in doc:
            old["presentation"] = doc["presentation"]
        notes = doc["notes"]
        label = "branch/" + digest
    else:
        if "revert" in spec:
            record = j.records[spec["revert"]]
            point = record["start"]
            require("fields" not in spec, tr("Check commit revert scope"))
        else:
            point = j.resolve(spec["source"])
        i = j.position(point)
        old = load(j.u, j.ids[i])[0]
        later = j.patches[i:]
        if "revert" in spec and record["end"]["base"] != j.head["base"]:
            old = inverse_later(
                current, load(j.u, record["end"]["base"]["revision_id"])[0], old
            )
        label = "restore/" + point["base"]["snapshot_sha256"]
    seed = fingerprint([spec, digest, editor])
    target = select(current, old, spec["fields"]) if "fields" in spec else deepcopy(old)
    last = later[-1] if len(later) == 1 else {}
    if (
        last.get("operation") in ("add_track", "archive_track", "restore_track")
        and "fields" not in spec
    ):
        patch = reverse(current, raw, old, last)
        if editor:
            patch["actor"] = dict(type="human", source="editor")
    else:
        require(
            list(tracks(current)) == list(tracks(target)),
            tr("Review registration and removal per track first"),
        )
        remap(target, current, later, seed)
        if "presentation" in current and "presentation" not in target:
            require(
                last
                and last.get("operation") == "edit"
                and not editor
                and "branch" not in spec,
                tr("Check output removal with reverse on the last edit"),
            )
            patch = reverse(
                current,
                raw,
                old,
                last,
                replacements={
                    k: str(uuid5(NAMESPACE_URL, seed + "/" + k))
                    for k in index(old)
                    if k not in index(current)
                },
            )
        else:
            patch = diff(current, raw, target, name, editor=editor)
            issue = patch["issues"][0]
            issue["evidence"][0].update(locator=label)
            if not editor and ("reason" in spec or "evidence" in spec):
                issue.update(reason=title(spec["reason"]), certainty="confirmed")
                issue["evidence"].append(
                    dict(kind="agent", locator=title(spec["evidence"]))
                )
    for k in ("patch_id", "next_revision_id"):
        patch[k] = str(uuid5(NAMESPACE_URL, seed + "/" + k))
    return patch, digest, notes


def plan(j, spec, preview, editor=False):
    patch, digest, notes = build(j, spec, editor)
    view = preview(patch)
    result = dict(
        schema="subwork.restore-plan.v1",
        spec=spec,
        patch=patch,
        branch_sha256=digest,
        notes=notes,
        qa=view["qa"],
        comparison=compare(j.s, view["snapshot"], [patch]),
    )
    return dict(result, approval=fingerprint(result))

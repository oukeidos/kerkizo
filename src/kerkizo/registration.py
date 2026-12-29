"""Append a track to an existing revision. Registration is not a cue edit."""

from collections import defaultdict
from copy import deepcopy

from .formats import base, index, names, require, tracks, uid, validate
from .impact import impact, pending_rows


def describe(track):
    return {
        **{
            k: track[k]
            for k in (
                "track_id",
                "language",
                "role",
                "source_track_id",
                "srt_sha256",
                "label",
                "content",
                "archived",
            )
            if k in track
        },
        "cues": len(track["cues"]),
    }


def build(identity, ref, track, links, reason, *, editor=False, undo=None):
    kind = "user" if editor else "agent"
    evidence = dict(
        kind="external_srt" if track["cues"] else kind,
        locator=track["track_id"],
        sha256=track["srt_sha256"],
    )
    patch = dict(
        schema="subwork.patch.v3",
        identity=identity,
        base=ref,
        patch_id=uid(),
        next_revision_id=uid(),
        actor=dict(type="human", source="editor")
        if editor
        else dict(type="agent", source="cli"),
        operation="undo_track" if undo else "add_track",
        registration=track,
        issues=[
            dict(
                issue_id="track",
                decision="change",
                reason=reason,
                certainty="confirmed",
                evidence=[evidence],
            )
        ],
        edits=[],
        close=[],
        resolutions=[],
        link_changes=dict(
            add=[] if undo else links,
            remove=links if undo else [],
            issue_ids=["track"] if links else [],
        ),
    )
    if undo:
        patch["reverts_patch_id"] = undo
    return validate(patch, "patch")


def reverse(s, raw, last):
    require(
        last.get("operation") == "add_track",
        "only the latest registration can be undone",
    )
    return build(
        s["identity"],
        base(s, raw),
        last["registration"],
        last["link_changes"]["add"],
        "undo latest registration",
        undo=last["patch_id"],
    )


def check_history(p, past, reviews):
    tid = p["registration"]["track_id"]
    if p["operation"] == "add_track":
        require(
            all(row.get("registration", {}).get("track_id") != tid for row in past),
            "track ID already used",
        )
        return
    require(
        past
        and past[0].get("operation") == "add_track"
        and p.get("reverts_patch_id") == past[0]["patch_id"]
        and past[0]["registration"] == p["registration"]
        and past[0]["link_changes"]["add"] == p["link_changes"]["remove"],
        "only the latest registration can be undone",
    )
    require(
        not any(row["request"]["base"] == p["base"] for row in reviews),
        "review exists on registered revision",
    )


def clone(track, original):
    require(
        not original.get("archived") and original["language"] == track["language"],
        "clone language or archived",
    )
    return dict(
        track,
        cues=[dict(deepcopy(c), cue_id=uid()) for c in original["cues"]],
        serialization=deepcopy(original["serialization"]),
        srt_sha256=original["srt_sha256"],
    )


def visibility(s, ref, tid, action, *, editor=False):
    require(action in ("archive", "restore"), "track action")
    t = tracks(s)[tid]
    p = build(s["identity"], ref, t, [], action + " " + tid, editor=editor)
    del p["registration"]
    return validate(dict(p, operation=action + "_track", visibility=tid), "patch")


def change_visibility(s, p):
    tid = p["visibility"]
    t = tracks(s)[tid]
    archive = p["operation"] == "archive_track"
    require(bool(t.get("archived")) != archive, "already in requested state")
    expected = visibility(
        s,
        p["base"],
        tid,
        "archive" if archive else "restore",
        editor=p["actor"]["type"] == "human",
    )
    require(
        p
        == dict(
            expected, patch_id=p["patch_id"], next_revision_id=p["next_revision_id"]
        ),
        "invalid visibility patch",
    )
    out = deepcopy(s)
    updated = tracks(out)[tid]
    if archive:
        updated["archived"] = True
    else:
        updated.pop("archived")
    return validate(dict(out, revision_id=p["next_revision_id"]), "snapshot")


def transition(s, p, ever):
    if "visibility" in p:
        return change_visibility(s, p)
    track = p["registration"]
    require(not track.get("archived"), "inactive registration")
    tid, src = track["track_id"], track.get("source_track_id")
    old = tracks(s)
    require(
        (
            src in old
            and old[src]["role"] == "transcript"
            and not old[src].get("archived")
        )
        if track["role"] == "translation"
        else src is None,
        "invalid transcript source",
    )
    require(track["language"].strip(), "missing language")
    undo = p["operation"] == "undo_track"
    if "clone_from" in p:
        original = old[p["clone_from"]]
        require(
            not undo
            and not original.get("archived")
            and original["language"] == track["language"]
            and original["serialization"] == track["serialization"]
            and len(original["cues"]) == len(track["cues"])
            and all(
                dict(x, cue_id=y["cue_id"]) == y
                for x, y in zip(original["cues"], track["cues"], strict=True)
            ),
            "invalid clone",
        )
    (issue,) = p["issues"]
    evidence = issue["evidence"]
    require(
        issue["decision"] == "change"
        and issue["reason"].strip()
        and issue.get("certainty") == "confirmed"
        and len(evidence) == 1
        and evidence[0]["kind"] in ("external_srt", "user", "agent")
        and evidence[0]["locator"] == tid
        and evidence[0].get("sha256") == track["srt_sha256"],
        "registration evidence",
    )
    links = p["link_changes"]
    rows = links["remove" if undo else "add"]
    require(
        ("reverts_patch_id" in p) == undo
        and not links["add" if undo else "remove"]
        and links["issue_ids"] == ([issue["issue_id"]] if rows else []),
        "registration operation",
    )
    source = set(names(old[src]["cues"])) if src else set()
    target = set(names(track["cues"]))
    require(
        all(
            source.issuperset(row["source_ids"])
            and target.issuperset(row["target_ids"])
            for row in rows
        ),
        "registration links",
    )
    out = deepcopy(s)
    out["revision_id"] = p["next_revision_id"]
    if undo:
        require(s["tracks"][-1] == track and len(old) > 1, "registration mismatch")
        out["tracks"].pop()
        for row in rows:
            out["links"].remove(row)
        out["pending"] = [r for r in s["pending"] if r["track_id"] != tid]
    else:
        require(tid not in old, "duplicate track")
        require(
            target.isdisjoint(ever) and target.isdisjoint(index(s)),
            "cue ID already used",
        )
        out["tracks"].append(deepcopy(track))
        out["links"].extend(deepcopy(rows))
        if not src:
            return validate(out, "snapshot")
        # Seed only the new pair. Recomputing every track would reopen prior decisions.
        pair = dict(s, tracks=[old[src], track], links=rows, pending=[], deferred=[])
        validate(pair, "snapshot")
        empty = dict(pair, tracks=[dict(t, cues=[]) for t in pair["tracks"]], links=[])
        out["pending"].extend(
            pending_rows(impact(empty, pair, defaultdict(set), set()))
        )
    return validate(out, "snapshot")

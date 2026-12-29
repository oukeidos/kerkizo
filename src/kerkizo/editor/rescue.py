"""A private restart record, independent of the disposable cache."""

import json
import os
from pathlib import Path

from .. import turns
from ..formats import encode, require, sha
from ..i18n import tr
from ..store import persist


def state_dir():
    return (
        Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
        / "subwork/recovery"
    )


def fallback(u):
    folder = state_dir() / sha(os.fsencode(u))
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def journal_path(turn):
    return state_dir() / (sha(encode([str(turn.u), turn.journal])) + ".draft")


def backup(turn, raw):
    path = journal_path(turn)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # One durable replacement before the working copy and before any publication.
    persist(path, sha(raw).encode() + b"\n" + raw, replace=True)


def read(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def valid(raw, journal, identity):
    if raw is None:
        return None
    try:
        data = json.loads(raw)
        plan = data.get("saving")
        if plan is not None and not (
            isinstance(plan, dict)
            and {"base", "patch", "replies", "comments"} <= plan.keys()
            and plan["base"]["revision_id"] == data["base"]["revision_id"]
            and (
                plan["patch"] is None
                or isinstance(plan["patch"]["next_revision_id"], str)
            )
            and ("guard" not in plan or isinstance(plan["guard"]["start"], str))
        ):
            return None
        if (
            data.get("journal") == journal
            and data["base"]["identity"] == identity
            and isinstance(data["state"]["tracks"], list)
            and isinstance(data["notes"], list)
            and isinstance(data["ui"], dict)
        ):
            return data
    except (AttributeError, ValueError, TypeError, KeyError):
        pass
    return None


class RecoveryRequired(ValueError):
    def __init__(self, proof, s, reason, can_restore):
        self.proof, self.can_restore = proof, can_restore
        count = sum(
            len(row["head"]["response"]["answers"]) for row in s.reviews if row["head"]
        )
        super().__init__(
            tr(
                "Recovery pending · {reason}\n{name} · Task {id}\nSaved version {revision_id} · Replies {count} · Comments {count6}\nParts of the interrupted save or later input may be missing. Using the saved version preserves readable drafts as copies without applying unsaved edits."
            ).format(
                reason=reason,
                name=s.unit.name,
                id=s.turn.previous["id"],
                revision_id=s.base["revision_id"],
                count=count,
                count6=len(s.submitted_notes),
            )
        )


def archive(s, raw):
    if raw is not None:
        persist(s.cache / ("conflict-" + sha(raw) + ".json"), raw)


def recover(s, choice):
    """Check the old lease and all evidence again after a modal choice."""
    turn = s.turn
    previous = turn.previous
    raw = read(s.file)
    if not previous:
        require(not choice, turns.stale_message())
        # A previously adopted turn may still have a draft in another cache.
        if raw is not None:
            try:
                data = json.loads(raw)
                if not (
                    data.get("journal") and (data.get("recover") or data.get("saving"))
                ):
                    return
            except (ValueError, AttributeError):
                pass
            archive(s, raw)
            s.file.unlink()
            s.recovery_message = tr("Previous draft preserved as a separate copy.")
        return

    key = previous.get("journal")
    current = turns.basis(turn.u, previous["base"])
    other = previous["cache"] != turn.cache
    saved = read(journal_path(turn)) if key else None
    checksum, _, body = (saved or b"").partition(b"\n")
    intact = checksum == sha(body).encode()
    durable = valid(body, key, s.base["identity"]) if intact else None
    selected = durable or (valid(raw, key, s.base["identity"]) if not other else None)
    source = body if durable else raw
    reason = None
    if other:
        reason = tr("Location differs from the original draft.")
    elif not selected:
        reason = tr("Recovery data is missing or damaged.")
    elif key and (not durable or raw is not None and body != raw):
        reason = tr("Draft and local recovery record differ.")
    elif not key and not (selected.get("saving") or selected.get("recover")):
        reason = tr("Cannot verify unfinished input from the older version.")
    if selected:
        plan = selected.get("saving")
        if (not plan and previous["base"] != current) or (
            plan
            and "guard" in plan
            and (
                previous["base"] not in (current, plan["guard"]["start"])
                or not turns.can_resume(turn.u, plan)
            )
        ):
            reason = tr(
                "Detected version or review changes outside the interrupted save."
            )
            selected = None
        elif s.base != selected["base"] and not (
            plan
            and plan["patch"]
            and plan["patch"]["next_revision_id"] == s.base["revision_id"]
        ):
            reason = tr("Draft base differs from current saved version.")
            selected = None
        elif (
            plan
            and "guard" in plan
            and "pins" not in plan["guard"]
            and previous["base"] != current
        ):
            reason = tr(
                "Check new files from the interrupted older save. Inspect history before recovery."
            )
    proof = sha(
        encode([previous, current, turn.cache, sha(raw or b""), sha(saved or b"")])
    )
    if choice:
        require(
            choice[0] == proof and choice[1] in ("adopt", "restore"),
            turns.stale_message(),
        )
    if reason and not choice:
        raise RecoveryRequired(proof, s, reason, bool(selected))
    adopt = choice and choice[1] == "adopt"
    require(adopt or selected, turns.stale_message())
    if adopt or raw != source:
        archive(s, raw)
    if saved and (adopt or not durable):
        archive(s, body if intact else saved)
    if not adopt and not durable:
        # Protect a restored legacy draft before the first keystroke or retry.
        if not key:
            from .draft import compact

            source = compact(dict(selected, journal=turn.journal))
        backup(turn, source)
    turn.resume(current)
    if adopt:
        s.draft_hash = sha(raw) if raw is not None else None
        s.save()
        s.recovery_message = tr("Using saved version · Remaining data kept as a copy.")
        return
    if source != raw:
        persist(s.file, source, replace=True)
    s.recovery_message = (
        tr("Save resumed. Check replies, comments and pending input.")
        if selected.get("saving")
        else tr("Interrupted edit recovered. Check remaining input.")
    )

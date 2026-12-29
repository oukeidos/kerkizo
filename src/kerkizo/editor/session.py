import fcntl
import hashlib
import json
import os
import tempfile
from copy import copy, deepcopy
from pathlib import Path

from .. import document, inspection
from ..api import core
from ..environment import full_verify
from ..formats import bounds, check_nul, digest, encode, export, text, uid, window
from ..i18n import tr
from ..presentation import adjust_lines
from ..protection import check_fields
from ..store import media_digest, media_info, stamp
from . import local
from .cue_index import Lookup
from .diagnostics import describe as diagnostic
from .draft import pack
from .targets import validate_target


def normalize_newlines(value):
    return value.replace("\r\n", "\n").replace("\r", "\n")


def check_editor_text(state, ui):
    # Older snapshots can legitimately be part of a project's history. Only
    # check text being loaded for editing, never rewrite historical bytes.
    for track in state["tracks"]:
        for number, cue in enumerate(track["cues"], 1):
            for line in cue["lines"]:
                if "\0" in line["text"]:
                    check_nul(text(cue), context=f"{track['track_id']} #{number} · ")
    if pending := ui.get("pending"):
        check_nul(pending[2])


def lines(value):
    check_nul(value)
    parts = normalize_newlines(value).split("\n")
    if not all(s.strip() for s in parts):
        raise ValueError(tr("Blank lines can only be saved in drafts"))
    return [dict(text=s) for s in parts]


def edit_cue(cue, value, dialogue, left, right):
    updated = cue["lines"] if text(cue) == value else lines(value)
    if dialogue and len(updated) != 2:
        raise ValueError(tr("Dialogue requires two lines"))
    if updated is not cue["lines"]:
        for old, new in zip(cue["lines"], updated):
            if "speaker_id" in old:
                new["speaker_id"] = old["speaker_id"]
    return dict(
        cue,
        display=window(left, right),
        lines=updated,
        layout="dialogue" if dialogue else "plain",
    )


def probe(path, audio, expected=None, *, reconnect=False):
    key = stamp(path)
    fingerprint = media_digest(path, key, full=reconnect)
    if expected is not None and fingerprint != expected:
        return None
    duration, streams = media_info(path, key, fingerprint, full=reconnect)
    if not 0 <= audio < streams:
        raise ValueError(tr("Check audio index"))
    return int(duration), fingerprint


def shared_neighbors(rows, key, left, right):
    """Identify neighbors whose touching boundaries this edit would move."""
    i = next((i for i, c in enumerate(rows) if c["cue_id"] == key), None)
    if i is None:
        raise ValueError(tr("No edges to link"))
    start, end = bounds(rows[i])
    result = {}
    for side, pos, moves, endpoint, contact in (
        ("previous", i - 1, left != start, 1, start),
        ("next", i + 1, right != end, 0, end),
    ):
        if not moves:
            continue
        if 0 <= pos < len(rows) and bounds(rows[pos])[endpoint] == contact:
            result[side] = rows[pos]
    return result


def restore_preferences(old, base, ui):
    """Carry view settings across revisions. Keep a copy of any unfinished input."""
    if old["base"]["identity"] != base["identity"]:
        return False
    previous = old["ui"]
    for key in (
        "mail_filter",
        "note_scope_filter",
        "note_state_filter",
        "seen_results",
        "pinned",
        "archived",
        "read_notices",
        "marker_visibility",
        "bookmarks",
        "shared",
        "at",
        "pane",
        "zoom",
        "start",
    ):
        if key in previous:
            ui[key] = previous[key]
    if [t["track_id"] for t in base["tracks"]] == [
        t["track_id"] for t in old["base"]["tracks"]
    ]:
        if "track" in previous:
            ui["track"] = previous["track"]
    state = old["state"].copy()
    state.pop("shared_edges", None)
    for field in ("lineage", "protection_changes"):
        if not state.get(field):
            state.pop(field, None)
    return not (
        state != old["base"]
        or old.get("saving")
        or old["notes"]
        or any(
            previous.get(k)
            for k in ("note", "pending", "answers", "reply_input", "anchor", "followup")
        )
    )


class Session(Lookup):
    def __init__(self, args):
        from ..turns import EditorTurn, check

        self.turn = None
        if args.unit:
            u = Path(args.unit).resolve(strict=True)
            if getattr(args, "desktop", False):
                from ..store import registered

                registered(u)
                try:
                    self.set_cache(str(u))
                    if self.file.exists():
                        with self.file.open("rb"):
                            pass
                except OSError:
                    from .rescue import fallback

                    self.cache = fallback(u)
                    self.file = self.cache / "draft.json"
                self.lease = self.turn = EditorTurn(
                    u,
                    self.cache,
                    confirming=bool(getattr(args, "recovery_choice", None)),
                )
            else:
                check(u, human=True)
        try:
            self._open(args)
        except BaseException:
            if self.turn:
                self.turn.detach()
            raise

    def _open(self, args):
        self._review_basis = {}
        self.unit = args.unit
        self.media = args.media.resolve() if args.media else None
        self.tmp = tempfile.TemporaryDirectory()
        self.undo, self.redo = [], []
        self.audio = args.audio
        self.reviews = []
        self.submitted_notes = []
        self.notices = []
        self.notice_error = ""
        self.path = getattr(args, "document", None)
        self.missing = None
        self.expected = None
        self.doc_version = 0
        self.original = None
        self.ui = {}
        self.saving = None
        self.locks = {}
        self.notes = []
        if self.path:
            doc, self.expected = document.read(self.path)
            self.doc_version = doc["version"]
            info = doc["media"]
            self.limit = document.UNLIMITED
            if info:
                ref = (self.path.parent / info["path"]).resolve()
                self.audio = info["audio"]
                if ref.is_file() and (
                    verified := probe(ref, self.audio, info["sha256"])
                ):
                    self.media = ref
                    self.limit, _ = verified
                else:
                    self.missing = ref
            self.base = dict(
                tracks=doc["tracks"],
                links=doc.get("links", []),
                **(
                    {"presentation": doc["presentation"]}
                    if "presentation" in doc
                    else {}
                ),
                revision_id="local",
                media_sha256=info["sha256"] if info else None,
            )
            self.ui = dict(doc["view"], bookmarks=doc["bookmarks"])
            self.notes = doc["notes"]
            key = str(self.path) + self.expected
        elif self.unit:
            data = core("open", self.unit)
            from ..commits import submissions

            self.commit_start = dict(
                base=data["base"], responses=submissions(data["reviews"])
            )
            self.qa_policy = data["qa_policy"]
            self.media = Path(data["path"])
            self.base = data["snapshot"]
            self.audio = self.base["identity"]["audio_index"]
            self.reviews = data["reviews"]
            self.locks = data["locks"]
            self.submitted_notes = data["comments"]
            self.load_notices()
            self.limit = self.base["duration_ms"]
            key = str(self.unit.resolve())
        else:
            tracks = []
            imported = None
            for i, item in enumerate(args.srt):
                lang, path = item.split("=", 1)
                if Path(path).suffix.lower() == ".ass":
                    from ..ass import read

                    if imported:
                        raise ValueError(tr("Open one ASS file at a time"))
                    imported = read(Path(path).read_bytes(), language=lang)
                    tracks.extend(imported["tracks"])
                else:
                    tracks.append(core("import", path, "t" + str(i), lang, "other"))
            if not imported and len(args.srt) == 1 and not self.media:
                self.original = Path(args.srt[0].split("=", 1)[1]).resolve()
                self.expected = tracks[0]["srt_sha256"]
            if not tracks:
                tracks = [
                    dict(
                        track_id="t0",
                        language=args.lang,
                        role="other",
                        serialization=dict(
                            bom=False, newline="lf", trailing_newlines=1
                        ),
                        cues=[],
                        srt_sha256=hashlib.sha256(b"").hexdigest(),
                    )
                ]
            if self.media:
                self.limit, media_hash = probe(self.media, self.audio)
            else:
                self.limit, media_hash = 9007199254740991, None
            key = json.dumps(
                [
                    media_hash,
                    self.audio,
                    args.srt,
                    [t["srt_sha256"] for t in tracks],
                    args.lang,
                ]
            )
            self.base = dict(
                tracks=tracks, links=[], revision_id="local", media_sha256=media_hash
            )
            if imported:
                self.base.update(presentation=imported["presentation"])
        if not self.path and not self.unit and not self.media and not args.srt:
            key = uid()
        if not self.base["tracks"]:
            raise ValueError(tr("No tracks"))
        check_editor_text(self.base, self.ui)
        if any(
            bounds(c)[1] > self.limit for t in self.base["tracks"] for c in t["cues"]
        ):
            raise ValueError(tr("Cue outside video"))
        self.desktop = getattr(args, "desktop", False)
        if not self.turn:
            self.set_cache(uid() if self.desktop and not self.unit else key)
        restored = getattr(args, "recover", None)
        if restored and self.unit and restored.resolve() != self.file.resolve():
            raise ValueError(tr("Reopen the episode with the original cache."))
        if restored:
            self.cache = restored.parent
            self.file = restored
        if self.desktop:
            inspection.complete()
        if self.desktop and not self.unit:
            self.lease = (self.cache / "active.lock").open("a")
            try:
                fcntl.flock(self.lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                self.lease.close()
                raise ValueError(tr("Work already open")) from None
        self.state = dict(self.base, tracks=list(self.base["tracks"]))
        self.state["lineage"] = {}
        self.saved = None if self.unit else self.saved_signature()
        self.conflict = None
        self.recovery_message = ""
        if self.turn:
            from .rescue import recover

            self._legacy_draft()
            self.turn.ready()
            recover(self, getattr(args, "recovery_choice", None))
        self.draft_hash = digest(self.file) if self.file.exists() else None
        if self.file.exists():
            old = json.loads(self.file.read_bytes())
            try:
                pos = json.loads((self.cache / "position.json").read_bytes())
                if (
                    pos["draft"] == self.draft_hash
                    and type(pos["at"]) is int
                    and 0 <= pos["at"] <= self.limit
                ):
                    old["ui"]["at"] = pos["at"]
            except (OSError, ValueError, KeyError, TypeError):
                pass  # Optional resume hint. The full draft is authoritative.
            if restored:
                context = old["recover"]
                ref = context.get("media")
                self.audio = context["audio"]
                if ref:
                    path = Path(ref)
                    if path.is_file() and (
                        verified := probe(path, self.audio, old["base"]["media_sha256"])
                    ):
                        self.media = path
                        self.limit, _ = verified
                    else:
                        self.missing = path
                self.saved = None
            if not self.unit:
                # Import allocates new IDs. The cache key already includes every input digest.
                self.base = old["base"]
            if self.unit and old.get("saving"):
                plan = old["saving"]
                if old["base"] == self.base or (
                    plan["patch"]
                    and plan["patch"]["next_revision_id"] == self.base["revision_id"]
                ):
                    self.base = old["base"]
                    self.saving = plan
            # Only a clean handoff expires an empty automatic target. Old drafts
            # without provenance may contain an explicit pin, so keep those.
            if (
                self.turn
                and not self.turn.previous
                and not old.get("recover")
                and not old.get("saving")
            ):
                view = old["ui"]
                auto = view.get("auto_anchor")
                if (
                    auto
                    and auto == (view.get("anchor") or {}).get("note_id")
                    and not view.get("note", "").strip()
                ):
                    view.pop("auto_anchor")
                    view.update(anchor=None, note="")
            if old["base"] == self.base:
                check_editor_text(old["state"], old["ui"])
                self.state, self.notes, self.ui = old["state"], old["notes"], old["ui"]
                if self.unit:
                    from .project_save import draft_tracks

                    self.state["tracks"] = draft_tracks(self.base, self.state)
                if self.saving:
                    self.commit()
                if self.unit:
                    from .replies import prune

                    prune(self.ui, self.reviews)
            elif self.unit and restore_preferences(old, self.base, self.ui):
                self.save()
            else:
                self.conflict = self.file.with_name("conflict-" + uid() + ".json")
                self.file.rename(self.conflict)
                self.draft_hash = None

    def _legacy_draft(self):
        """Only access a legacy project draft while holding the editor lease."""
        from ..formats import sha
        from ..store import persist

        old = local.legacy_root() / self.cache.name
        if self.turn.previous:
            # A crash from an older editor must be resumed with its original
            # fingerprint. Switch after the first clean handoff.
            if self.turn.previous["cache"] == sha(os.fsencode(old.resolve())):
                if old.is_dir():
                    self.cache = old
                    self.file = old / "draft.json"
                    self.turn.cache = self.turn.previous["cache"]
            return
        if not self.file.exists() and (old / "draft.json").is_file():
            for path in [
                *old.glob("conflict-*.json"),
                old / "position.json",
                old / "draft.json",
            ]:
                if path.is_file():
                    persist(self.cache / path.name, path.read_bytes())

    def set_cache(self, key):
        self.cache = local.draft_root() / hashlib.sha256(key.encode()).hexdigest()
        self.cache.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.file = self.cache / "draft.json"

    def write(self, path, expected=None):
        self.finish_draft()
        if self.unit:
            raise ValueError(tr("Use project save"))
        if path.suffix.lower() == ".subwork":
            data = document.serialize(self, path)
            if (
                self.doc_version == 1
                and path == self.path
                and json.loads(data)["version"] == 2
            ):
                raise ValueError(tr("Choose a new path for standalone v2"))
        elif path.suffix.lower() == ".srt" and self.simple():
            from ..formats import displayed, import_srt, render, require

            track = self.state["tracks"][0]
            data = render(track)
            # Validate the actual standalone file before replacing the original.
            parsed = import_srt(data, track["track_id"], track["language"], "other")
            require(
                len(track["cues"]) == len(parsed["cues"])
                and all(
                    bounds(a) == bounds(b) and displayed(a) == text(b)
                    for a, b in zip(track["cues"], parsed["cues"])
                ),
                "noncanonical SRT",
            )
        else:
            raise ValueError(tr("Use .subwork for video, notes or multiple tracks"))
        self.expected = document.replace_file(path, data, expected)
        self.doc_version = (
            json.loads(data)["version"] if path.suffix.lower() == ".subwork" else 0
        )
        self.path = path if path.suffix.lower() == ".subwork" else None
        self.original = None if self.path else path
        self.saved = None if self.unit else self.saved_signature()
        if self.desktop:
            self.save()

    def signature(self):
        return (
            self.state["tracks"],
            self.state.get("presentation"),
            self.state["links"],
            self.notes,
            str(self.media or self.missing),
            self.audio,
            self.ui.get("pending"),
            self.note_input(),
            self.ui.get("anchor") if self.note_input() else None,
            self.ui.get("bookmarks", []),
        )

    def saved_signature(self):
        tracks, *other = self.signature()
        # Edits replace tracks. Imports mutate the outer list only.
        return (list(tracks), *deepcopy(other))

    def dirty(self):
        if self.unit:
            return (
                self.state["tracks"] != self.base["tracks"]
                or self.state.get("presentation") != self.base.get("presentation")
                or self.state["links"] != self.base["links"]
                or bool(
                    self.ui.get("pending")
                    or self.notes
                    or self.ui.get("answers")
                    or self.state.get("protection_changes")
                    or self.saving
                )
            )
        return self.saved != self.signature()

    def recovery(self):
        if not self.desktop or not (
            hasattr(self, "_followup") or self.dirty() or self.unfinished()
        ):
            return None
        ref = self.media or self.missing
        return dict(
            media=str(ref) if ref else None,
            audio=self.audio,
            unit=str(self.unit.resolve()) if self.unit else None,
            title=str(self.path or self.original or ref or tr("New work")),
        )

    def note_input(self):
        value = self.ui.get("note", "")
        return value if value.strip() else ""

    def unfinished(self):
        return bool(
            self.unit
            and (
                self.note_input()
                or self.ui.get("reply_input")
                or self.ui.get("followup")
            )
        )

    def release(self):
        self.finish_draft()
        if self.turn and (self.dirty() or self.unfinished()):
            # A failed checkpoint keeps the window.
            self.save()
            self.turn.detach()
        else:
            self.lease.close()

    def outdated(self):
        if self.turn:
            from ..turns import check, verify_base

            try:
                row = check(self.turn.u, self.turn)
                verify_base(self.turn.u, row["base"], self.saving)
                if self.saving:
                    return False
            except (OSError, ValueError):
                return True
        return bool(
            self.unit
            and (self.unit / "state/current.txt").read_text().strip()
            != self.base["revision_id"]
        )

    def preserve(self):
        """Publish a separate, durable copy before replacing the working draft."""
        from ..store import persist

        self.finish_draft()
        raw = pack(self)
        path = self.cache / ("conflict-" + hashlib.sha256(raw).hexdigest() + ".json")
        persist(path, raw)
        self.conflict = path
        return path

    def discard(self, *, explicit=False):
        self.finish_draft()
        if self.saving:
            raise ValueError(tr("Recover the pending save first."))
        if self.unit:
            if self.outdated() and not explicit:
                self.preserve()
                return
            if explicit:
                for k in ("note", "anchor", "reply_input", "followup"):
                    self.ui.pop(k, None)
            self.notes.clear()
            self.ui.pop("answers", None)
            self.ui.pop("answer_heads", None)
            self.state = dict(self.base, tracks=list(self.base["tracks"]))
            self.state["lineage"] = {}
            self.ui["pending"] = None
            self.save()
        elif self.file.exists() and digest(self.file) == self.draft_hash:
            self.file.unlink()
            self.draft_hash = None

    def simple(self):
        return (
            not (
                self.media
                or self.missing
                or self.notes
                or self.note_input()
                or self.ui.get("bookmarks")
                or self.ui.get("pending")
            )
            and not self.state.get("presentation")
            and not self.state.get("links")
            and len(self.state["tracks"]) == 1
        )

    draft_job = None

    def longform(self):
        return sum(len(t["cues"]) for t in self.state["tracks"]) >= 500

    def freeze_draft(self):
        # Session edits replace state. Track import and media replacement can also
        # change the outer track list and media fields, so detach those explicitly.
        frozen = copy(self)
        frozen.draft_job = None
        frozen.state = dict(self.state, tracks=list(self.state["tracks"]))
        if not self.unit:
            frozen.base = dict(self.base)
        frozen.ui = deepcopy(self.ui)
        frozen.notes = deepcopy(self.notes)
        return frozen

    def queue_draft(self, executor):
        self.finish_draft()
        frozen = self.freeze_draft()
        self.draft_job = (frozen, executor.submit(frozen.save))
        return self.draft_job

    def finish_draft(self):
        if self.draft_job is not None:
            worker, future = self.draft_job
            self.draft_job = None
            try:
                future.result()
            finally:
                self.draft_hash = worker.draft_hash
                if hasattr(worker, "_blocks"):
                    self._blocks = worker._blocks
                if getattr(worker, "save_blocked", False):
                    self.conflict = worker.conflict
                    self.save_blocked = True

    def _same_draft(self):
        # Never use a timestamp alone. Re-read after any file identity change.
        try:
            key = stamp(self.file)
            proof = (self.draft_hash, key)
            if not full_verify() and getattr(self, "_position_proof", None) == proof:
                return True
            if digest(self.file) == self.draft_hash and stamp(self.file) == key:
                self._position_proof = proof
                return True
        except FileNotFoundError:
            pass
        return False

    def save_position(self):
        """Only the playhead moved. Bind the sidecar to the existing full draft."""
        self.finish_draft()
        if not self.draft_hash or getattr(self, "save_blocked", False):
            return self.save()
        from ..store import persist

        with (self.cache / "draft.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if self.unit:
                from ..turns import check

                check(self.unit.resolve(), self.turn, human=True)
            if self._same_draft():
                persist(
                    self.cache / "position.json",
                    encode(dict(at=self.ui["at"], draft=self.draft_hash)),
                    replace=True,
                )
                return
        self.save()  # Concurrent writer. Preserve the local copy through normal conflict handling.

    def save(self):
        if getattr(self, "_active_save", None) is not None:
            return self._active_save.checkpoint()
        self.finish_draft()
        self._save_draft()

    def _save_draft(self):
        if getattr(self, "save_blocked", False):
            raise ValueError(tr("Conflict copy ") + str(self.conflict))
        raw = pack(self)
        with tempfile.NamedTemporaryFile(
            dir=self.cache, prefix=".draft-", delete=False
        ) as f:
            temp = Path(f.name)
            try:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
                f.close()
                self._publish_draft(temp, raw)
            finally:
                temp.unlink(missing_ok=True)

    def _publish_draft(self, temp, raw):
        with (self.cache / "draft.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if self.unit:
                from ..turns import check

                check(self.unit.resolve(), self.turn, human=True)
            if (digest(self.file) if self.file.exists() else None) != self.draft_hash:
                conflict = temp.with_name("conflict-" + uid() + ".json")
                temp.rename(conflict)
                self.conflict = conflict
                self.save_blocked = True
                raise ValueError(
                    tr("Draft changed in another window · Copy ") + str(conflict)
                )
            if self.turn:
                from .rescue import backup

                backup(self.turn, raw)
            (self.cache / "position.json").unlink(missing_ok=True)
            temp.replace(self.file)
            self.draft_hash = hashlib.sha256(raw).hexdigest()
            directory = os.open(self.cache, os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)

    def edit(self, t, kind, selection, *args, **kwargs):
        plan = self.prepare_edit(t, kind, selection, *args, **kwargs)
        return self.apply_edit(*plan)

    def prepare_form(self, track, selection, form, *, shared=False, add=False):
        """Use the same timestamp conversion and cue edit for preview and Save."""
        left, right, body, dialogue = form
        kind = "add" if add or not selection else "edit"
        return self.prepare_edit(
            track,
            kind,
            selection,
            body,
            int(left),
            int(right),
            dialogue=dialogue,
            shared=shared,
        )

    def prepare_edit(
        self,
        t,
        kind,
        selection,
        value="",
        l=0,
        r=0,
        cut=0,
        dialogue=False,
        shared=False,
    ):
        if self.state["tracks"][t].get("archived"):
            raise ValueError(tr("Restore archived tracks before editing."))
        if kind == "edit" and not shared and len(selection) == 1:
            original = self.state["tracks"][t]
            rows = original["cues"]
            key = selection[0]
            cached = getattr(self, "_indexes", {}).get(id(rows))
            i = (
                cached.rank.get(key)
                if cached
                else next((i for i, c in enumerate(rows) if c["cue_id"] == key), None)
            )
            if (
                i is not None
                and bounds(rows[i]) == (l, r)
                and not any("spans" in link for link in self.base["links"])
            ):
                cue = rows[i]
                changed = edit_cue(cue, value, dialogue, l, r)
                if changed != cue and "text" in self.active_locks().get(key, ()):
                    raise ValueError(
                        tr("Locked cue. Unlock it under Cue protection first. ") + key
                    )
                values = rows.copy()
                values[i] = changed
                tracks = self.state["tracks"].copy()
                tracks[t] = dict(original, cues=values)
                nxt = dict(self.state, tracks=tracks)
                if p := self.state.get("presentation"):
                    nxt["presentation"] = adjust_lines(p, [(cue, changed)])
                    if nxt["presentation"] is not p:
                        check_fields(self.state, nxt, self.active_locks())
                return nxt, [key]
        # Edits own the changed track, lineage and mutable link metadata.
        nxt = dict(
            self.state,
            tracks=list(self.state["tracks"]),
            lineage=deepcopy(self.state["lineage"]),
        )
        if "protection_changes" in nxt:
            nxt["protection_changes"] = dict(nxt["protection_changes"])
        track = nxt["tracks"][t] = dict(nxt["tracks"][t])
        if kind == "edit" and not shared:
            track["cues"] = [
                dict(c) if c["cue_id"] in selection else c for c in track["cues"]
            ]
        else:
            track["cues"] = [dict(c, display=dict(c["display"])) for c in track["cues"]]
        rows = track["cues"]
        selected = [c for c in rows if c["cue_id"] in selection]
        if kind != "add" and not selected:
            raise ValueError(tr("Choose a cue"))
        c = selected[0] if selected else None
        result = []
        parents = nxt["lineage"].setdefault(track["track_id"], [])
        # Standalone tracks appended after opening have no saved ancestors.
        base_ids = set()
        if kind in ("split", "merge"):
            for original in self.base["tracks"]:
                if original["track_id"] == track["track_id"]:
                    base_ids = {cue["cue_id"] for cue in original["cues"]}
                    break

        def make(left, right, content, old):
            child = dict(
                cue_id=uid(),
                display=window(left, right),
                layout="dialogue" if dialogue else "plain",
                lines=lines(content),
            )
            for x in old:
                k = x["cue_id"]
                sources = {p["parent_id"] for p in parents if p["child_id"] == k}
                if k in base_ids:
                    sources.add(k)
                for src in sorted(sources):
                    pair = dict(parent_id=src, child_id=child["cue_id"])
                    if pair not in parents:
                        parents.append(pair)
            if kind == "split":
                child["layout"] = "plain"
            if (
                kind == "merge"
                and len(
                    {
                        z["speaker_id"]
                        for q in old
                        for z in q["lines"]
                        if "speaker_id" in z
                    }
                )
                == 2
            ):
                child["layout"] = "dialogue"
            if kind in ("merge", "split"):
                original = [z for q in old for z in q["lines"]]
                for line in child["lines"]:
                    matches = {
                        z["speaker_id"]
                        for z in original
                        if "speaker_id" in z and line["text"] in z["text"]
                    }
                    if len(matches) == 1:
                        line["speaker_id"] = matches.pop()
            result.append(child)

        if kind == "speaker_format":
            from ..formats import render

            if len(selected) != len(selection):
                raise ValueError(tr("Selection changed"))
            for cue in selected:
                if (
                    cue["layout"] != "plain"
                    or len(cue["lines"]) != 2
                    or not all(
                        v["text"].startswith("- ") and v["text"][2:].strip()
                        for v in cue["lines"]
                    )
                ):
                    raise ValueError(
                        tr("Choose plain cues with both lines starting with “- ”.")
                    )
                cue.update(
                    layout="dialogue",
                    lines=[dict(v, text=v["text"][2:]) for v in cue["lines"]],
                )
            if render(track) != render(self.state["tracks"][t]):
                raise ValueError(tr("Conversion stopped because output changed"))
        elif kind == "add":
            make(l, r, value, [])
        elif kind == "edit":
            if shared:
                for side, neighbor in shared_neighbors(rows, c["cue_id"], l, r).items():
                    if side == "previous":
                        neighbor["display"]["end_ms"] = l
                    else:
                        neighbor["display"]["start_ms"] = r
            c.update(edit_cue(c, value, dialogue, l, r))
        elif kind == "split":
            left, right = bounds(c)
            if not 0 < cut < len(value) or not left < l < right:
                raise ValueError(tr("Check text cursor and split time"))
            make(left, l, value[:cut].removesuffix("\n"), [c])
            make(l, right, value[cut:].removeprefix("\n"), [c])
            selected = [c]
        elif kind == "merge":
            if len(selected) < 2:
                raise ValueError(tr("Select at least two"))
            if (
                len(
                    {
                        line["speaker_id"]
                        for x in selected
                        for line in x["lines"]
                        if "speaker_id" in line
                    }
                )
                > 2
            ):
                raise ValueError(tr("Reassign speakers"))
            make(
                min(bounds(x)[0] for x in selected),
                max(bounds(x)[1] for x in selected),
                value,
                selected,
            )
        elif kind == "slot":
            if not 0 <= l < len(rows):
                raise ValueError(tr("Move range"))
            same_start = bounds(c)[0] == bounds(rows[l])[0]
            slots = [x["display"] for x in rows]
            rows.remove(c)
            rows.insert(l, c)
            if not same_start:
                for x, d in zip(rows, slots):
                    x["display"] = d
        elif kind in ("up", "down"):
            i = rows.index(c)
            j = i + (-1 if kind == "up" else 1)
            if not 0 <= j < len(rows):
                return nxt, selection
            if bounds(c)[0] != bounds(rows[j])[0]:
                c["display"], rows[j]["display"] = rows[j]["display"], c["display"]
            rows[i], rows[j] = rows[j], rows[i]
        elif kind == "move":
            for x in selected:
                left, right = bounds(x)
                x["display"] = window(left + l, right + l)
        elif kind != "delete":
            raise ValueError(kind)
        if kind in ("delete", "merge", "split"):
            for x in selected:
                rows.remove(x)
        rows.extend(result)
        rows.sort(key=lambda x: bounds(x)[0])
        for x in rows:
            left, right = bounds(x)
            if not 0 <= left < right <= self.limit:
                raise ValueError(tr("Invalid time range"))
            if x["layout"] == "dialogue" and len(x["lines"]) != 2:
                raise ValueError(tr("Dialogue requires two lines"))
        rank = {
            x["cue_id"]: i for tr in nxt["tracks"] for i, x in enumerate(tr["cues"])
        }
        parents[:] = [p for p in parents if p["child_id"] in rank]
        if (
            kind != "edit"
            or any("spans" in link for link in self.base["links"])
            or any(
                a["cue_id"] != b["cue_id"]
                for a, b in zip(rows, self.state["tracks"][t]["cues"])
            )
        ):
            from .links import refresh_links

            refresh_links(self.base, nxt, rank)
        if kind == "speaker_format" and nxt["links"] != self.state["links"]:
            raise ValueError(tr("Partial quote would change. Check links first."))
        keys = [x["cue_id"] for x in result] or [k for k in selection if k in rank]
        if kind in ("edit", "delete", "split", "merge"):
            from ..output_review import adjust

            adjust(
                self.state,
                nxt,
                [
                    dict(parent_id=x["cue_id"], child_id=c["cue_id"])
                    for x in selected
                    for c in result
                ],
            )
        check_fields(self.state, nxt, self.active_locks())
        for key, fields in list(nxt.get("protection_changes", {}).items()):
            if key not in rank and key not in self.locks:
                del nxt["protection_changes"][key]
        return nxt, keys

    def active_locks(self):
        return {**self.locks, **self.state.get("protection_changes", {})}

    def set_lock(self, key, field, enabled):
        from ..formats import index, require

        require(
            self.unit
            and key in index(self.state)
            and field in ("text", "timing", "presentation"),
            tr("Check lock target"),
        )
        nxt = deepcopy(self.state)
        edits = nxt.setdefault("protection_changes", {})
        fields = set(self.active_locks().get(key, []))
        original = set(self.locks.get(key, []))
        if enabled == (field in fields):
            return
        if enabled:
            fields.add(field)
        else:
            fields.remove(field)
        # The draft already checked each mutation against the active locks.
        # Keep explicit authorization only for a changed, reprotected field.
        from ..protection import changed

        proof = nxt.setdefault("relocked", {})
        allowed = set(proof.get(key, []))
        if (
            enabled
            and field in original
            and (
                field == "presentation"
                or field in changed(index(self.base)[key], index(nxt)[key])
            )
        ):
            allowed.add(field)
        allowed &= fields
        if allowed:
            proof[key] = sorted(allowed)
        else:
            proof.pop(key, None)
        if not proof:
            nxt.pop("relocked")
        if fields == original and not allowed:
            edits.pop(key, None)
        else:
            edits[key] = sorted(fields)
        self.apply_edit(nxt, [key])

    def apply_edit(self, nxt, keys, *, persist=True):
        # The editor flushes the new selection and cleared input draft together.
        if nxt != self.state:
            self.undo.append(self.state)
            self.undo = self.undo[-100:]
            self.redo.clear()
            self.state = nxt
            if persist:
                self.save()
        return keys

    def restore(self, forward, *, persist=True):
        stack, other = (self.redo, self.undo) if forward else (self.undo, self.redo)
        if stack:
            other.append(self.state)
            self.state = stack.pop()
            if persist:
                self.save()

    def commit(self):
        self.finish_draft()
        from .project_save import commit

        try:
            return commit(self)
        except Exception:
            if self.unit and self.outdated():
                self.preserve()
            raise

    def load_notices(self):
        from ..notices import read_notices

        try:
            self.notices = read_notices(self.unit, self.base)
            self.notice_error = ""
        except (OSError, ValueError) as exc:
            self.notice_error = tr("Cannot read notices · ") + diagnostic(exc)

    def submit(self, review=None, answers=None):
        from ..store import project

        if not self.unit:
            raise ValueError(tr("Use backup JSON export for standalone notes"))
        if review is None:
            if not self.notes:
                raise ValueError(tr("No notes"))
            for note in self.notes:
                validate_target(note, self.base["tracks"], self.limit)
            if self.state["tracks"] != self.base["tracks"]:
                raise ValueError(tr("Save manual edits first"))
            data = core("open", self.unit)
            if data["snapshot"] != self.base:
                raise ValueError(tr("Base changed"))
            q = project("ask", self.unit, [], editor_turn=self.turn)
            review = dict(
                request=q, sha256=hashlib.sha256(encode(q)).hexdigest(), head=None
            )
        q = review["request"]
        notes = (
            []
            if answers is not None
            else [
                {k: v for k, v in n.items() if k not in ("quotes", "revision")}
                for n in self.notes
            ]
        )
        r = dict(
            schema="subwork.response.v3",
            identity=q["identity"],
            request_id=q["request_id"],
            request_sha256=review["sha256"],
            status="submitted",
            response_id=uid(),
            answers=answers or [],
            notes=notes,
        )
        if review["head"]:
            r["notes"] = deepcopy(review["head"]["response"]["notes"])
            r["supersedes"] = review["head"]["response"]["response_id"]
        project("submit", self.unit, encode(r), editor_turn=self.turn)
        if answers is None:
            self.notes.clear()
        data = core("open", self.unit)
        self.reviews = data["reviews"]
        self.submitted_notes = data["comments"]
        self.save()

    def promote(self, unit, roles, *, transfer=True):
        """Initialize only a verified, empty project, preserving local cue identities."""
        from types import SimpleNamespace

        if self.unit or not self.media or self.ui.get("pending"):
            raise ValueError(
                tr("Original video and an applied standalone copy required")
            )
        info = core("unit", unit)
        identity = info["identity"]
        if (
            identity["media_sha256"] != self.base["media_sha256"]
            or identity["audio_index"] != self.audio
            or info["duration_ms"] != self.limit
        ):
            raise ValueError(
                tr("Standalone video or audio differs from registered edition")
            )
        tracks = deepcopy(self.state["tracks"])
        if len(roles) != len(tracks):
            raise ValueError(tr("Specify each track's role"))
        for t, role in zip(tracks, roles, strict=True):
            name, _, src = role.partition(":")
            t.pop("source_track_id", None)
            t["role"] = name
            if src:
                t["source_track_id"] = src
            t["srt_sha256"] = export(t, Path(self.tmp.name) / (uid() + ".srt"))
        snapshot = dict(
            schema="subwork.snapshot.v3",
            identity=identity,
            revision_id=uid(),
            duration_ms=self.limit,
            tracks=tracks,
            links=deepcopy(self.state["links"]),
            **(
                {"presentation": deepcopy(self.state["presentation"])}
                if "presentation" in self.state
                else {}
            ),
            pending=[],
            deferred=[],
        )
        core("init", unit, snapshot)
        if not transfer:
            return
        target = Session(SimpleNamespace(unit=unit, media=None, audio=0))
        target.notes = deepcopy(self.notes)
        target.ui = deepcopy(self.ui)
        target.save()
        return target

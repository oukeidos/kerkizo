"""Separate a save snapshot from subsequent GTK edits. Only one writer per window."""

from threading import Lock
from weakref import proxy

from ..formats import uid
from ..i18n import tr
from ..store import wait_for_writer
from .replies import head_id


class SaveJob:
    def __init__(self, s, path=None, expected=None):
        self.path, self.expected = path, expected
        w = self.worker = s.freeze_draft()
        w.draft_job = s.draft_job
        w.undo, w.redo = [], []
        self.lock = Lock()
        self.id = uid()
        self.sequence = 0
        self.on_busy = lambda: None
        self.pending = self.latest = None
        self.plan = w.saving
        w._active_save = proxy(self)
        self.state = s.state
        self.base = s.base
        self.notes = {n["note_id"]: n for n in s.notes}
        self.answers = dict(s.ui.get("answers", {}))
        if self.plan:
            # A retry publishes only the pinned batch, not subsequent inputs.
            sent = self.plan["comments"]
            ids = {n["note_id"] for n in sent[1]["notes"]} if sent else set()
            self.notes = {k: v for k, v in self.notes.items() if k in ids}
            self.answers = {
                r["request_id"]: {a["item_id"]: a for a in r["answers"]}
                for r in self.plan["replies"]
            }
        self.old_heads = dict(s.ui.get("answer_heads", {}))
        self.history = (s.undo, s.redo)
        if s.unit:
            s.undo, s.redo = [], []
        # Transfer ownership of a pending draft. Its idle callback checks identity.
        s.draft_job = None

    def follow(self, s, executor):
        """Capture on GTK. The independent writer can run during a long commit."""
        if self.pending is not None and not self.pending.done():
            return None
        self.sequence += 1
        frozen = s.freeze_draft()
        frozen._followup = dict(
            job=self.id, sequence=self.sequence, revision=s.base["revision_id"]
        )
        self.pending = executor.submit(
            self.checkpoint, frozen, s.state is not self.state
        )
        return self.pending

    def checkpoint(self, newer=None, edits=False):
        # Publish the frozen plan and latest local state in ONE atomic draft.
        # Never let a later checkpoint from the worker overwrite a newer edit.
        with self.lock:
            w = self.worker
            w.finish_draft()
            if newer is not None:
                self.latest = (newer, edits)
            plan = w.saving if newer is None and w.saving else self.plan
            if self.latest is None:
                w._save_draft()
            else:
                live, edited = self.latest
                live.saving = (
                    dict(plan, post_edits=edited or bool(plan.get("post_edits")))
                    if plan
                    else None
                )
                live.draft_hash = w.draft_hash
                if getattr(w, "save_blocked", False):
                    raise ValueError(tr("Conflict copy ") + str(w.conflict))
                try:
                    live._save_draft()
                finally:
                    w.draft_hash = live.draft_hash
                    if getattr(live, "save_blocked", False):
                        w.conflict, w.save_blocked = live.conflict, True
            # Original IDs permit idempotent restart even after publication.
            self.plan = plan

    def run(self):
        w = self.worker
        w.save()
        if self.path is not None:
            w.write(self.path, self.expected)
            return True
        with wait_for_writer(self.on_busy):
            return w.commit()

    def merge(self, s, success):
        w = self.worker
        for field in (
            "draft_hash",
            "save_blocked",
            "conflict",
            "saving",
            "_blocks",
            "_encoded_source",
            "_encoded_base",
        ):
            if hasattr(w, field):
                setattr(s, field, getattr(w, field))
        if self.path is not None:
            s.doc_version = w.doc_version
            s.path, s.original, s.expected, s.saved = (
                w.path,
                w.original,
                w.expected,
                w.saved,
            )
            return
        if w.base is self.base:
            s.undo = (self.history[0] + s.undo)[-100:]
            if s.state is self.state and not s.redo:
                s.redo = self.history[1]
        else:
            # During publication only edits preserving IDs are accepted. Their
            # tracks remain local and their undo states share the published base.
            def rebase(state):
                if state is self.state:
                    return w.state
                from .project_save import rebase as rebase_edits

                return rebase_edits(w.state, state)

            s.base = w.base
            s.state = rebase(s.state)
            s.undo = [rebase(x) for x in s.undo]
            s.redo = [rebase(x) for x in s.redo]
        if not success and w.reviews is s.reviews:
            if s.saving and s.state is not self.state:
                s.saving = dict(s.saving, post_edits=True)
            return
        s.reviews, s.locks, s.submitted_notes = w.reviews, w.locks, w.submitted_notes
        s.notes = [n for n in s.notes if n != self.notes.get(n["note_id"])]
        heads = {r["request"]["request_id"]: head_id(r) for r in s.reviews}
        for qid, saved in self.answers.items():
            groups = s.ui.get("answers", {})
            if groups.get(qid) == saved:
                groups.pop(qid, None)
                s.ui.get("answer_heads", {}).pop(qid, None)
            elif qid in groups:
                s.ui["answer_heads"][qid] = heads[qid]
            for key, value in s.ui.get("reply_input", {}).items():
                if key.startswith(qid + "/") and value.get(
                    "head"
                ) == self.old_heads.get(qid):
                    value["head"] = heads[qid]

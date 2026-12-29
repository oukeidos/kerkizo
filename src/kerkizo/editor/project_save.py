"""One Save action. Only recorded answers and registered comments leave the draft."""

from ..edit import decision, diff
from ..formats import base, encode, request, require, sha, tracks, uid
from ..i18n import tr
from ..store import load, project, snapshot_reads
from .targets import validate_target


def reply(q, fingerprint, answers, notes, head=None):
    r = dict(
        schema="subwork.response.v3",
        identity=q["identity"],
        request_id=q["request_id"],
        request_sha256=fingerprint,
        status="submitted",
        response_id=uid(),
        answers=answers,
        notes=notes,
    )
    done = {a["item_id"] for a in answers}
    missing = [i["item_id"] for i in q["items"] if i["item_id"] not in done]
    if missing:
        r["unanswered_ids"] = missing
    if head:
        r["supersedes"] = head["response"]["response_id"]
    return r


def prepare(s):
    origin, raw = load(s.unit, s.base["revision_id"])
    require(origin == s.base, tr("Base changed"))
    if registration := getattr(s, "_track_patch", None):
        require(
            not s.dirty() and registration["base"] == base(origin, raw),
            tr("Registration base or draft changed"),
        )
        return dict(
            base=registration["base"], patch=registration, comments=None, replies=[]
        )
    patch = None
    target = origin
    target_raw = raw
    if (
        s.state.get("presentation") != origin.get("presentation")
        or s.state["tracks"] != origin["tracks"]
        or s.state["links"] != origin["links"]
    ):
        patch = diff(origin, raw, s.state, editor=True)
    if updates := s.state.get("protection_changes"):
        if patch is None:
            patch = decision(
                origin,
                raw,
                dict(
                    base=base(origin, raw),
                    issues=[
                        dict(
                            issue_id="lock",
                            decision="keep",
                            certainty="confirmed",
                            reason=tr("Cue lock changed"),
                            evidence=[dict(kind="user", locator="editor")],
                        )
                    ],
                ),
            )
            patch["actor"] = dict(type="human", source="editor")
        patch["protection"] = [
            dict(cue_id=k, fields=fields) for k, fields in updates.items()
        ]
        for key, fields in s.state.get("relocked", {}).items():
            for field in fields:
                patch["issues"][0]["evidence"].append(
                    dict(kind="user", locator=f"editor/relock/{field}/{key}")
                )
    if patch and s.notes:
        target = project("editor-preview", s.unit, encode(patch))["snapshot"]
        target_raw = encode(target)
    comments = None
    if s.notes:
        for note in s.notes:
            validate_target(note, target["tracks"], s.limit)
        q = request(target, target_raw, [])
        notes = [
            {k: v for k, v in n.items() if k not in ("quotes", "revision")}
            for n in s.notes
        ]
        comments = [q, reply(q, sha(encode(q)), [], notes)]
    replies = []
    groups = s.ui.get("answers", {})
    for row in s.reviews:
        q = row["request"]
        key = q["request_id"]
        if not groups.get(key):
            continue
        head = row["head"]
        require(
            s.ui.get("answer_heads", {}).get(key)
            == (head["response"]["response_id"] if head else None),
            tr("Reply base changed · Check the existing draft."),
        )
        replies.append(
            reply(
                q,
                row["sha256"],
                list(groups[key].values()),
                head["response"]["notes"] if head else [],
                head,
            )
        )
    require(len(groups) == len(replies), tr("Check the review request again."))
    return dict(base=base(origin, raw), patch=patch, comments=comments, replies=replies)


def draft_tracks(base, state):
    """Keep local cue edits, but use the SRT digests of their saved base."""
    published = tracks(base)
    return [
        dict(t, srt_sha256=published[t["track_id"]]["srt_sha256"])
        for t in state["tracks"]
    ]


def rebase(base, state):
    """Carry edits made in the same window while a save was running."""
    base = dict(base)
    if "presentation" in state:
        base["presentation"] = state["presentation"]
    return dict(
        base, tracks=draft_tracks(base, state), links=state["links"], lineage={}
    )


def commit(s):
    with snapshot_reads(s._review_basis):
        return _commit(s)


def _commit(s):
    require(s.unit, tr("Use a standalone work file."))
    plan = s.saving or prepare(s)
    if not (plan["patch"] or plan["comments"] or plan["replies"]):
        s.save()
        return False

    def checkpoint():
        previous = s.saving
        s.saving = plan
        try:
            s.save()
        except Exception:
            s.saving = previous
            raise

    data = project("editor-save", s.unit, (plan, checkpoint), editor_turn=s.turn)
    if plan["patch"]:
        s.base = data["snapshot"]
        # Project edits always replace affected tracks, links and protection.
        if plan.get("post_edits"):
            s.state = rebase(s.base, s.state)
        else:
            s.state = dict(s.base, tracks=list(s.base["tracks"]), lineage={})
        s.undo.clear()
        s.redo.clear()
    s.reviews = data["reviews"]
    s.locks = data["locks"]
    s.submitted_notes = data["comments"]
    if plan["comments"]:
        sent = plan["comments"][1]["notes"]
        s.notes = [
            n
            for n in s.notes
            if {k: v for k, v in n.items() if k not in ("quotes", "revision")}
            not in sent
        ]
    for r in plan["replies"]:
        qid = r["request_id"]
        old = s.ui["answer_heads"].get(qid)
        if s.ui["answers"].get(qid) == {a["item_id"]: a for a in r["answers"]}:
            s.ui["answers"].pop(qid, None)
            s.ui["answer_heads"].pop(qid, None)
        else:
            s.ui["answer_heads"][qid] = r["response_id"]
        for k, input_ in s.ui.get("reply_input", {}).items():
            if k.startswith(qid + "/") and input_["head"] == old:
                input_["head"] = r["response_id"]
    s.saving = None
    s.save()
    return True

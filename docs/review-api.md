# Project and review API

A registered unit identifies a project, unit, edition, media SHA-256 and audio stream. The unit directory contains the input description, immutable revisions, review submissions, and the current revision pointer. The [v3 schema](../schemas/v3.md) describes the exchange documents. The CLI and `kerkizo.api.core` expose the same operations.

## Write turns

The local owner of a unit is `free`, `editor`, `agent` or `recovery`. Multiple clients can read saved data. A desktop window owns the unit from opening through close. A client can reserve several commands with `begin`, pass the returned secret token in `KERKIZO_TURN` and release it with `finish`. A single command on a free unit can acquire a short turn. The [production session](production-api.md) manages its own turn.

```bash
(
  set -eu
  KERKIZO_TURN=$(./kerkizo begin "$UNIT" | .venv/bin/python -c 'import json,sys; print(json.load(sys.stdin)["token"])')
  export KERKIZO_TURN
  trap './kerkizo finish "$UNIT"' EXIT
  ./kerkizo handoff "$UNIT" --brief
)
```

The turn ID is public. The token is private. A turn guards one local unit path against cooperating writers. Other machines, copies and direct filesystem writes can still cause conflicts. The store checks the revision pointer, file identities, bytes and membership of protected data. The owner can release a turn only against the current protected state. Preserve work and inspect the current history if that check fails.

`reclaim` accepts the current ID of an abandoned agent turn after explicit confirmation. It cannot take ownership from a live editor or an interrupted editor save. For `recovery`, reopen the unit in the editor and inspect the saved and pending entries. Some parts of a save may already be visible. [Recovery behavior](editor.md#saving-and-recovery) describes how to resume.

## Reading a consistent revision

`handoff UNIT --brief` returns `handoff`, `manual`, `opinions`, `pending_summary` and, when available, proposals. The base contains a revision ID and snapshot hash. Resolve `snapshot_file` relative to the unit. Use `--context --human-changes` for the full handoff, status, comments, notices and human changes from one consistent read. These results may contain subtitle text and private notes.

`open` includes the snapshot and full reviews. Compare its base with the previous read before combining results. `changes` returns patches in chronological order. Its events can describe several changes to the same cue. `protection` records lock changes. `handoff.locks` lists current locks. A query leaves the checkpoint in place.

`pending` returns up to 50 rows by default and accepts at most 500. Supply the same `--base` and use `next_offset` for each subsequent page. `--evidence` adds the source text and links. Time filters include overlapping intervals with an exclusive upper bound.

### Inspect a saved review

Set `UNIT` to the directory of a registered unit. The example reads edition metadata, changes, original targets, current links and outstanding review items. Run it with the installed Python package.

```python
from pathlib import Path
import os
from kerkizo.api import core
from kerkizo.production import intake, context, pending_details

u = Path(os.environ["UNIT"]).resolve()
work = intake(u)
summary = work["brief"]
head = summary["handoff"]
base = head["base"]
manual = core("changes", u, "--since-last-handoff", "--actor", "human")
for item in summary["opinions"]:
    check = context(u, item["base"], item.get("question", item["entry"]))
    print(check["changed"], check["linked_changed"], check["lineage"])
for queue in ("previous", "recheck"):
    print(queue, work[queue])
page = pending_details(u, base)
```

`acknowledge` advances the checkpoint for a specific revision and response set. Supply the matching `checkpoint.token` when responses exist. An acknowledgement leaves unresolved decisions open. Corrections and new submissions can invalidate the token without changing the subtitle revision.

## Questions, comments and decisions

`ask` creates a request. An empty array allows free comments. A notice provides information without a response requirement. A draft is local to its storage mechanism. A submitted response belongs to a request and a correction cites the previous submission through `supersedes`. Deferred answers, unanswered questions and decisions awaiting review have different meanings. Withdrawal only applies to unanswered questions.

A deferred decision retains the language and output scope of the submission it cites. A correction can introduce a separate review item. Preserve the complete submission chain, including responses cited in later reassessments. If Kerkizo reports a missing or modified historical response, restore the original bytes under `reviews/REQUEST_ID/responses/RESPONSE_ID.json` from a verified copy and rerun `status` before finalizing.

`preview` validates a proposed patch against the project, its evidence and history. `simulate` evaluates the snapshot transformation alone. `apply` records a revision, QA results and a receipt. Retrying identical bytes after an interruption can return the existing receipt. A changed payload with the same ID is rejected. After a concurrent edit or corrected response, read the new base and review heads again.

A manual edit saved through the editor is already in the snapshot. A conflicting replacement needs an explicit reason and evidence. An active field lock blocks the change. A later edit to the reviewed target can reopen a decision. `trace` follows a cue and its descendants. `kerkizo.effects.attach` can bind a decision to specific before/after cue IDs and link changes for display in the comparison view.

## Tracks and proposals

Use `tracks UNIT --all` to include archived tracks. A translation references one transcript. Roles and visibility determine eligibility for output. [Track registration](../schemas/track-registration.md) adds a language without resetting other tracks.

`compare-tracks` groups matches by timing, text and neighboring context. `adopt` prepares a patch for selected fields. Choosing `display` alone retains speech timing. Inspect structural replacements and cross-language transfers carefully. `propose` packages changes against a snapshot. `offer` stores them separately. `proposals` returns the current review token. `proposal-plan` prepares a patch for selected decisions. An applied proposal can change the conflicts and token for the next one. See the [proposal contract](../schemas/offers.md).

## Commits, tags and restoration

`log` returns revisions, records, the current head and a token. Changes to review submissions or tags can also change the token. A commit takes a title, token and optional description, start and end. The default range begins at the previous commit end or `ROOT` and ends at `HEAD`. Tags name immutable points. The editor can group saved edits and submissions on close.

```json
{"title":"Timing pass","description":"Adjusted pauses","token":"TOKEN_FROM_LOG"}
```

A reference can be a full commit ID, `@tag`, `rev:ID`, `ROOT` or `HEAD`. When comparing to a commit, `PARENT` selects its start. A revision reference has no frozen responses. Commits and tags do. A corrected submission can repeat unchanged answers. Comparison options such as `{"track":"en","kind":"timing","pad":1000,"gap":500}` filter changes and control playback intervals in milliseconds. `pair` can compare different tracks. Decisions and responses cover the entire range.

`branch` writes a separate review document and an origin sidecar. `restore-plan` accepts a title and current log token with one restoration source.

| Field | Effect |
|---|---|
| `branch` | Compare a saved branch with its origin. The registered base and responses must still match. Notes are reported separately. |
| `source` | Restore subtitles from a reference. Optional `fields` selects text, display, speech, formatting or links by cue ID. Restoring links affects the whole relation. |
| `revert` | Undo a commit when later edits can be separated safely. Recreated cues receive new IDs. |

Review the comparison, patch and QA before passing the returned `approval` to `restore-apply UNIT SPEC --approve HASH`. Review submissions, decisions, locks and approvals stay in history. If interrupted, check both `history` and `log`. A published patch without its commit can be grouped using the original range. Preserve `state/commits` together with history and reviews.

## Project snapshots

`project-plan` accepts a project directory or a standalone document. A project spec can combine registered references and unit-relative document paths.

```json
{
  "title": "Release candidate",
  "units": {"part1": "@draft", "part2": "HEAD"},
  "documents": {"part2": "exports/review.subwork"}
}
```

Use the plan's `approval` with `project-commit`. An altered `HEAD` invalidates the plan. The project record preserves references to registered history and stores standalone file bytes by digest. It excludes video. A single document takes just a title and uses the unit ID `document`. `project-copy` recalculates relative media paths. Preserve branch sidecars separately. Changes to cue IDs across documents can appear as additions and deletions.

## Media verification

On the first open or handoff Kerkizo reads the video in full. A fast check can reuse the digest when path, device, inode, size, timestamps and samples at the start, middle and end still match. Damage outside the samples could escape detection if metadata is unchanged. Initial registration, explicit reconnection and final output require a full read.

Use `KERKIZO_FULL_VERIFY=1 ./kerkizo handoff "$UNIT" --progress` to bypass cached verification. Any nonempty setting enables this mode. Progress goes to standard error. Normal status and ownership queries can use registered metadata without opening the media. Cached validation results never replace the current checks of review relationships, snapshot references or SRT contents.

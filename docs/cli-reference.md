# Command reference

Run `./kerkizo COMMAND` from the repository root or `kerkizo COMMAND` from an installed environment. Uppercase names represent values. Brackets mark optional arguments. Choose one alternative when the syntax says “or”. `UNIT` is a registered unit directory. Unless otherwise specified, JSON and SRT arguments are UTF-8 file paths. Time values are integer milliseconds.

Non-GUI commands return JSON on standard output and exit with 0 on success. Validation and conflict errors normally return 2 with an error on standard error. For a machine-readable list of commands, arguments and effects use `help --json`. [Storage and recovery](review-api.md) · [Production operations](production-api.md)

Use `kerkizo --ui-lang CODE COMMAND` for one invocation. [Language settings](usage.md#interface-language) also cover `KERKIZO_UI_LANG` for utility modules and scripts. The default is English. For example, `kerkizo --ui-lang ja handoff "$UNIT" --brief --progress` prints progress in Japanese on standard error. Scripts should use exit codes and JSON fields. Human-readable values such as `progress` and `error` can vary by language.

## Discovery and validation

| Command | Result |
|---|---|
| `help [--json]` | Usage strings or a machine-readable command catalog. |
| `capabilities` | Supported document versions, features and commands. Legacy `subwork.*` schema IDs remain valid. |
| `schema [KIND]` | JSON Schema for the full exchange or one of `snapshot`, `request`, `response`, `patch` and `receipt`. |
| `check KIND FILE` | Validate one document and return the SHA-256 of its exact bytes. |
| `review SNAPSHOT REQUEST RESPONSE` | Check a request and response against the snapshot. Returns true on success. |
| `receipt BASE PATCH RESULT QA RECEIPT` | Verify the original five files and their cross-references. |
| `editor [OPTIONS]` | Launch the editor. Run `editor --help` for file, media, project, role and language options. |
| `unit UNIT` | Verify identity, media path, duration, audio selection and effective QA policy. |

## Ownership and inspection

| Command | Result |
|---|---|
| `turn UNIT` | Current owner and public turn ID if occupied. |
| `begin UNIT` | Reserve a free unit. Supply the private result token as `KERKIZO_TURN`. |
| `finish UNIT` | Check the token and saved state, then release the turn. |
| `reclaim UNIT --confirm ID` | Invalidate an abandoned agent turn after confirmation of its current public ID. Editor recovery is separate. |
| `handoff UNIT [--brief or --context [--human-changes]] [--progress]` | Read the base, tracks, review heads, locks and outstanding items. `--brief` includes manual edits, opinions and pending counts. `--context` adds status, comments and notices. `--human-changes` includes human edits. `--progress` emits JSON lines to standard error. Cancellation returns 130. |
| `open UNIT` | Read the snapshot, base, path, reviews, comments, locks and QA policy. |
| `pending UNIT [--base REVISION] [--track TRACK] [--flag FLAG] [--cue ID] [--from-ms N] [--to-ms N] [--offset N] [--limit N] [--evidence]` | Filter outstanding rows by track, reason, cue or time. Page with `next_offset` and the same revision. `--evidence` includes related text and links. |
| `changes UNIT [--since-last-handoff or --since REVISION] [--actor TYPE] [--track TRACK] [--summary]` | Chronological patches and before/after events. Actor types are `human`, `agent` and `unknown`. |
| `history UNIT` | Read patches in reverse chronological order. |
| `trace UNIT CUE` | Follow an ID and its descendants through changes and evidence. |
| `status UNIT [--track TRACK or --profile ID --format FORMAT]` | Report warnings, pending, deferred, unprocessed and ineligible items. Profile status adds format-specific checks. |
| `comments UNIT` | Read stored comments, corrections and decisions. |
| `notices UNIT` | Read notices, newest first. |
| `acknowledge UNIT --through REVISION [--token TOKEN] [--name NAME]` | Save a checkpoint for the given revision and reviewed response set. Responses require a matching token. |

## Tracks and comparison

| Command | Result |
|---|---|
| `import FILE ID LANG ROLE [SOURCE]` | Parse SRT into a track. Supply the transcript ID as SOURCE for a translation. |
| `start UNIT TRACK_JSON...` | Initialize a new unit with tracks in the supplied order. |
| `init UNIT SNAPSHOT` | Initialize a new unit from a complete snapshot. |
| `tracks UNIT [--all]` | List active tracks and the base. Include archived tracks with `--all`. |
| `add-track UNIT (TRACK_JSON or --id ID --language LANG --role ROLE [--source ID] [--srt FILE or --clone TRACK] [--label NAME] [--content KIND]) [--links JSON] [--base REVISION] [--reason TEXT] [--preview]` | Register a new track or preview its patch. A translation requires a source transcript. See [registration](../schemas/track-registration.md). |
| `track-state UNIT ID archive or restore [--base REVISION] [--preview]` | Archive or restore a track, or return a proposed patch with `--preview`. |
| `compare SNAPSHOT TRACK SRT` | Compare an SRT with a saved track. Reports byte equality, unchanged cues, formatting differences and unresolved or old candidates. |
| `compare-tracks UNIT LEFT RIGHT [--base REVISION] [--kind KIND] [--from-ms N] [--to-ms N] [--offset N] [--limit N]` | Group differences by `text`, `timing`, `speaker`, `breaks`, `format`, `structure`, `ambiguous` or `unmatched`. Use `all` to include matches. |
| `adopt UNIT SPEC` | Prepare and preview a patch for selected fields and paired cue IDs. Use `apply` to persist it. |

## Requests and responses

| Command | Result |
|---|---|
| `request SNAPSHOT [ITEMS_JSON]` | Build a request document without registering it. |
| `ask UNIT ITEMS` | Register an array of questions. An empty array invites comments. Use `--conflicts PATCH` instead of ITEMS to ask about conflicting edits. |
| `withdraw UNIT REQUEST ITEM REASON` | Withdraw one unanswered item with a reason. |
| `notice UNIT MESSAGE_JSON` | Register a title, body and optional time window. |
| `draft UNIT RESPONSE` | Replace a CLI response draft and return its digest. The editor has separate recovery storage. |
| `submit UNIT RESPONSE` | Register a response for the current base and return its digest. |
| `correct UNIT RESPONSE` | Submit a new response ID citing the previous submission in `supersedes`. |

## Patches and proposals

| Command | Result |
|---|---|
| `diff SNAPSHOT TARGET` | Create a draft patch from a base snapshot and edited copy. |
| `decide SNAPSHOT DECISIONS` | Construct a decision patch from `base`, `issues` and optional `resolutions` and `close`. |
| `reverse UNIT` | Prepare a reverse patch for the latest subtitle change. Locks and manual conflicts still apply. |
| `simulate SNAPSHOT PATCH` | Compute a candidate snapshot in isolation. |
| `preview UNIT PATCH` | Validate against current project history and evidence. Return the projected snapshot and QA, or a receipt for an identical applied patch. |
| `apply UNIT PATCH` | Save a revision and QA results and return a receipt. |
| `qa-approve UNIT SPEC` | Prepare a decision patch for one review warning with its rationale, evidence, cue fingerprint and policy. |
| `propose SNAPSHOT PATCH AUTHOR` | Package a patch and its original base as a proposal. |
| `offer UNIT FILE` | Store an incoming proposal for later review. |
| `proposals UNIT [ID]` | List proposals or return details and a review token for one ID. |
| `proposal-plan UNIT SPEC` | Convert selected proposal decisions into a v3 patch. |
| `produce UNIT SPEC` | Run one [production operation](production-api.md) in a managed session. |

## Revisions and commits

| Command | Result |
|---|---|
| `log UNIT` | Return the head, log token, revisions and newest records first. |
| `commit UNIT SPEC` | Add a named range with `token`, `title` and optional `description`, `start` and `end`. |
| `tag UNIT SPEC` | Add an immutable tag with `token`, `title` and optional `end`. |
| `compare-commits UNIT FROM TO [OPTIONS]` | Read net changes, decisions, submissions and playback intervals between two references. |
| `branch UNIT REF NEW_FILE` | Create an independent review document and its `.origin.json` sidecar. |
| `restore-plan UNIT SPEC` | Preview a selective restore, revert or branch adoption and return an approval digest. |
| `restore-apply UNIT SPEC --approve HASH` | Recheck the approved plan and record the patch and commit. |
| `project-log PROJECT` | List commits for a project directory or standalone document. |
| `project-plan PROJECT SPEC` | Pin selected units and documents and return the proposed record and approval digest. |
| `project-commit PROJECT SPEC --approve HASH` | Record one approved project commit. |
| `project-diff PROJECT FROM TO [UNIT_ID]` | Compare project commits by unit. Supply a unit ID for detailed changes and playback ranges. |
| `project-copy PROJECT ID UNIT_ID NEW_FILE` | Copy a preserved standalone document to a new path. |

## Rendering and output

| Command | Result |
|---|---|
| `inspect-ass FILE [INPUT TRACK]` | Inspect styles, events, unsupported features and file digest. Optional input and track arguments add candidates based on timing, text, context and links. |
| `export-profile INPUT PROFILE FORMAT DEST` | Write a preview in `ass` or `srt` format with row mapping and loss reports. Use `original` for an embedded source ASS. |
| `render TRACK_JSON NEW_FILE` | Write a track JSON document to a new SRT and return the digest. |
| `export SNAPSHOT TRACK NEW_FILE` | Write one track from a snapshot to a new SRT. |
| `final UNIT TRACK or --profile ID --format FORMAT` | Validate and finalize a track as SRT or a profile as ASS or SRT. Profile outputs include a manifest. |
| `compose UNIT MANIFEST NEW_FILE` | Write a new SRT combining finalized tracks pinned by revision and digest. |

## Quality policy and warning approval

The optional `[qa]` table in `project.toml` overrides the following defaults.

```toml
[qa]
min_ms = 1
short_ms = 500
speed_cps = 20
```

All three values are positive integers and `min_ms` cannot exceed `short_ms`. Speed includes spaces and displayed speaker prefixes and excludes line breaks. Overlaps and minimum duration errors require corrections. Short and fast cues can be reviewed individually. A warning spec uses the current base and the actual cue ID.

```json
{
  "base": {"revision_id": "REVISION", "snapshot_sha256": "DIGEST"},
  "track": "en",
  "cue_id": "CUE",
  "warning": "short",
  "reason": "Brief exclamation",
  "evidence": "Checked the sound and the cut at the end of the shot."
}
```

`qa-approve` returns a patch. Preview it before applying. A change to the cue text, timing or effective policy requires another review. Ordinary approval does not clear format-specific warnings, unrelated pending decisions or integrity errors.

## Handling errors

- For registration or digest errors, check the registered edition, stream and original bytes. `KERKIZO_FULL_VERIFY=1` forces full verification.
- On a stale base, replaced response or concurrent edit, reread the handoff and snapshot. For lock contention, wait for the active save to finish and retry the read.
- For a blocked output, inspect `status` with the same track or profile. Preserve existing files. Use a fresh destination for previews.
- Standalone output commands can use new paths outside units. Within a unit, `render` and `export` support new files under `runs` or `exports` with write access. `compose` uses `exports` for in-unit output.

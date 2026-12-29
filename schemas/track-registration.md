# Adding a track to a v3 unit

`start` or `init` can initialize a unit with just a transcript. Subsequent registrations append one track per patch. Existing order, language, roles and source dependencies survive registration. See [track identity and visibility](track-model.md).

## Patch contract

Only `add_track` and `undo_track` operations in `subwork.patch.v3` accept a `registration` containing a complete track. Older readers reject these fields. Upgrade all writers before using the extension and retain any history containing it.

- Pin the unit and media identity, revision ID and exact snapshot digest. Record a reason and source evidence. The editor records `human/editor` and the CLI records `agent/cli`.
- Keep `edits`, `resolutions` and `close` empty. Exclude protection changes. Check track and cue IDs against the entire history, including retired IDs. Only a translation names an active source transcript.
- Use the empty SRT digest for an empty track. Keep the original bytes of an imported SRT and require exact reproduction. `link_changes.add` contains only explicit source and new translation IDs. Matching array positions give no evidence of correspondence.
- Calculate pending items for the new translation as on initial registration. Preserve other decisions, deferrals, questions, responses, comments, user edits, protections, existing outputs and the checkpoint.

## Cancellation and retry

Canceling before publication writes no revision. `reverse` can generate `undo_track` only for the latest registration when its revision has no new review request. The complete track, added links and `reverts_patch_id` must match. The next revision removes that track, its pending items and its links. Previous revisions, receipts and used IDs remain reserved. Undoing the undo and permanently deleting arbitrary tracks are unsupported.

Registration uses the common write lock, byte checks, duplicate detection and final pointer replacement. Until the pointer switches, the earlier revision remains current. Retry an interrupted registration with the same verified patch bytes. After a pointer switch check the current head and history before retrying.

## Output scope

Integrity checks cover the entire unit. Each translation owns its pending items. Warnings and review blocks apply to the relevant tracks, and ambiguous scope applies to the whole unit. Recompute the impact of source edits separately for each translation. Final output uses a fresh revision-specific path. A read or registration leaves the handoff checkpoint unchanged.

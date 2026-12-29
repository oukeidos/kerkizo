# Independent edit proposals v1

`propose SNAPSHOT PATCH AUTHOR` verifies the exact base bytes and a v3 agent edit patch produced by `diff`. The resulting `subwork.offer.v1` contains the patch ID as `offer_id`, the unit and media `identity`, the pinned `base`, sorted affected track IDs in `scope`, and the original `patch`. `author` is a display string. Compute `sha256` over the UTF-8 encoding of `json.dumps(obj, sort_keys=True, ensure_ascii=False)` with that field removed. The digest provides no authentication. A proposal cannot close a review, change protection or register a track.

`offer UNIT FILE` stores the envelope in `state/proposals/<offer_id>.json`. Reusing the ID requires identical content. `proposals UNIT ID` returns the original patch, scope, current base, token, events and history. The token covers the revision, requests, latest responses, withdrawals and original proposal. Changes to any of them require a fresh token.

## Decisions

`proposal-plan UNIT SPEC` takes `offer_id`, `token`, `action` and `reason`. Inspect the resulting patch with `preview` before `apply`. The store reconstructs the patch from the retained proposal and the selected decision and compares it to the supplied patch.

| Action | Scope |
|---|---|
| `hold` | Leave the proposal open for later review. |
| `reject` | Close the remaining items. |
| `accept` | Apply all remaining independent changes. |
| `partial` | Apply event keys listed in `keys`. |
| `correct` | Supply one text key in `keys` and replacement `text` with the same speaker and line structure. |
| `structure` | Review the complete structural and link change while related tracks and links still match the base. |

Holding or rejecting an offer preserves outstanding subtitle decisions. History stores the `proposal/v1/` evidence, normalized JSON and proposal digest. Retain the original proposal. `done` identifies items applied at review time. Rejecting the remainder after partial acceptance marks those items `rejected`. History is newest first and links to `patch_id` and `revision_id`. Current subtitles can differ after later edits.

## Timing conflicts

For each track and cue pair, the overlap interval is `[max(starts), min(ends))` when nonempty. Planning and application reject any new portion of overlap. Removing a different overlap or keeping the total warning count constant cannot compensate. Replaced IDs form a new pair.

A strict reduction, such as shortening an overlap from 1,000–1,250 ms to 1,000–1,100 ms, can pass explicit review. The remaining 100 ms still blocks final output. Preview warnings are counted per cue. Inspect the actual pair intervals.

| Event status | Meaning |
|---|---|
| `clean`, `same` | Apply the independent change or record only the decision when the result already matches. |
| `human`, `conflict` | A manual edit or a different value on the same field requires resolution. Review direct edits in the editor. |
| `locked`, `archived` | The field must be unlocked separately or the track restored. |
| `missing` | Deletion or splitting removed the target. Make a new proposal against the current revision. |
| `line_size_conflict` | A line count change or deletion conflicts with local layout. Review text and layout together in the editor. |
| `structure` | Inspect the entire structure and correspondence. |
| `link_conflict`, `lineage_conflict` | Changes to links or related tracks require a new base. |

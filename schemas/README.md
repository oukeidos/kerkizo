# Subtitle exchange formats

Use [v3](v3.md) and its [schema](v3.schema.json) for current exchange. [v2](v2.md) covers composite edits and migration. This page defines the common conventions and the legacy [v1 schema](v1.schema.json). The JSON Schema files use Draft 2020-12. Their `.invalid` identifiers require no network access. Cross-file consistency requires additional checks.

Kerkizo retains the `subwork.*` exchange identifiers. Standalone editor documents use the extension `.subwork` and `format` value `subwork`. Their version numbers are independent of the exchange version.

## The five v1 documents

| Identifier | Purpose | Fixture |
|---|---|---|
| `subwork.snapshot.v1` | Complete tracks and cues at a revision | [Base](../tests/fixtures/v1/01-snapshot.json), [result](../tests/fixtures/v1/05-snapshot.json) |
| `subwork.request.v1` | Review windows, questions and candidates | [Request](../tests/fixtures/v1/02-request.json) |
| `subwork.response.v1` | Submitted answers and notes | [Response](../tests/fixtures/v1/03-response.json) |
| `subwork.patch.v1` | Decisions, evidence and an atomic set of changes | [Patch](../tests/fixtures/v1/04-patch.json) |
| `subwork.receipt.v1` | Digests connecting a verified change and QA record | [Receipt](../tests/fixtures/v1/06-receipt.json) |

## Common rules

- JSON uses UTF-8 without a BOM or duplicate keys. Require the exact schema identifier. Preserve and reject unknown versions, fields and enum values. Absence and null differ. In v1 only missing insertion anchors allow null.
- SHA-256 values are 64 lowercase hexadecimal digits computed from the complete saved bytes. Reformatting JSON or changing a line ending can invalidate a reference. A digest identifies bytes and conveys no authority. Keep media paths, executable commands and credentials outside exchange files.
- Match all five identity fields across documents. They identify project, unit, edition, original media digest and zero-based audio index among audio streams. A path change permits reconnection to matching bytes.
- Use nonnegative integer milliseconds from the beginning of playback. Intervals are half-open, with `0 <= start_ms < end_ms <= duration_ms`. Round half milliseconds up. Convert clip-relative times using the offset. Clamp playback padding to the media.
- IDs are case-sensitive. Unit IDs are unique within a project. Track, revision, request, response and patch IDs are unique within their respective domains in a unit. Cue IDs are unique across every track. Keep IDs independent of times, languages and SRT numbering.
- A `base` combines a revision ID and the digest of the exact saved snapshot. A snapshot contains no self-digest. References must resolve to the original files.

## Snapshots and SRT

A snapshot stores ordered tracks. Several candidates may share a BCP 47 language tag. In v1, a pre-transcription listening snapshot may have no tracks, links or target cue IDs. Within a track, cue starts never decrease. Tied starts have explicit order. Short durations and overlaps can remain for diagnosis.

`display` supplies the SRT interval. Optional `speech` records independently supported speech boundaries. Retiming display preserves speech unless explicitly changed. `origin` identifies the source digest and location.

Plain lines render literally. The two-speaker `dialogue` layout prefixes each of two lines with an ASCII hyphen and a space on output. Speaker IDs are optional. Reject blank lines and embedded CR or LF inside a line. Preserve ambiguous prefixes when importing.

Directed links connect live cues from different tracks. Each side belongs to one track and follows its display order. Reject duplicate links. An absent link leaves correspondence unknown.

`srt_sha256` covers the rendered SRT. Number blocks from 1 and use `HH:MM:SS,mmm` with a space on both sides of `-->`. Separate blocks with two line endings. Apply `trailing_newlines`, LF or CRLF, and the configured UTF-8 BOM. An empty track contains only the optional BOM. Preserve punctuation, spaces and Unicode representation.

## Review requests and responses

`queue` accepts specified items, `playback` accepts free notes and `mixed` accepts both. Item IDs are unique per request and option IDs are local to an item. The window precedes padding. The first target cue anchors a speaker question. Relations refer to the neighboring speakers in that track, or chronological neighbors when no cue is specified.

`blind_first` hides dialogue, options, pronunciations and revealing context until reveal. Playback speed and padding leave stored times unchanged. Bind responses to the request ID and file digest. A draft may record progress. A complete v1 submission answers each item exactly once. Corrections use a fresh response ID, repeat the full answer set and name the immediate predecessor in `supersedes`. Preserve earlier decisions.

| Answer | Constraint |
|---|---|
| `select` | Reference a valid option. |
| `speaker` | Supply a speaker relationship for a speaker question. No automatic merge follows. |
| `none`, `hold`, `confirm` | Reject all choices, defer, or recommend retaining the current result. |
| `partial`, `suggest` | Include a transcription, memo or proposed change. |

A note's `at_ms`, review `window` and proposed display interval can differ. Answer and note IDs are disjoint within a response. A note may have no cue IDs. `check_tracks` requests related inspection. Resolve every reference against the specified revision. Treat user proposals as evidence and recheck changed targets before applying a new patch.

## V1 patch semantics

Every issue cites evidence. Response evidence includes the submitted response ID, digest and entry ID. External edits identify a preserved original and digest. A `change` must map to an operation. `keep` and `defer` have no operations. Many issues may support one operation and vice versa.

| Operation | ID treatment |
|---|---|
| `update` | Retain the ID for a one-to-one edit. |
| `insert` | Allocate new IDs between two base neighbors. Use null at an absent edge. |
| `delete` | Retire the old ID. |
| `merge` | Replace consecutive cues with one new ID. |
| `split` | Retire one cue and create multiple new IDs. |
| `format` | Change only track serialization, at most once per track. |

All operations read the same base. Require an exact `before` value. Reject double consumption, no-op updates and retired IDs. Place each gap's insertion before the replacement starting there. Group insertions in the same gap. A gap inside a merge is invalid. Deleted neighbors may still anchor insertions. Reordering operations within one patch cannot affect the result.

Remove complete matching links before appending replacements. No link may retain retired IDs. V1 uses a new import snapshot for link-only changes or track additions. Record reversals as new patches referencing `reverts_patch_id`. Restored deleted text receives new IDs and links. A decision-only patch can reuse unchanged SRTs.

## Publication and recovery

Check document structure, digests, identities, submission references and current base. Assemble the candidate, compare changes and rendered tracks, then verify QA and publish the whole result. A failed track prevents publication. The last committed revision must remain readable after interruption.

A receipt binds the patch, both snapshots and a separate QA file by digest. Its result revision must equal `next_revision_id`. A repeat of the same patch ID and digest returns the existing receipt. Different bytes with the same ID are a conflict.

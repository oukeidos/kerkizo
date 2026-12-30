# Kerkizo changelog

## Unreleased

- With libmpv 0.37 or later, the editor now reads 60 seconds ahead and refills when 10 seconds remain to reduce frequent disk reads. Each player budgets 1 GiB for read-ahead and 512 MiB for recent media so nearby rewinds can reuse the cache. Older versions keep their default buffering.

## 0.1.1 · 2026-12-30

- Protected unapplied subtitle text and timing from Redo, including after draft recovery.
- Rejected NUL characters before editing, normalized pasted line breaks and verified the text and timing of standalone SRT files before overwriting them.
- Fixed split and merge on newly added standalone tracks. Preserved automatic wrapping when importing ASS files without an explicit `WrapStyle`.
- Fixed saving comments and answers after reverting a concurrent text edit. Interrupted review saves can resume after a failed first file write while still detecting replaced directories.
- Verified historical reassessment evidence before finalization and kept deferred decisions scoped to their original tracks and output formats after corrections.
- Added explicit reassessment of earlier feedback in production edit actions. Compare the original and current cues before setting `"reassess": true` on the action.
- Fixed missed rechecks for comments and answers after subtitle splits or merges and made each recheck point to the latest relevant edit.

## 0.1.0 · 2026-12-29

- Initial release.

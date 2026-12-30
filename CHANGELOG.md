# Kerkizo changelog

## Unreleased

- The spectrogram normally starts decoding two seconds before each requested section. It retries with up to two minutes of context if a seek misses the lead-in. Short timestamp gaps are now reflected in the 5 ms display, so cached tiles are regenerated on demand.
- During playback of isolated changes, the timeline analyzes only the visible tiles. Nearby changes, manual panning and ordinary playback still preload neighboring tiles.

- With libmpv 0.37 or later, the editor normally reads 60 seconds ahead and refills when 10 seconds remain. Each player budgets 1 GiB for read-ahead and 512 MiB for recent media so nearby rewinds can reuse the cache. Older versions keep their default buffering.
- When playing a sequence of changes, the editor reads less for isolated ranges. Short ranges use 8 seconds of read-ahead. Ranges within 10 seconds of each other share the normal buffer. Stopping at the end of a review no longer needs a full minute of new media. Ordinary playback restores the normal buffer.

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

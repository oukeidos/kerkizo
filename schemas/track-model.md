# Track identity and visibility

A revision contains an ordered set of cues for each track, current links, transcript dependencies, archived track IDs, pending items and deferrals. History records lineage between revisions and evidence of origin. Language codes, cue positions and SRT numbers are unsuitable as IDs.

Each translation has one source transcript. A transcript can serve several translations. The two roles are disjoint, so dependencies cannot form cycles or chains of multiple edges. References and evidence from adopted candidates create no dependency. Cloning assigns fresh IDs and leaves approvals behind. Ordinary edits preserve the track set.

The optional v3 fields are `label`, `content` (`speech`, `lyrics`, `signs` or `other`) and `archived`, present as true only while archived. The `reference` role identifies comparison material. `clone_from` in a registration names a track in the base revision. Operations `archive_track` and `restore_track` identify one track through `visibility`.

## Archive and restore

Archiving preserves relationships, history and locks. A source with an active translation and the last active track must remain visible. Restore reactivates the same ID. Final output requires an active, nonempty working track. Legacy `other` tracks count as working tracks. Candidates and references are excluded.

Archived cue text, timing and order are immutable. When an active counterpart is replaced, substitute descendants for disappeared IDs, deduplicate and sort in current order. Drop links with an empty side and retain only spans whose quotes still match. Arbitrary link edits to archived tracks are rejected. On restoration, the changed relationships and outstanding reasons remain traceable.

Selective restoration removes only IDs actually lost from the current result. It excludes unselected structural edits and their link removals. Check surviving spans against the selected text. A reverse patch involving archived relationships is checked against the previous edit and parent revision, including order, lineage and links. Recreated cues retain content and position with fresh IDs. This operation requires verified history.

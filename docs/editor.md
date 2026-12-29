# Editing subtitles

[Working with an agent](../README.md) · [Installation and usage](usage.md) · [Practice review](../examples/first-review.md) · [Project storage](review-api.md)

## Files and projects

Open a subtitle file, a video with audio, or a saved document from the start screen. Dropping a video and several SRT files together opens them in a new window. You can also work without video. A standalone document keeps tracks, notes, bookmarks and view state together.

For a single SRT opened directly, the editor asks before the first overwrite. Adding media, notes, bookmarks or unapplied text requires a work document. Replacing the track revokes permission to overwrite the previous input. Adding or replacing tracks and changing media reset undo history. When exporting every track, select an empty directory.

Pasted line breaks follow the original SRT's LF or CRLF convention. Before replacing the file, Kerkizo reads the generated SRT back and checks its displayed text and cue times. If a NUL character prevents opening a file, check the indicated line and column, verify the source encoding and correct a copy in UTF-8.

To open an existing project, select its `project.toml` and choose a unit. The new-project dialog takes a video and a [workspace registry](usage.md#start-a-project). The editor creates the project folders automatically. The ID `main` identifies a film in that dialog. Other episode IDs create a series. A standalone window can also transfer tracks into an empty registered unit. Assign roles in track order, for example `transcript`, `translation:t0` and `other`. Save the original window separately if needed.

## Keyboard shortcuts

| Action | Keys |
|---|---|
| New, open, reconnect video, import subtitles | Ctrl+N, Ctrl+O, Ctrl+Shift+O, Ctrl+I |
| Apply text or add a cue, save, save as, export track | Ctrl+Enter, Ctrl+S, Ctrl+Shift+S, Ctrl+E |
| Previous or next row | Up or Down in the cue list |
| Play or pause, replay the previous two seconds | Space or F7, F6 |
| Play the padded range once, toggle looping | F8, F9 |
| Seek by the selected step | Left or Right |
| Seek 100 ms or five seconds | Shift+Left/Right or Ctrl+Left/Right |
| Step one frame backward or forward | Comma or period |
| Toggle bookmark, next bookmark | Ctrl+B, F2 |
| Focus comment, register it, cancel entry | C, Ctrl+Enter, Esc |
| Check project revision and quality settings | F5 |
| Preferences, close work, quit | Ctrl+Comma, Ctrl+W, Ctrl+Q |

Use F6–F9 while typing. Finish composing text in the input method before applying a change. The editor defaults to `IBUS_ENABLE_SYNC_MODE=2` in its own process and respects an explicit override.

## Select and edit cues

Select a row or the corresponding block below the spectrum. Ctrl+click toggles individual cues on the same track. Shift+click selects a range. Choosing a block on a different track changes the active track. Green marks the selection and orange marks the current playback position. Clicking a block briefly highlights its list row and pauses automatic list scrolling. A selection outside the search results clears the search.

| Edit | What to check in the preview |
|---|---|
| Add | A selected empty range supplies both boundaries. Otherwise the new cue starts after the last selected cue. |
| Edit | Type times such as `00:05.320` or capture the playhead. The preview uses seconds. A two-speaker layout adds a leading hyphen to each of two lines. |
| Split | Choose a character boundary and a time within the cue. Valid text and playback cursors supply initial values. |
| Merge | Review the combined text. Unselected cues between the selected ones remain and can overlap the result. |
| Reorder | Move text to neighboring time slots or drag a list row. Check resulting durations, especially when starts coincide. |
| Shift | A negative offset moves the selection earlier. A positive offset moves it later. Internal gaps and durations are preserved. |
| Delete | Review the count, intervals and affected links before confirming. |

In a time field the arrows or wheel step by 10 ms. Shift changes the step to 100 ms, Ctrl to 1 ms and Alt to one video frame. Esc closes a preview without applying changes. Use the undo and redo arrows next to the file controls for applied edits. While a cue has unapplied changes, the toolbar's Undo discards those changes and Redo is disabled. Press Ctrl+Enter to keep the changes.

Splitting a cue preserves its relationship to the other track as a group. Merging combines links without rewriting text or timing on the opposite track. Splitting both sides does not establish one-to-one correspondence. Check partial quotes that cross a split or whose original text can no longer be located.

## Playback and spectrum

The video menu switches between the active language, a bilingual view and hidden subtitles. The enlarged view hides the editing area. Full screen is a separate control. If playback fails, check the audio device and retry with F7. A successful retry pauses at the prior position. If the file changed, preserve the work and reopen the correct edition.

The detail view keeps the playhead near 42% of the width. The overview shows the visible range, cue locations and cached spectrum. Smooth scrolling stops while you drag. Timing commands and comments use the player's reported position.

- Pan with the middle button or Space+drag. Zoom with the wheel. Click a time to resume following playback.
- Drag a range to listen, loop, insert a subtitle or anchor a comment. Drag either end to refine it and press Esc to clear it. Shift+drag starts a new range even on a boundary.
- Drag the mint start or orange end to retime a cue. Drag the center of a selected block to move a group without changing its gaps. A change in order opens a preview.

## Output profiles

1. Import an ASS file or open an SRT. By default, ASS events using the `Label` style become signs. The import dialog lets you choose style names and destination tracks. Import into an empty track to create cues or confirm matches before transferring layout to existing cues.
2. Select a body track, optional sign tracks and the reference resolution in the SRT/ASS profile dialog. A registered sign track uses role `other` and content `signs`. A standalone document can also select a source for comparison.
3. Select a cue and edit placement. Check the number of style users before changing a shared style. Clone the style to isolate a single cue. For signs, specify a separate SRT interval, a join, an insertion or an omission. Record the rationale. SRT shortening and output-only timing leave ASS unchanged.
4. Compare both previews with the source. The optional Japanese source overlay is for review only. It is excluded from exports and review clips. Comments may apply to both formats or just one.
5. Save and export each format separately. Adding a profile to a v1 document requires a new v2 file. A project export is a preview until the corresponding `final` command succeeds.

**Wrapping.** An imported ASS file without `WrapStyle` uses smart wrapping (0). Existing documents retain their saved setting. If an older import clips long lines, compare its wrapping with the original ASS before delivery.

**Placement.** Pause on a visible cue and enable ASS position adjustment. Drag the lettering to move it, or drag from another point to set an alignment anchor. Inspect the collision overlay and check simultaneous cues for clipping. Verify the result at the target resolution with the intended fonts.

**Sizes.** Set sizes on explicit lines. Copying from another cue with the same line count copies only the values. Clear a field to inherit the style size. When the line count changes, matching text keeps its size where possible. Remaining edits are paired in order, inserted lines inherit defaults and removed lines lose their overrides. Check repeated lines manually. Automatic wrapping adds no editable line.

**Shared formatting.** A named line style links cues with matching line counts. Inspect every affected cue before editing the style. A change in line count can detach a cue. Check the effective sizes again. ASS emits a single Dialogue event for a multi-line cue. SRT carries plain text.

**Inline notes.** Choose one fully contained dialogue cue and an insertion point. A cue accepts one join or insertion. Recheck the anchor after text, line or speaker edits. If the target disappears, choose another SRT treatment. [Profile fields](../schemas/v3.md#presentation-v1) include the data required to validate these changes.

## Comments, questions and results

Press **C** and choose a cue selection, time range, point, track or the whole work. Check the quote and timing before typing. Enter inserts a newline. Ctrl+Enter registers the comment. Save with Ctrl+S. An unregistered draft remains local. If the timing of a quotation changes, compare both intervals. Retarget it after a split, merge, deletion or text change.

In the Agent tab, notices provide information and questions accept responses. Blind listening hides candidates and related comparison views until reveal. Listen first, then record a choice, a suggestion or a deferral. Saving a response preserves evidence. Only applied subtitle edits change the track. A correction retains a link to the preceding submission.

Use the results list to review decisions one by one. Read flags, pins, filters and archives are local. The related-changes view follows selected IDs and descendants or checks the specified time range. The full save view shows up to 40 changed cues per page. A single save may concern several comments. Use recorded effects when available to attribute an edit.

Replay uses the current work at the later interval, or the earlier interval for a deletion. To request another review, check the original opinion and decision, select the surviving target or time range and register the follow-up. A saved follow-up draft can be resumed from Comments. Consecutive agent saves may be grouped together, even across separate turns.

## Saving and recovery

Ctrl+S writes the applied edits and registered review entries captured at that moment. You can play and type during a background save. Save again to include later edits. Structural edits, closing and file replacement wait for the save to finish. Text still being composed or typed after the last successful draft write can be lost.

If a save stops, retry it in the same window. After a crash, reopen the same unit on the same computer. Inspect saved and pending counts before resuming. If another writer changed the base, preserve a copy and open the latest saved state. A preserved copy is available for comparison and manual transfer. It is never merged automatically.

| Local data | Default location |
|---|---|
| Preferences and recent files | `~/.config/subwork/editor.json` |
| Drafts and interrupted saves | `~/.local/state/subwork/drafts` and `~/.local/state/subwork/recovery` |
| Verification indexes | `~/.cache/subwork/verified` |

The corresponding XDG home variables override these defaults. Keep the same profile during recovery, including the cache path for legacy drafts. Leave draft and lock files in place until recovery is complete. [Ownership and verification](review-api.md#write-turns) explains what other clients can read.

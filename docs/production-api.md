# Production API

`kerkizo produce UNIT SPEC` accepts a UTF-8 JSON file. The equivalent Python call is `core("produce", unit, spec)`. Both interfaces acquire and release a write turn. Close an open editor for that unit first. Avoid nesting this call in an explicit turn or a second production session.

## Operations

Start with `{"operation":"inspect"}` to obtain the current `base`. Except for `inspect` and `publish`, supply that base and an `args` object. Operations that write artifacts require a fresh `run` name consisting of a single path component. `inputs` accepts unit-relative paths or a mapping of paths to SHA-256 values.

| Operation | Arguments and result |
|---|---|
| `inspect` | Current base, blockers, locks, pending items, feedback, manual changes and optional profile state. |
| `correspondence` | `source` and `display` track IDs, optional `reference` and `omissions`. Only `linked` indicates an existing relationship. Other groups are candidates. |
| `translation` | `source`, `target`, `language`, `reason` and `rows`. Produces a registration patch, mapping and SRT. |
| `edit` | `track` and `actions`, optionally a translation mapping. Produces a patch and QA results. |
| `pending` | `track` and optional `mapping`. Classifies evidence from samples, translations, signs, omissions and outstanding review. |
| `suggest-links` | `track`. Finds potential repairs after manual edits. Ambiguous splits and spans require review. |
| `decide` | `track` and `selections`. Each selection includes a cue ID, action, reason and evidence. Unselected items remain pending. |
| `qa` | `track` and optional `mapping`. Runs additional track checks. |
| `listening` | `items` with prompt, cue IDs and optional choices. The default previews a request. `send: true` registers it. Set `require_readings: true` to require Hangul pronunciation for options containing kana or CJK ideographs. |
| `report` | `track` and optional `scenes` with a title and start/end milliseconds. Writes a script, change table and SRT. |
| `evidence` | `cue_id` with optional `pad_ms`, `frames`, `channel` and `speed`. Extracts a clip, waveform and stills. |
| `preview-media` | `track` and `frames`. Renders subtitles against video. |
| `render-check` | Renders against black and checks for nonempty frames. Readability needs separate inspection. |
| `presentation` | Creates or updates a profile, including layout, sizes, shared styles and SRT rules. |
| `convert-profile` | Compares a split document with a merged SRT and optional ASS. |
| `presentation-review` | Records decisions for identified output fingerprints. |
| `publish` | Validates the specified run and approved digest, then applies the plan or retrieves its receipt. |

## Plans and receipts

A translation row can name multiple source cues. Specify times for each piece when splitting the same source group. Optional row fields include `start_ms`, `end_ms`, `display_id`, `layout` and `kind`. A sign can refer to a reference track's `screen_id`. Supply omission reasons by source ID. Candidate mode allows partial coverage. `sample` can carry a previously checked mapping.

```json
{
  "operation": "translation",
  "base": {"revision_id": "REVISION", "snapshot_sha256": "DIGEST"},
  "run": "first-translation",
  "args": {
    "source": "ja", "target": "en", "language": "en",
    "reason": "Initial translation",
    "rows": [{"source_ids": ["SOURCE_CUE"], "text": "Good morning."}]
  }
}
```

Replace the placeholders with values from the current snapshot. The example assumes a single cue on the source track and a new target track. For a longer transcript, supply rows or explicit omissions for the remaining cues. Inspect the patch, preview and diagnostics in `runs/first-translation/plan.json` and `runs/first-translation-files/`. A plan identifies its inputs, project settings and generated artifacts. Publish that plan with its exact `plan_sha256`.

```json
{"operation":"publish","run":"first-translation","approved_sha256":"PLAN_DIGEST"}
```

A changed base, response, input or configuration can invalidate a plan. After interruption, verify the existing receipt before attempting another publication. Mapping references use `run` and `plan_sha256`. Structural changes can require a new mapping.

Each edit action takes `action` and `reason`. `replace` takes a cue ID and text with optional timing and layout. `insert` requires text and both times. `keep` and `omit` identify an existing cue. `restore` reconnects a translation to checked `source_ids` and can group further `also_target_ids`. Use `decide` with `reviewed`, `omit` or `retire` to resolve individual pending items.

To address feedback, copy its current `inspect.opinion_refs` object into the edit action's `opinion` field. Check `requires_reassessment` on the matching item in `opinions`, `previous` or `recheck`. For an earlier revision, compare the submitted target with the current cues and their descendants using [the review API](review-api.md#inspect-a-saved-review). Only after checking the changes, add `"reassess": true` to that action and explain the decision in `reason`. Omit this flag for current-revision feedback. If a response changes, run `inspect` again and review the new submission.

## Python sessions

Set `UNIT` to the directory of a registered unit. This example checks the media description and audits the English translation in the [practice project](../examples/first-review.md). Substitute your own track ID for `en`.

```python
import os
from pathlib import Path
from kerkizo.production import session

unit = Path(os.environ["UNIT"]).resolve()
with session(unit) as work:
    work.verify_inputs(["inputs/media.toml"])
    print(work.base)
    print(work.audit("en"))
```

The session exposes `snapshot`, `opinions` and `manual_changes`. Its methods include `correspondence`, `translation`, `edit`, `pending_review`, `decide` and `suggest_links`. `work.prepare(name, patch)` returns a digest. Use a fresh session for `work.publish(name, approved_sha256=digest)` and reopen after publication. See the [review query example](review-api.md#inspect-a-saved-review) and [synthetic integration tests](../tests/test_production_flow.py).

## Profiles and checks

`presentation` accepts a full profile or supported changes. In `line_sizes`, a value of `[48, null]` overrides the first line and inherits the second. A cue value of `null` clears its overrides. `line_styles` maps style names to sizes. `line_links` binds cues to styles. Setting a link to `null` detaches the cue. Deleting a style preserves effective values on its former users. `rename_styles` renames definitions.

Use `kerkizo.inline.make_rule` with the body cue, sign cue, zero-based line and character offset, quote, insertion text and rationale. Supply the resulting rule under `inline` keyed by sign ID. Review both previews and `outputs.json`. `line-styles.json` reports changed definitions or membership.

For conversion, `body` and `screen` identify tracks, `split` names the two-track document and `merged` names the SRT. `file` can identify an ASS input and `labels` its sign styles. Check time, text, ordering and ambiguous matches. Use only the current per-row confirmation tokens. The [profile tests](../tests/test_profile_io.py) show the supported inputs.

`presentation-review` takes `decisions` keyed by `ass/CUE_ID` or `srt/CUE_ID` with matching pending fingerprints, plus `reason` and `evidence`. After publication, query `status UNIT --profile main --format ass` and `srt` separately. Each final output includes its own manifest. A preview does not finalize the revision.

Optional `[production_qa.TRACK_ID]` values in `project.toml` include `max_lines`, `max_line_chars`, `speed_cps`, `min_ms`, `paired_marks`, `nfc`, `lf`, `no_bom`, `check_japanese`, `forbidden` and `required_counts`. Exceptions record explanations by cue and rule. The [core output checks](cli-reference.md#quality-policy-and-warning-approval) still apply.

## Media utilities

Choose a video with audio and use a new output directory for each command. Times are integer milliseconds from the container start. Audio streams and channels are zero-based. Extraction speed ranges from 0.5 to 2.

```bash
.venv/bin/python -m kerkizo.raw_media film.mkv clip 2000 4500 --audio 0 --channel mono --pad 1000 --speed 1 --frames 2100 3400
```

Check `clip/manifest.json` for the actual interval, source digest and frame times. Prepare `clip.srt` with captions timed from the start of the extracted clip at the selected speed. Put any viewing notes in `notes.txt`. The sharing example creates a subtitled MP4, a copy of the captions and an HTML viewer in `bundle/`.

```bash
.venv/bin/python examples/share.py clip clip.srt notes.txt bundle
.venv/bin/python -m kerkizo.review --help
.venv/bin/python -m kerkizo.scratch --help
```

The scratch helper exposes `KERKIZO_TMP` for temporary work and `KERKIZO_ARTIFACTS` for diagnostics. Store irreplaceable evidence separately.

`examples/timeline.py BASE.json OTHER.json --aligned WORDS.json` compares arrays or objects containing `segments`, `words` or `intervals`. Rows use `start` and `end` in seconds or `start_ms` and `end_ms`, with `text`, `word` or `label`. The default 120 ms boundary threshold flags differences for inspection. `examples/check_alignment.py` compares corrected chunks, integrated alignment, speaker data and SRT. Both tools read existing data.

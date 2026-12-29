# Kerkizo examples

Run these examples from the repository root after [installation](../docs/usage.md#install). They generate synthetic data in temporary directories. The subtitle and review fixtures contain several languages.

## Lantern Point

Ask your agent to open the 27-second listening exercise shown in the [README](../README.md#getting-the-original-dialogue-right). The [script](lantern_point.py) combines an [original illustration](lantern_point.png) with locally synthesized English narration. It creates a temporary project with one transcript, a notice and three questions. The interview and Spanish translation in the README are fictional examples of how the work could continue.

**For the reviewer**

1. In the **Agent** tab, open the listening check at **00:11.180**. Play the line with the subtitles hidden.
2. Click **Reveal candidates** and select **Fifteen seconds**. Add “Fifteen. The field log says four flashes per minute.”
3. Click **Record reply**, save with **Ctrl+S** and close the film. Ask your agent what you answered and what still needs a decision.

**For the agent** — Check for `espeak-ng` and FFmpeg with the `libx264` encoder. Run the exercise once and keep the printed path for the handoff.

```bash
UNIT=$(.venv/bin/python examples/lantern_point.py)
echo "$UNIT"
./kerkizo editor --unit "$UNIT" --ui-lang en
./kerkizo handoff "$UNIT" --brief
```

After the reviewer saves just the listening reply and closes the unit, expect one entry in `opinions`, two unanswered questions and no manual patches. The [rain exercise](first-review.md) works without speech synthesis.

## Two-line notes

```bash
D=$(mktemp -d)
.venv/bin/python -B examples/line_sizes.py "$D/note"
./kerkizo inspect-ass "$D/note/note.ass"
./kerkizo editor "$D/note/note.subwork"
```

The [generator](line_sizes.py) creates a standalone note, static ASS and plain SRT. In the placement dialog, check the two line sizes, 48 and 36. Clear the second value to inherit the style size. Both lines remain in one ASS event.

## Shared styles and inline notes

```bash
D=$(mktemp -d)
.venv/bin/python -B examples/note_formats.py "$D/note"
./kerkizo inspect-ass "$D/note/notes.ass"
./kerkizo editor "$D/note/notes.subwork"
```

The [sample](note_formats.py) links two signs to one style. Edit the shared sizes and check both signs in ASS. The SRT preview inserts a short explanation after each station code in the dialogue. [Profile controls](../docs/editor.md#output-profiles) explain why the two outputs differ.

## Paired exports

```bash
D=$(mktemp -d)
.venv/bin/python -B examples/ass_pair.py "$D/pair"
```

[ass_pair.py](ass_pair.py) imports an ASS with five dialogue cues and one sign. It checks the regenerated ASS, the exact source copy and the five-cue SRT with one joined note. The command examples in [SRT and ASS](../docs/usage.md#srt-and-ass) use these filenames. Choose new destinations when repeating an export.

## Automated examples

| Command after `.venv/bin/python examples/walkthrough.py` | Expected result |
|---|---|
| No arguments | A five-second clip, [source](ja.srt), [translation](en.srt), [questions](items.json) and [notice](notice.json). A corrected submission invalidates stale evidence. Outstanding feedback blocks final output. |
| `--turns` | Checks exclusive write access and the transition between writers. |
| `--tracks` | [Adds translations](translation_steps.py) after finalizing a transcript. Earlier output fingerprints stay intact. |
| `--collaboration` | [Compares candidates](collaboration_steps.py), reviews two independent proposals and reads back a four-cue composition. |
| `--practice` | Prints a persistent temporary unit path for the [interactive exercise](first-review.md). |

## Check the saved review

After the [interactive exercise](first-review.md), use the same shell.

```bash
.venv/bin/python examples/practice_check.py "$U"
./kerkizo handoff "$U" --context --human-changes
```

Expect one notice, one answer, one unanswered question, one comment and no manual subtitle edits. The checker leaves decisions and checkpoints unchanged. Its optional `--edited` mode expects the exact second-line change defined in [practice_check.py](practice_check.py).

## More examples

- [approved.py](approved.py) prepares a patch, edited snapshot or decision plan and checks a supplied approval digest. See [review queries](../docs/review-api.md#inspect-a-saved-review).
- [plan_note_styles.py](plan_note_styles.py) demonstrates per-unit style plans.
- [timeline.py](timeline.py) compares timings. [check_alignment.py](check_alignment.py) reports alignment mismatches. [share.py](share.py) creates an offline clip bundle. See [media utilities](../docs/production-api.md#media-utilities).
- [Exchange fixtures](../tests/fixtures/v3/README.md) contain saved requests, corrections, patches and receipts for comparison.

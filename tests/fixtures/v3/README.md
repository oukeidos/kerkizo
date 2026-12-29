# v3 exchange fixtures

Each case independently exercises the [v3 contract](../../../schemas/v3.md). JSONL files contain one patch per line. For byte comparisons, preserve the original key order, two-space indentation, UTF-8 encoding, LF endings and one final newline in snapshot files.

1. **Transcript replacement.** Apply [six patches](replace/chain.jsonl) to the [initial snapshot](replace/initial.json). In the [result](replace/final.json), u, v and w keep their IDs. The translation text and display interval of v change.
2. **Correction.** Compare the [snapshot](review/snapshot.json), [request](review/request.json), [first submission](review/response1.json), [correction](review/response2.json), [decision to keep the text](review/patch.json), [result](review/result.json), [QA](review/qa.txt) and [receipt](review/receipt.json).
3. **Loss of coverage.** Starting from the review snapshot, [delete one translation](loss/delete.json), inspect the [remaining reasons](loss/pending.json) and [confirm an intentional omission](loss/omit.json). This is independent of the correction case.
4. **Migration.** Apply [30 patches](chain.jsonl) to the [converted v2 base](initial.json). The [comparison](comparison.txt) counts legacy confirmations withheld during conversion. Apply the [separate confirmation](reconfirm.json) only to the [final snapshot](final.json) to clear eight pending items.

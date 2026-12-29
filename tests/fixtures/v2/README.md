# Composite editing fixture

Load initial.json, then replay one patch per line in chain.jsonl. Each base digest is the SHA-256 of the preceding saved snapshot, including its final LF. Compare steps 1–29 with snapshots/r01.json through snapshots/r29.json and step 30 with final.json and both final SRT files. Reversing operations inside a patch must preserve the result. Keep the order of the patches themselves.

The media fingerprint identifies synthetic test data. No playable media is required. See [v2](../../../schemas/v2.md).

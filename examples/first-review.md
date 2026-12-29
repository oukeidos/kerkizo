# Try a review

From the repository root, create a practice unit and open it in the editor. Keep the printed path in the same shell.

```bash
U=$(.venv/bin/python examples/walkthrough.py --practice)
echo "$U"
./kerkizo editor --unit "$U" --ui-lang en
```

1. Open the Agent tab and find the notice about the two speakers.
2. Record a suggestion for the first question about rain. Leave the second question unanswered.
3. Select the current playback position, type one comment and press Ctrl+Enter to register it. Leave the subtitle text unchanged.
4. Save with Ctrl+S. Close the unit and reopen it with `./kerkizo editor --unit "$U"`. Find your comment and the remaining question.
5. Close the window and [check the saved review](README.md#check-the-saved-review).

The practice directory survives closing the window. The operating system may remove it later.

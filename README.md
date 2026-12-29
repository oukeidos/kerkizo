# Kerkizo

**Review and revise subtitles with your AI coding agent in one shared project.**

Kerkizo grew out of subtitling films with coding agents powered by the latest frontier models. Each round of review meant creating and tracking temporary files for drafts, questions, replies and corrections.

![Kerkizo showing a lighthouse scene and a listening question. The translator has selected “Fifteen seconds” and added a note from the field log.](docs/images/lantern-point.png)

*Two transcripts disagree on a number. You can replay the line and give your agent an answer right where the question came up.*

## How you work together

Kerkizo is designed around the handoff. You can fix a line yourself, leave a comment for your agent or answer a question about what you heard. When your agent picks up the project, it can see which lines you changed and which still need its attention.

- **You review in the Linux desktop GUI.** Give your agent instructions in plain language, then play the video and check its changes against what you see and hear.
- **Your agent works through the [CLI](docs/cli-reference.md) and [Python API](docs/review-api.md).** It can read the [source code](src/kerkizo/), write a script for a particular job and run it for you.
- **You [take turns editing](docs/review-api.md#write-turns).** You save and close the film or episode. Your agent picks up that version and hands the revisions back for review. This way, you avoid having to merge simultaneous edits to the same scene.

Kerkizo leaves the AI work to your external coding agent. This avoids duplicating the agent’s features in the editor and lets you use new models and tools as your agent adds support for them.

## Getting started

Open this repository in your coding agent and ask it to set things up.

> Install Kerkizo on my Linux desktop and check that it works. Open the example from the screenshot so I can try a review.

The [installation guide](docs/usage.md#install) covers the dependencies. Your agent can check the installation with `./kerkizo help --json`. The [27-second exercise](examples/README.md#lantern-point) uses an original illustration and locally synthesized speech. You can try it without any client files.

You can also open a single SRT, edit a cue and press **Ctrl+Enter** to apply it. **Ctrl+S** asks before the first overwrite. See the [editor guide](docs/editor.md#files-and-projects) for file checks and [how to resume an interrupted save](docs/editor.md#saving-and-recovery).

## From footage to finished subtitles

You’re a professional subtitler working from English into Spanish. An independent producer hires you to subtitle *Lantern Point*, a short documentary about a retired lighthouse keeper. It’s been selected for a festival. The Spanish SRT is due in a week.

The producer sends the final cut, a shooting script, timecoded interview notes and the festival’s subtitle specifications. The producer has approved the use of AI-assisted translation and specified which materials may be shared with external services.

### Getting the original dialogue right

> Check the script against the final cut. The director rewrote some of the narration, and the interview notes are just a summary. Prepare a timed English transcript and mark anything you’re unsure about.

The agent [sets up the project](docs/usage.md#start-a-project), transcribes the recording and compares the result with the supplied material. You open the **Agent** tab to listen to the passages it flagged.

In the opening narration, is the interval between flashes fifteen seconds or fifty? You replay the line. The crew’s notes confirm four flashes per minute. You record “Fifteen seconds” and add the reference. Later, you spot a misspelled place name and correct it yourself.

You save and close the film to [hand it back to the agent](docs/review-api.md#write-turns). It reads your replies and incorporates them into the English transcript, keeping the edits you already made.

### Setting the voice in Spanish

You translate the opening yourself. The narrator explains how sailors tell the two lighthouses apart. Every detail matters. Then the film cuts to the keeper at his kitchen table.

“What did you do when the supply boat couldn’t get through?”

He shrugs. “Played cards.”

You try *Pasábamos el tiempo jugando a las cartas* (“We passed the time playing cards”). By the time you’ve read it, you’ve missed his grin. You cut it to *Jugábamos a las cartas* (“We played cards”).

You finish the first interview and hand the film back.

> Use my opening as a guide for the Spanish draft. Keep the narrator precise and the keeper’s answers short. Leave the passages I’ve translated as they are. Flag any lines you had to cut heavily to meet the festival’s reading speed limit.

### Watching the full draft

You watch the film with the Spanish subtitles. You rewrite a few lines as you go. Near the end, the keeper looks out at an empty jetty. After a long pause he says, “We got pretty good that winter.”

The Spanish subtitle comes up during the pause and tells you he’s talking about cards. You [leave a comment on the scene](docs/editor.md#comments-questions-and-results).

> Wait until he speaks. Leave out “at cards.” Give the audience a chance to remember the kitchen scene.

By the closing credits, you’ve noticed something else. You save, close the film and ask your agent to take another look.

> His answers get more formal as the film goes on. Check the later interviews against my opening. Keep my edits and work through the comments.

### Following one voice across the film

The agent tags the version you reviewed as **First review**. Kerkizo [records direct edits and comments separately](docs/review-api.md#inspect-a-saved-review), so your agent can see which lines you’ve already fixed and which ones you want it to revisit.

The keeper’s interview is spread across a dozen scenes. Using the time ranges in the producer’s notes, the agent writes and runs a script that pairs his English answers with the Spanish subtitles. It finds several places where a two-word reply has grown into a full explanation.

The agent trims those lines, works through your comments and records the changes in a commit called **Interview revisions**.

### Review only what changed

The next morning, you open a fresh chat.

> Show me what changed since my first review. Did we resolve the note about the jetty?

Your agent uses [Kerkizo’s Git-style subtitle history](docs/review-api.md#commits-tags-and-restoration) to compare the commit with the **First review** tag. You play the revised scenes in the editor.

At the jetty, the screen stays clear through the pause. Just as the keeper speaks, the subtitle appears. *Ese invierno nos hicimos bastante buenos* (“We got pretty good that winter”). The audience gets to make the connection.

One earlier answer lost some warmth when it was shortened. You ask the agent to restore the wording from **First review** for that line alone and keep the new timing. It records the correction as a new commit.

### Delivering the festival copy

> Check the Spanish against the English for missing lines. Flag anything that still exceeds the festival’s limits. I’ll watch those scenes before we export.

You review the remaining passages in context and sign off on the translation. The agent exports the Spanish SRT and tags that version **Festival delivery**. You send the file to the producer.

If the producer comes back with a change, you can start from the exact version they received.

## Documentation

[Installation and usage](docs/usage.md) · [Editor guide](docs/editor.md) · [CLI](docs/cli-reference.md) · [Review API](docs/review-api.md) · [Production API](docs/production-api.md) · [Examples](examples/README.md) · [Release notes](CHANGELOG.md)

## License

Kerkizo is released under the [MIT License](LICENSE). Its dependencies have their own licenses. See [Third-party notices](THIRD_PARTY_NOTICES.md) for details, including how the licenses of libmpv and FFmpeg vary by build.

# Running Kerkizo

[Work with an agent](../README.md) · [Editor guide](editor.md) · [Command reference](cli-reference.md) · [Release notes](../CHANGELOG.md)

## Install

The source installation requires Python 3.12 or later, uv, GTK 4 with Python bindings, Cairo, libmpv, FFmpeg and ffprobe. On Linux Mint 22.1, install the system packages below. Run the remaining commands from the root of this repository.

```bash
sudo apt install python3-gi python3-gi-cairo python3-cairo gir1.2-gtk-4.0 libmpv2 ffmpeg
./setup
./kerkizo help --json
./kerkizo editor --help
```

`./setup` creates an editable installation in `.venv` using the system Python ABI and `uv.lock`. Run it again after entry points or dependencies change. With the environment activated, `kerkizo` and `kerkizo-editor` are available on the command line.

To check a fresh checkout after installation, run `bash tests/verify.sh`. It creates synthetic projects in temporary directories. Set `KERKIZO_GTK=1` to include the desktop scenarios in a graphical session.

## Start a project

Ask your agent to create a workspace for your own footage. For example, the agent can run this command from the repository root with a new directory name outside the checkout.

```bash
.venv/bin/python -m kerkizo.workspace ../my-subtitles
```

This creates `workspace.toml` and an empty `projects/` directory. The command refuses to overwrite an existing directory. Reuse the registry for later projects.

In **New Project**, select the video and that `workspace.toml` file. Check the source and target languages before registering. The editor creates each project under `projects/`. An existing registry can still specify `project_template = "templates/project"` under `[workspace]` to supply a custom layout.

## Open a file

```bash
./kerkizo editor
./kerkizo editor movie.subwork
./kerkizo editor --srt en=translation.srt
./kerkizo editor --media film.mkv --srt ja=source.srt --srt en=translation.srt
```

Replace the example paths with your own. For a first look without any files, [generate a two-line note](../examples/README.md#two-line-notes). To start from a video, use `./kerkizo editor --media film.mkv --lang en`. Video playback requires an audio stream.

Select a cue in the list, adjust its text or boundaries and press **Ctrl+Enter** to apply. Press **Ctrl+S** to save. Export the selected track with **Ctrl+E** to play it in a separate video player.

| What you want to keep | Where to save |
|---|---|
| A single track with text and display times | SRT |
| Several tracks, notes, bookmarks, view state and a reference to the video | A standalone `.subwork` document |
| Dialogue and signs with separate layout and plain-text output rules | A document or registered unit with an [output profile](#srt-and-ass) |
| Revision history, questions, responses, locks and decisions | A [registered unit](review-api.md) |

A standalone document stores a relative media path and a fingerprint. Keep the original video separately. If the video moves, you can still edit the subtitles and reconnect the file. Opening a registered unit verifies the selected edition.

## Interface language

English is the default for the editor, CLI, Python API and bundled utilities. The editor keeps an explicit language preference, including `auto`. If an older profile has no `ui_language` setting, select the globe on the start screen or open Preferences with **Ctrl+,** to choose a language. Saved changes take effect at the next launch.

For one launch, use `--ui-lang` before the command or in the editor options. The language flag takes precedence over `KERKIZO_UI_LANG`, which in turn overrides the saved editor preference. Command-line tools run independently of desktop preferences.

```bash
./kerkizo editor --ui-lang en --lang ja
./kerkizo editor --ui-lang zh-Hant --lang en
./kerkizo --ui-lang ko handoff "$UNIT" --brief --progress
KERKIZO_UI_LANG=ja .venv/bin/python examples/walkthrough.py --turns
```

| Interface | Option | Examples of detected locales |
|---|---|---|
| System default | `auto` | Falls back to English |
| English | `en` | `en-GB` |
| Korean | `ko` | `ko_KR` |
| Japanese | `ja` | `ja_JP` |
| Simplified Chinese | `zh-Hans` | `zh`, `zh-CN`, `zh-SG` |
| Traditional Chinese | `zh-Hant` | `zh-TW`, `zh-HK`, `zh-MO` |

Select `auto` to follow the system locale. An explicit script takes precedence over the region. New subtitles default to English. A saved subtitle language or an explicit `--lang` overrides that default independently of the interface. Native dialogs and operating system errors can follow the desktop locale. If characters appear as boxes, install fonts covering those scripts.

In Python, import the module with `from kerkizo import i18n`, then call `i18n.configure("ja")` before starting work. New reports, review prompts and generated history labels use the selected language. Changing languages preserves previously saved text, subtitle content and identifiers. For details on scripting, see [Command reference](cli-reference.md).

## SRT and ASS

An output profile uses shared text and timing for both formats. ASS supports static placement, styles and simultaneous dialogue and signs. SRT can display a sign separately, join it to a dialogue cue, insert a short note or omit it with a reason. Preview both outputs after changing the text.

First inspect an ASS file. To compare it with an existing track, add the document and track ID. Export to new destinations.

```bash
./kerkizo inspect-ass input.ass
./kerkizo inspect-ass input.ass work.subwork body
./kerkizo export-profile work.subwork main ass preview.ass
./kerkizo export-profile work.subwork main srt preview.srt
./kerkizo export-profile work.subwork main original source-copy.ass
```

The [paired output example](../examples/ass_pair.py) creates these inputs and checks the results. `original` requires a stored copy of the input ASS. Files up to 4 MiB can be inspected. The editable subset covers UTF-8 static V4+ text, explicit line breaks, supported style overrides, alignment and fixed coordinates. Preserve the original for features such as animation, karaoke and embedded fonts. ASS export rounds both boundaries down to 10 ms. Check font substitution and collisions in the target player.

### Shared styles and inline notes

To size a heading and explanation independently, enter them as two explicit lines in one cue. Set each line to an integer from 1 to 999 or leave it blank to inherit the base size. A named style updates all linked cues. Copying sizes makes independent values. SRT discards font sizes.

An inline note attaches to a specific point in a dialogue line. Check the insertion again after editing the line, changing the speaker or replacing the sign. [Profile editing](editor.md#output-profiles) covers layout, collisions and conversion. The [format contract](../schemas/v3.md#presentation-v1) defines the stored fields.

## Registered projects

A unit is one editable media edition with its own history. The editor can open a project file and select a unit, or open the unit directly. The example creates a [practice project](../examples/first-review.md). To inspect an existing unit, set `UNIT` to its directory instead and replace `en` with its track ID.

```bash
UNIT=$(.venv/bin/python examples/walkthrough.py --practice)
export UNIT
./kerkizo editor --unit "$UNIT"
./kerkizo handoff "$UNIT" --brief
./kerkizo status "$UNIT" --track en
```

The editor holds the unit's write turn until it closes. Other clients can inspect saved revisions. Changes to subtitles and locks create revisions. Registered comments and recorded answers are saved with the project. Drafts stay local.

- [Review API](review-api.md) covers ownership, checkpoints, independent proposals, revision history and recovery.
- [Production API](production-api.md) describes JSON operations, Python sessions, preview plans and publication.
- [Command reference](cli-reference.md) lists arguments, output, errors and quality settings.
- [Exchange formats](../schemas/README.md) describe legacy data and the [current v3 contract](../schemas/v3.md). Standalone document versions and exchange versions are separate.

## Media and analysis

The [media tools](production-api.md#media-utilities) extract audio, stills and review clips from local files. The timeline utilities compare existing transcript and alignment data. They do not run a recognition or translation service.

### Review media

The review utility prints the location of each temporary output. Keep the original video and subtitle data. For a preview, supply a full-length subtitle file relative to the unit and a start and end in milliseconds. The utility reads the video path from `inputs/media.toml` and resolves relative video paths against the unit directory.

```bash
.venv/bin/python -m kerkizo.review preview "$UNIT" exports/captions.ass 500 3500
.venv/bin/python -m kerkizo.review zip "$UNIT" exports/captions.ass exports/captions.srt
```

Replace the filenames with existing files. An ASS preview includes a `preview.json` record next to the MP4. Run `.venv/bin/python -m kerkizo.review replay "$UNIT" "$MANIFEST"` with the path to that record to check reproducibility. The ZIP contains only the named files and keeps their relative paths. Check its contents before sharing.

## Upgrading from Subwork

Save your work, close all editor windows and rerun `./setup`. Reopen existing files with `./kerkizo editor movie.subwork`. Keep the filenames, `.subwork.history` directories and `.subwork.origin.json` sidecars together.

| Interface | Current name |
|---|---|
| Package and CLI | `kerkizo` |
| Desktop | `kerkizo-editor` or `kerkizo editor` |
| Python | `from kerkizo.api import core` |
| Ownership and verification | `KERKIZO_TURN` and `KERKIZO_FULL_VERIFY` |
| Temporary files and diagnostics | `KERKIZO_TMP` and `KERKIZO_ARTIFACTS` |

The document format value `subwork`, schema IDs beginning with `subwork.`, lock paths and local XDG directories remain stable. Leave recovery files in their original locations. The legacy `SUBWORK_TURN` and `SUBWORK_FULL_VERIFY` variables still work. Conflicting turn tokens prevent writes and release. The scratch helper supplies both variable names to child processes.

Update older scripts to call `./kerkizo` or `python -m kerkizo` and import from `kerkizo`. The former launcher and Python package alias have been removed. Existing `.subwork` files need no conversion. Upgrade all writers before saving newer fields. Removing fields by hand can break references and invalidate fingerprints.

## About the name

Kerkizo takes its name from the Greek verb [kerkizō](https://atlas.perseus.tufts.edu/dictionaries/entry/urn%3Acite2%3Ascaife-viewer%3Adictionaries.v1%3Alsj-n56860/) for weaving with a shuttle. The shuttle appears in [Plato's Cratylus, 388](https://beta.perseus.tufts.edu/urn%3Acts%3AgreekLit%3Atlg0059.tlg005.perseus-eng2%3A388/).

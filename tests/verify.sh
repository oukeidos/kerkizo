#!/bin/bash
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
env=".venv"
export PYTHONDONTWRITEBYTECODE=1
export KERKIZO_UI_LANG=en
export XDG_CACHE_HOME="$(mktemp -d)"
export XDG_CONFIG_HOME="$(mktemp -d)"
export XDG_STATE_HOME="$(mktemp -d)"
python="$env/bin/python"
"$python" -B -m pytest -q tests
"$python" -Bu examples/walkthrough.py
"$python" -Bu examples/walkthrough.py --turns
"$python" -Bu examples/walkthrough.py --tracks
"$python" -Bu examples/walkthrough.py --collaboration
example=$(mktemp -d)
"$python" -Bu examples/ass_pair.py "$example/ass"
"$python" -Bu examples/line_sizes.py "$example/lines"
"$python" -Bu examples/note_formats.py "$example/notes"
"$python" -Bu tests/stream_seek.py 100
for test in recovery cli_flow turn_cases editor_test agent_test media_matrix pts e2e; do
    "$python" -Bu "tests/$test.py"
done
"$python" -Bu tests/io_regression.py
if [ "${KERKIZO_GTK:-0}" = 1 ]; then
    timeout 120 "$python" -Bu tests/i18n_flow.py
    timeout 180 "$python" -Bu tests/i18n_review.py
    # The remaining desktop scenarios assert Korean labels and input behavior.
    export KERKIZO_UI_LANG=ko
    timeout 90 "$python" -Bu tests/ass_flow.py
    timeout 90 "$python" -Bu tests/playback.py --ass
    timeout 60 "$python" -Bu tests/playback.py
    timeout 60 "$python" -Bu tests/entry_flow.py
    timeout 60 "$python" -Bu tests/desktop_flow.py
    timeout 60 "$python" -Bu tests/transport_flow.py
    timeout 60 "$python" -Bu tests/comment_flow.py
    timeout 60 "$python" -Bu tests/cue_flow.py
    timeout 60 "$python" -Bu tests/gtk_flow.py
    timeout 60 "$python" -Bu tests/round_flow.py
    timeout 60 "$python" -Bu tests/result_flow.py
    timeout 60 "$python" -Bu tests/effects_flow.py
    timeout 180 "$python" -Bu tests/review_cycle.py
    if [ "${KERKIZO_TEST_KEYS:-0}" = 1 ]; then timeout 90 "$python" -Bu tests/watch_flow.py; fi
    timeout 60 "$python" -Bu tests/io_gtk.py
    timeout 60 "$python" -Bu tests/save_during_edit.py
    timeout 60 "$python" -Bu tests/register_flow.py
    timeout 60 "$python" -Bu tests/compare_flow.py
    timeout 60 "$python" -Bu tests/proposal_flow.py
    timeout 60 "$python" -Bu tests/guard_flow.py
    timeout 100 "$python" -Bu tests/turn_flow.py
    timeout 180 "$python" -Bu tests/rescue_flow.py
    timeout 90 "$python" -Bu tests/reply_flow.py
    timeout 90 "$python" -Bu tests/open_failure_flow.py
fi

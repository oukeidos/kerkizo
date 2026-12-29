"""Run the GTK comparison and handoff scenario in separate locale processes."""

import runpy
import subprocess
import sys
from pathlib import Path

from kerkizo import i18n, turns


def check_busy(unit):
    from kerkizo.editor.diagnostics import describe

    try:
        turns.EditorTurn(unit, unit.parent / "second-cache")
    except ValueError as error:
        assert str(error) == turns.busy_message()
        assert describe(error) == i18n.tr(
            "Another editor holds the lock. Save and close the episode or run finish."
        )
    else:
        raise AssertionError("A second process acquired a busy episode")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        from io_meter import sandbox
        from recovery import make

        with sandbox() as root:
            unit = make(root)
            owner = turns.EditorTurn(unit, root / "first-cache")
            owner.ready()
            before = turns.read(unit)
            try:
                for code in i18n.LANGUAGES:
                    subprocess.run(
                        [sys.executable, "-B", __file__, code, unit], check=True
                    )
                    assert turns.read(unit) == before
            finally:
                owner.close()
    else:
        i18n.configure(sys.argv[1])
        print("Review in", i18n.language, flush=True)
        check_busy(Path(sys.argv[2]))
        runpy.run_path(
            str(Path(__file__).with_name("result_flow.py")), run_name="__main__"
        )

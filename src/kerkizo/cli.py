import json
import subprocess
import sys
import time

from . import i18n, inspection
from .api import core
from .formats import encode
from .i18n import tr


def handoff_progress(args):
    last = 0
    previous = ""

    def emit(message):
        nonlocal last, previous
        now = time.monotonic()
        stage = message.split(" · ", 1)[0]
        if previous != stage or now - last >= 0.2:
            print(
                json.dumps({"progress": message}, ensure_ascii=False),
                file=sys.stderr,
                flush=True,
            )
            previous, last = stage, now

    task = inspection.Inspection(emit)
    with inspection.tracking(task):
        result = core(*args)
    emit(tr("Check complete"))
    return result


def main():
    args = sys.argv[1:] or ["help"]
    try:
        # Parse only a leading option. Command arguments can be arbitrary text.
        choice = None
        if args[0] == "--ui-lang" or args[0].startswith("--ui-lang="):
            flag = args.pop(0)
            value = (
                flag.split("=", 1)[1] if "=" in flag else args.pop(0) if args else ""
            )
            choice = i18n.option(value)
            if choice not in i18n.OPTIONS:
                raise ValueError(
                    tr("Choose an interface language · {options}").format(
                        options=", ".join(i18n.OPTIONS)
                    )
                )
            i18n.configure(choice)
            args = args or ["help"]
        if args[0] == "editor":
            from .editor.launcher import main as editor

            return editor((["--ui-lang", choice] if choice else []) + args[1:])
        try:
            if args[0] == "handoff" and len(args) >= 3 and args[-1] == "--progress":
                result = handoff_progress(args[:-1])
            else:
                result = core(*args)
        except KeyboardInterrupt:
            if args[0] != "handoff":
                raise
            print(
                json.dumps({"error": tr("Read canceled")}, ensure_ascii=False),
                file=sys.stderr,
            )
            return 130
        sys.stdout.buffer.write(encode(result))
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        OSError,
        ArithmeticError,
        subprocess.SubprocessError,
        ImportError,
    ) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    return 0

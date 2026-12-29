"""Run a media job in a private temporary directory and retain its diagnostics."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .formats import digest
from .i18n import tr
from .review import page


def publish(source, destination, status):
    if source.is_symlink() or not source.is_dir():
        raise ValueError(tr("The diagnostics folder changed"))
    discarded = {}
    for path in sorted(source.rglob("*")):
        name = path.relative_to(source)
        if path.name == ".env" or path.name.startswith(".env."):
            raise ValueError(tr("Keep personal settings out of the diagnostics folder"))
        if path.is_symlink():
            raise ValueError(
                tr("Symbolic link in diagnostics · {file}").format(file=name)
            )
        if path.is_dir():
            continue
        if not path.is_file():
            raise ValueError(tr("Not a regular file · {file}").format(file=name))
        if path.suffix.lower() in {".wav", ".mp4"}:
            discarded[str(name)] = dict(bytes=path.stat().st_size, sha256=digest(path))
            continue
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with path.open("rb") as src, target.open("xb") as out:
            if path.suffix.lower() == ".html":
                out.write(page(src.read(), target.parent))
            else:
                shutil.copyfileobj(src, out)
    with (destination / "scratch.json").open("x") as log:
        json.dump(dict(exit=status, temporary=discarded), log, indent=2)


def run(destination, command):
    destination.mkdir(parents=True)
    work = Path(tempfile.mkdtemp(prefix="kerkizo-", dir="/tmp"))
    artifacts = work / "artifacts"
    artifacts.mkdir()
    env = dict(
        os.environ,
        TMPDIR=str(work),
        KERKIZO_TMP=str(work),
        KERKIZO_ARTIFACTS=str(artifacts),
        # Existing diagnostic scripts still read the original names.
        SUBWORK_TMP=str(work),
        SUBWORK_ARTIFACTS=str(artifacts),
    )
    status = None
    try:
        status = subprocess.run(command, env=env).returncode
        return status if status >= 0 else 128 - status
    finally:
        try:
            publish(artifacts, destination, status)
        except BaseException:
            print(
                tr(
                    "Could not save diagnostics. Temporary folder retained · {path}"
                ).format(path=work),
                file=sys.stderr,
            )
            raise
        shutil.rmtree(work)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("diagnostics", type=Path)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if not args.command:
        parser.error(tr("A command is required"))
    sys.exit(run(args.diagnostics, args.command))

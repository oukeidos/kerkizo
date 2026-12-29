"""Resolve the interface language before loading GTK and editor labels."""

import argparse
import os

from .. import i18n
from . import local


def main(argv=None):
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("--ui-lang", type=i18n.option, choices=i18n.OPTIONS)
    args, _ = parser.parse_known_args(argv)
    i18n.configure(
        args.ui_lang
        or os.environ.get("KERKIZO_UI_LANG")
        or i18n.preference(local.read())
    )
    from .app import main as run

    return run(argv)

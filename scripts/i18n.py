"""Check all application messages against their sources and compiled catalogs."""

import argparse
import ast
import gettext
import io
import json
import subprocess
from collections import Counter
from pathlib import Path
from string import Formatter

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "kerkizo"


def extract():
    entries = {}
    for path in sorted([*PACKAGE.rglob("*.py"), *(ROOT / "examples").glob("*.py")]):
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            count = {"tr": 1, "plural": 2}.get(node.func.id)
            if not count:
                continue
            ids = tuple(ast.literal_eval(arg) for arg in node.args[:count])
            if entries.setdefault(ids[0], ids) != ids:
                raise ValueError(f"Conflicting plural forms: {ids}")
    return entries


def fields(message):
    return Counter(
        (name, spec, conversion)
        for _, name, spec, conversion in Formatter().parse(message)
        if name is not None
    )


def template(entries):
    out = ['msgid ""\nmsgstr "Content-Type: text/plain; charset=UTF-8\\n"']
    for message, ids in sorted(entries.items()):
        block = ["#, python-brace-format"] if fields(message) else []
        block.append("msgid " + json.dumps(message, ensure_ascii=False))
        if len(ids) == 2:
            block.append("msgid_plural " + json.dumps(ids[1], ensure_ascii=False))
            block.extend(['msgstr[0] ""', 'msgstr[1] ""'])
        else:
            block.append('msgstr ""')
        out.append("\n".join(block))
    return "\n\n".join(out) + "\n"


def check(code, entries, build):
    source = ROOT / "po" / f"{code}.po"
    target = PACKAGE / "locale" / code / "LC_MESSAGES" / "kerkizo.mo"
    raw = subprocess.check_output(["msgfmt", "--check", "-o", "-", source])
    translations = gettext.GNUTranslations(io.BytesIO(raw))
    # GNUTranslations keys consist of the msgid and, for plurals, the form index.
    actual = set()
    for key, text in translations._catalog.items():
        if not key:
            continue
        name = key[0] if isinstance(key, tuple) else key
        actual.add(name)
        if not text or fields(name) != fields(text):
            raise ValueError(f"{code}: invalid translation of {name!r}")
    if actual != set(entries):
        raise ValueError(f"{code}: message mismatch {actual ^ set(entries)}")
    if build:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
    with target.open("rb") as f:
        if gettext.GNUTranslations(f)._catalog != translations._catalog:
            raise ValueError(f"{code}: out-of-date compiled messages")
    print(code, len(actual), "messages OK")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true")
    build = parser.parse_args().build
    entries = extract()
    pot = ROOT / "po" / "kerkizo.pot"
    if build:
        pot.write_text(template(entries))
    if pot.read_text() != template(entries):
        raise ValueError("Out-of-date message template")
    for path in sorted(pot.parent.glob("*.po")):
        subprocess.run(["msgcmp", "--no-fuzzy-matching", path, pot], check=True)
        check(path.stem, entries, build)


if __name__ == "__main__":
    main()

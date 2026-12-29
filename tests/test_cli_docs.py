"""Keep documented CLI names, product schema and guide links in sync."""

import re
from pathlib import Path

from kerkizo.api import core
from kerkizo.formats import schema_raw

ROOT = Path(__file__).resolve().parents[1]


def test_reference():
    cmds = core("help", "--json")["commands"]
    reference = (ROOT / "docs/cli-reference.md").read_text()
    assert {m.split()[0] for m in re.findall(r"^\| `([^`]+)`", reference, re.M)} == set(
        cmds
    )
    assert cmds == core("capabilities")["commands"]
    assert {
        "track_roles",
        "track_visibility",
        "compare_tracks",
        "adopt",
        "offers_v1",
        "composition_v1",
    } <= set(core("capabilities")["features"])
    assert (
        cmds["offer"]["effect"] == "project" and cmds["compose"]["effect"] == "new_file"
    )
    assert (
        cmds["add-track"]["effect"] == "project" and cmds["pending"]["effect"] == "read"
    )
    assert schema_raw == (ROOT / "schemas/v3.schema.json").read_bytes()


def test_documentation_links():
    """Every local link must work with just the product checkout."""
    pages = list(ROOT.glob("*.md"))
    for folder in ("docs", "examples", "schemas", "tests/fixtures"):
        pages.extend((ROOT / folder).rglob("*.md"))
    for path in pages:
        for target in re.findall(r"\]\(([^)]+)\)", path.read_text()):
            if target.startswith(("https://", "http://")):
                continue
            name, _, anchor = target.partition("#")
            dest = (path.parent / name).resolve() if name else path
            assert dest.is_relative_to(ROOT) and dest.exists(), (path, target)
            if anchor and dest.suffix == ".md":
                headings = re.findall(r"^#+ (.+)$", dest.read_text(), re.M)
                assert anchor in {
                    re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-")
                    for h in headings
                }, (path, target)

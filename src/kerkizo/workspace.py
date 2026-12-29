"""Create a standalone registry and the empty directories for a new project."""

import argparse
from pathlib import Path

from .i18n import tr


def create_unit(unit):
    unit.mkdir(parents=True)
    for folder in ("inputs", "reviews", "history", "state", "runs", "final"):
        (unit / folder).mkdir()


def create_project(project):
    project.mkdir(parents=True)
    (project / "references").mkdir()
    create_unit(project / "units/main")


def initialize(root):
    """Only initialize a new directory. Never replace an existing registry."""
    root.mkdir(parents=True)
    (root / "projects").mkdir()
    registry = root / "workspace.toml"
    registry.write_text('[workspace]\nprojects_dir = "projects"\n')
    return registry


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=tr("Create a new workspace for subtitle projects.")
    )
    parser.add_argument("directory", type=Path, help=tr("New workspace directory"))
    args = parser.parse_args()
    try:
        print(initialize(args.directory))
    except OSError as error:
        parser.error(str(error))

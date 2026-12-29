"""Build and validate an initial unit in a private staging workspace."""

import json
import re
import shutil
import tempfile
import tomllib
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

from ..document import replace_file
from ..formats import require, sha
from ..i18n import tr
from ..workspace import create_project
from .session import Session


def metadata(fields):
    return "".join(
        f"{k} = {json.dumps(v, ensure_ascii=False)}\n" for k, v in fields.items()
    )


def create(source, registry, pid, title, episode, edition, src, dst, roles):
    require(source.media and not source.unit, tr("Attach a video first"))
    require(
        registry.name == "workspace.toml" and not registry.is_symlink(),
        tr("Choose workspace.toml"),
    )
    require(
        all(
            re.fullmatch("[a-z0-9][a-z0-9-]{0,95}", s) for s in (pid, episode, edition)
        ),
        tr("Use lowercase Latin letters, digits and hyphens in IDs"),
    )
    require(
        title.strip() and src.strip() and dst.strip(), tr("Enter a title and languages")
    )
    registry = registry.resolve(strict=True)
    root = registry.parent
    raw = registry.read_bytes()
    cfg = tomllib.loads(raw.decode())
    workspace = cfg["workspace"]
    projects = root / workspace["projects_dir"]
    template = (
        root / workspace["project_template"]
        if "project_template" in workspace
        else None
    )
    require(
        projects.resolve() == root / "projects"
        and not projects.is_symlink()
        and (template is None or template.resolve() == root / "templates/project"),
        tr("Standard workspace required"),
    )
    entries = cfg.get("projects", {})
    dest = projects / pid
    require(
        pid not in entries
        and not dest.exists()
        and not dest.is_symlink()
        and all((root / r["path"]).resolve() != dest for r in entries.values()),
        tr("Project or path already registered"),
    )
    require(
        template is None
        or (
            not template.is_symlink()
            and not any(p.is_symlink() for p in template.rglob("*"))
        ),
        tr("Check template links"),
    )
    entry = f'\n[projects.{pid}]\npath = "projects/{pid}"\nlayout = "standard"\nread_only = false\n'
    updated = raw + entry.encode()
    tomllib.loads(updated.decode())
    projects.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=projects, prefix=".new-") as tmp:
        staging = Path(tmp)
        (staging / "workspace.toml").write_text(entry)
        project = staging / "projects" / pid
        if template is None:
            create_project(project)
        else:
            shutil.copytree(template, project)
        info = dict(
            id=pid,
            title=title,
            kind="film" if episode == "main" else "series",
            source_language=src,
            target_language=dst,
            external_processing="",
        )
        (project / "project.toml").write_text(
            metadata(info)
            + '\n[output]\nformat = "srt"\nencoding = "UTF-8"\n\n[production_tools]\n'
        )
        unit = project / "units" / episode
        if episode != "main":
            (project / "units/main").rename(unit)
        fingerprint = source.base["media_sha256"]
        media = dict(
            edition_id=edition,
            media_sha256=fingerprint,
            audio_index=source.audio,
            duration_ms=source.limit,
            path=str(source.media),
        )
        (unit / "inputs/media.toml").write_text(metadata(media))
        (unit / "inputs/manifest.md").write_text(
            "# " + tr("Input video") + "\n\n" + metadata(media)
        )
        source.promote(unit, roles, transfer=False)
        (unit / "state/STATUS.md").write_text(
            f"# {title} · {episode}\n\n{pid} / {edition} · "
            + tr("Audio {index}").format(index=source.audio)
            + "\n\n"
            + tr(
                "Initial snapshot registered. Check the tracks and review targets next."
            )
            + "\n"
        )
        require(not dest.exists() and not dest.is_symlink(), tr("Project path changed"))
        project.rename(dest)
        try:
            replace_file(registry, updated, sha(raw))
        except Exception:
            # Preserve the staged project if another writer took over the registry.
            if registry.read_bytes() == raw:
                dest.rename(project)
            raise
    target = dest / "units" / episode
    session = Session(SimpleNamespace(unit=target, media=None, audio=0))
    session.notes = deepcopy(source.notes)
    session.ui = deepcopy(source.ui)
    session.save()
    return target

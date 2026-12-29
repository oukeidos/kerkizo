"""Machine-local UI state. Never persist user files in the source tree."""

import fcntl
import json
import os
from pathlib import Path

from .. import i18n, turns
from ..document import replace_file
from ..formats import digest, encode, sha
from ..i18n import tr
from .rescue import state_dir


def config():
    return (
        Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        / "subwork"
        / "editor.json"
    )


def read():
    try:
        value = json.loads(config().read_bytes())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def subtitle_language():
    return read().get("language", "en")


def update(**kwargs):
    path = config()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    expected = digest(path) if path.exists() else None
    profile = read()
    profile.setdefault("ui_language", i18n.preference(profile))
    profile.update(kwargs)
    replace_file(path, encode(profile), expected)


def remember(session):
    target = session.unit or session.path or session.original or session.media
    if not target:
        return
    path = str(target.resolve())
    item = dict(
        path=path,
        unit=bool(session.unit),
        modified=int(target.stat().st_mtime) if target.exists() else 0,
        at=session.ui.get("at", 0),
        languages=[t["language"] for t in session.state["tracks"]],
    )
    recent = [r for r in read().get("recent", []) if r["path"] != path]
    update(recent=[item] + recent[:11])


def legacy_root():
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "subwork"


def draft_root():
    # Preserve distinct editor profiles without storing any input in the cache.
    profile = sha(os.fsencode(legacy_root().absolute()))
    return state_dir().parent / "drafts" / profile


def drafts():
    from itertools import chain

    seen = set()
    for path in chain(
        draft_root().glob("*/draft.json"),
        legacy_root().glob("*/draft.json"),
        state_dir().glob("*.draft"),
    ):
        try:
            raw = path.read_bytes()
            if path.suffix == ".draft":
                fingerprint, _, raw = raw.partition(b"\n")
                if sha(raw).encode() != fingerprint:
                    continue
            data = json.loads(raw)
            if not (info := data.get("recover")):
                continue
            if info.get("unit"):
                unit = Path(info["unit"])
                if unit in seen:
                    continue
                row = turns.read(unit)
                if row:
                    if turns.status(unit, row)["owner"] != "recovery" or row.get(
                        "journal"
                    ) != data.get("journal"):
                        continue
                elif data.get("journal"):
                    continue
                seen.add(unit)
            else:
                with path.with_name("active.lock").open("a") as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield path, info
        except (OSError, ValueError, AttributeError, KeyError, TypeError):
            continue


def preferences(language, zoom, pad, ui_language=None):
    import re

    if not re.fullmatch(r"[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]+)*", language):
        raise ValueError(tr("Language codes include ko, ja and en"))
    if not 1 <= int(zoom) <= 4000 or not 0 <= int(pad) <= 60000:
        raise ValueError(tr("Zoom 1–4000, loop padding 0–60000 ms"))
    if ui_language is not None and ui_language not in i18n.OPTIONS:
        raise ValueError("ui_language")
    extra = {} if ui_language is None else {"ui_language": ui_language}
    update(language=language, zoom=int(zoom), pad=int(pad), **extra)


def layout(editor):
    win = editor.win
    width, height = win.get_default_size()
    values = dict(maximized=win.is_maximized(), spectrum_height=editor.spectrum_height)
    if width > 0 and height > 0 and not win.is_fullscreen():
        values.update(width=width, height=height)
    if editor.player and editor.pane.get_position() > 0:
        values["pane"] = editor.pane.get_position()
    update(**values)

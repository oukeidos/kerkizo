"""Durable local turn identity. Volatile stat stamps guard a single read only."""

import os
import stat
from contextlib import contextmanager

from .formats import encode, require, sha
from .i18n import tr
from .store import inventory, patch_dir, revision, stamp, unchanged

PREFIX = "v2:"


def changed_message():
    return tr("Version or review changed during lock check. Retry.")


def identity(path, key):
    info = path.lstat()
    require((info.st_dev, info.st_ino) == key[:2], changed_message())
    mode = info.st_mode
    if stat.S_ISDIR(mode):
        return ["dir", *key[:2]]
    require(stat.S_ISREG(mode), changed_message())
    with open(
        path,
        "rb",
        opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW | os.O_NONBLOCK),
    ) as f:
        st = os.fstat(f.fileno())
        require(
            stat.S_ISREG(st.st_mode) and (st.st_dev, st.st_ino) == key[:2],
            changed_message(),
        )
        raw = f.read()
    require(len(raw) == key[2], changed_message())
    return ["file", *key[:2], sha(raw)]


def digest(u, files, *, legacy):
    body = sorted((str(p.relative_to(u)), value) for p, value in files.items())
    return ("" if legacy else PREFIX) + sha(encode(body))


def capture(u, plan=None):
    """Read one coherent membership and byte set, including the original snapshot."""
    ptr = u / "state/current.txt"
    members = inventory(u)
    files = members.copy()
    require(stat.S_ISREG(ptr.lstat().st_mode), changed_message())
    pointer = ptr.read_bytes()
    rid = pointer.decode().strip()
    current = revision(u, rid) / "snapshot.json"
    files[current] = stamp(current)
    if plan:
        origin = revision(u, plan["base"]["revision_id"]) / "snapshot.json"
        files[origin] = stamp(origin)
        if current != origin:
            patch = plan["patch"]
            require(patch and rid == patch["next_revision_id"], changed_message())
            path = patch_dir(u, patch["patch_id"]) / "patch.json"
            files[path] = stamp(path)
    values = {p: identity(p, key) for p, key in files.items()}
    require(values[ptr][-1] == sha(pointer), changed_message())
    if not unchanged(files) or inventory(u) != members:
        # One pure re-read. Never retry publication or accept a different identity.
        newer = inventory(u)
        require(newer.keys() == members.keys(), changed_message())
        files = {p: stamp(p) for p in values}
        require(
            values == {p: identity(p, key) for p, key in files.items()}
            and unchanged(files)
            and inventory(u) == newer,
            changed_message(),
        )
    if plan:
        guard = plan["guard"]
        for name, expected in guard.get("pins", {}).items():
            require(values.get(u / name) == expected, changed_message())
        if current == origin:
            require(
                guard["pointer"]
                == (values[ptr] if "pins" in guard else list(files[ptr])),
                changed_message(),
            )
        else:
            require(
                values[path][-1] == sha(encode(patch))
                and pointer == (rid + "\n").encode(),
                changed_message(),
            )
            if "pins" in guard:
                require(
                    all(
                        str(p.relative_to(u)) in guard["pins"]
                        for p in (ptr, current, path)
                    ),
                    changed_message(),
                )
            for p in (current, path):
                del values[p], files[p]
    return files, values


def basis(u, reference=None, *, upgrade=False):
    try:
        (u / "state/current.txt").lstat()
    except FileNotFoundError:
        return None
    stamps, values = capture(u)
    # Match old records exactly. Upgrade from the same read, never a second scan.
    if reference is not None and not reference.startswith(PREFIX):
        old = digest(u, stamps, legacy=True)
        if not upgrade:
            return old
        require(old == reference, changed_message())
    result = digest(u, values, legacy=False)
    if upgrade and reference.startswith(PREFIX):
        require(result == reference, changed_message())
    return result


def outputs(u, plan):
    root = u / "reviews"
    replies = list(plan["replies"])
    if plan["comments"]:
        question, response = plan["comments"]
        yield root / question["request_id"] / "request.json", question
        replies.append(response)
    for reply in replies:
        yield (
            root / reply["request_id"] / "responses" / (reply["response_id"] + ".json"),
            reply,
        )


def remaining(u, plan, stamps, values, guard):
    """Retain pre-existing directories. Old guards excluded all output ancestors."""
    legacy = "pins" not in guard
    files = stamps if legacy else values
    for path, expected in outputs(u, plan):
        if path in files:
            require(values[path][-1] == sha(encode(expected)), changed_message())
            require(
                legacy or str(path.relative_to(u)) in guard["pins"], changed_message()
            )
            del files[path]
        parent = path.parent
        while parent.is_relative_to(u / "reviews"):
            name = str(parent.relative_to(u))
            if legacy or name in guard["created"]:
                if parent in files:
                    require(legacy or name in guard["pins"], changed_message())
                    del files[parent]
            parent = parent.parent
    del files[u / "state/current.txt"]
    return digest(u, files, legacy=legacy)


def start(u, plan, base):
    stamps, files = capture(u)
    require(
        digest(u, files, legacy=False) == base,
        tr("External change. Keep the draft and reopen."),
    )
    created = sorted(
        {
            str(p.relative_to(u))
            for path, _ in outputs(u, plan)
            for p in path.parents
            if p.is_relative_to(u / "reviews") and p not in files
        }
    )
    guard = dict(pointer=files[u / "state/current.txt"], pins={}, created=created)
    guard["remaining"] = remaining(u, plan, stamps, files, guard)
    return guard


def prepare_directories(u, plan, writes, checkpoint):
    """Pin new review directories before any temporary file can fail."""
    guard = plan["guard"]
    planned = set(guard["created"]) - guard["pins"].keys()
    added = {}
    try:
        # Use validated destinations, never paths supplied by a recovery record.
        # A new request precedes its responses in the publication order.
        for folder in dict.fromkeys(path.parent for path, _ in writes):
            name = str(folder.relative_to(u))
            if name in planned:
                folder.mkdir()  # Refuse a directory created by another writer.
                added[name] = identity(folder, stamp(folder))
    finally:
        if added:
            guard["pins"] = guard["pins"] | added
            checkpoint()


@contextmanager
def pin(u, plan, path, tmp, checkpoint):
    """Record identities before publication so a restart can verify even identical bytes."""
    guard = plan["guard"]
    previous = guard["pins"]
    for folder in path.parents:
        if not folder.is_relative_to(u / "reviews"):
            break
        name = str(folder.relative_to(u))
        if name in previous:
            require(
                previous[name] == identity(folder, stamp(folder)), changed_message()
            )
    pins = dict(previous)
    pins[str(path.relative_to(u))] = identity(tmp, stamp(tmp))
    if path == u / "state/current.txt":
        patch = plan["patch"]
        for p in (
            revision(u, patch["next_revision_id"]) / "snapshot.json",
            patch_dir(u, patch["patch_id"]) / "patch.json",
        ):
            pins[str(p.relative_to(u))] = identity(p, stamp(p))
    guard["pins"] = pins
    try:
        checkpoint()
        # The durable checkpoint can take time. Do not overwrite a replacement.
        if path == u / "state/current.txt":
            require(identity(path, stamp(path)) == guard["pointer"], changed_message())
    except Exception:
        guard["pins"] = previous
        raise
    try:
        yield
    except OSError:
        # Only a failed rename/link proves that this output was never published.
        # Keep already created directories and all previous output identities.
        guard["pins"] = previous
        checkpoint()
        raise


def can_resume(u, plan):
    try:
        guard = plan["guard"]
        require(
            ("pins" in guard) == guard["remaining"].startswith(PREFIX),
            changed_message(),
        )
        return guard["remaining"] == remaining(u, plan, *capture(u, plan), guard)
    except (AttributeError, KeyError, TypeError, OSError, ValueError):
        return False

"""Local unit ownership. Transitions and publications share store.unit_lock."""

import fcntl
import os
import secrets
from contextlib import contextmanager
from pathlib import Path

from .formats import encode, parse, require, sha, uid
from .i18n import tr
from .turn_proof import basis, can_resume, start


def busy_message():
    return tr(
        "Another editor holds the lock. Save and close the episode or run finish."
    )


def recovery_message():
    return tr("Recovery pending. Reopen this episode in the editor to check the draft.")


def stale_message():
    return tr("Editing lock changed. Check the latest version and lock.")


def marker(u):
    return u / "state/.subwork-turn.json"


def read(u, *, locked=False):
    try:
        row = parse(marker(u).read_bytes())
    except FileNotFoundError:
        return None
    require(
        isinstance(row, dict) and row.get("owner") in ("editor", "agent"),
        stale_message(),
    )
    # A failed first read may leave a reservation if the short lock was busy.
    # Only a new window before draft access has this flag. Never reap a live one.
    if row["owner"] == "editor" and row.get("opening") is True:
        try:
            fd = hold(u)
        except ValueError:
            return row
        try:
            if locked:
                clear(u)
            return None
        finally:
            os.close(fd)
    return row


def put(u, row):
    from .store import persist

    persist(marker(u), encode(row), replace=True)


def clear(u):
    marker(u).unlink()
    fd = os.open(u / "state", os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def hold(u):
    # A live editor cannot be displaced by deleting/replacing its marker.
    fd = os.open(u, os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        raise ValueError(busy_message()) from None
    return fd


def agent_token():
    token = os.getenv("KERKIZO_TURN")
    legacy = os.getenv("SUBWORK_TURN")
    if token is None:
        return legacy
    require(
        legacy is None or legacy == token, tr("KERKIZO_TURN and SUBWORK_TURN differ.")
    )
    return token


def auth(row, token):
    return bool(token and secrets.compare_digest(row["proof"], sha(token.encode())))


def status(u, row):
    if not row:
        return dict(owner="free")
    result = dict(owner=row["owner"], id=row["id"])
    if row["owner"] == "editor":
        try:
            os.close(hold(u))
            result["owner"] = "recovery"
        except ValueError:
            pass
    return result


def command(op, path, confirm=None):
    from .store import unit, unit_lock

    u = Path(path).resolve(strict=True)
    unit(u, recorded=True)
    with unit_lock(u):
        row = read(u, locked=True)
        current = status(u, row)
        if op == "turn":
            return current
        if op == "begin":
            require(
                not row,
                recovery_message()
                if current["owner"] == "recovery"
                else busy_message(),
            )
            os.close(hold(u))
            token = secrets.token_urlsafe(32)
            row = dict(
                owner="agent", id=uid(), proof=sha(token.encode()), base=basis(u)
            )
            put(u, row)
            return dict(status(u, row), token=token)
        require(row and row["owner"] == "agent", stale_message())
        if op == "finish":
            require(auth(row, agent_token()), stale_message())
            require(
                row["base"] == basis(u, row["base"]),
                tr("External change. Check the latest version."),
            )
        else:
            require(op == "reclaim" and confirm == row["id"], stale_message())
        clear(u)
        return dict(owner="free")


class EditorTurn:
    def __init__(self, u, cache, *, confirming=False):
        from .store import unit_lock

        self.u = u
        self.token = secrets.token_urlsafe(32)
        self.fd = None
        with unit_lock(u):
            row = read(u, locked=True)
            fingerprint = sha(os.fsencode(cache.resolve()))
            require(not confirming or row, stale_message())
            require(not row or row["owner"] == "editor", busy_message())
            fd = hold(u)
            try:
                self.previous = row
                self.cache = fingerprint
                self.journal = (row or {}).get("journal") or uid()
                if not row:
                    put(u, dict(self.record(basis(u)), opening=True))
                self.fd = fd
            except BaseException:
                os.close(fd)
                raise

    def record(self, base):
        return dict(
            owner="editor",
            id=uid(),
            proof=sha(self.token.encode()),
            cache=self.cache,
            journal=self.journal,
            base=base,
        )

    def ready(self):
        from .store import unit_lock

        if self.previous:
            return  # Only resume() can replace a pre-existing recovery record.
        with unit_lock(self.u):
            row = check(self.u, self)
            require(
                row.get("opening") and row["base"] == basis(self.u), stale_message()
            )
            del row["opening"]
            put(self.u, row)

    def resume(self, expected):
        from .store import unit_lock

        # Keep the old marker intact while inspecting, including on cancellation.
        with unit_lock(self.u):
            require(
                self.fd is not None and read(self.u) == self.previous, stale_message()
            )
            current = basis(self.u, expected, upgrade=True)
            require(current is not None, stale_message())
            put(self.u, self.record(current))

    def close(self):
        from .store import unit_lock

        if self.fd is None:
            return
        with unit_lock(self.u):
            row = read(self.u)
            require(row and auth(row, self.token), stale_message())
            clear(self.u)
            self.detach()
            from contextlib import suppress

            from .editor.rescue import journal_path

            with suppress(OSError):
                journal_path(self).unlink()

    def detach(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def __del__(self):
        self.detach()


def check(u, editor=None, *, human=False, locked=False):
    row = read(u, locked=locked)
    token = agent_token()
    if editor is not None:
        require(
            row
            and row["owner"] == "editor"
            and editor.fd is not None
            and auth(row, editor.token),
            stale_message(),
        )
    elif row:
        if row["owner"] == "editor":
            raise ValueError(
                recovery_message()
                if status(u, row)["owner"] == "recovery"
                else busy_message()
            )
        require(not human and auth(row, token), busy_message())
    else:
        require(token is None, stale_message())
        os.close(hold(u))
    return row


def verify_base(u, base, plan=None):
    if base != basis(u, base):
        # Disk exhaustion can also prevent advancing the marker. Accept only
        # changes proven by this batch's pinned outputs and unchanged remainder.
        guard = (plan or {}).get("guard", {})
        require(
            "pins" in guard and guard.get("start") == base and can_resume(u, plan),
            tr("External change. Keep the draft and reopen."),
        )
    elif plan is not None:
        require(
            can_resume(u, plan),
            tr("Version changed. Inspect the interrupted save."),
        )


@contextmanager
def writing(u, op, editor, plan=None):
    # Called under the short writer lock. Idle one-shot calls own that lock
    # through publication. A token is never silently downgraded to one-shot.
    row = check(u, editor, human=op == "editor-save", locked=True)
    if row:
        require(not row.get("opening"), stale_message())
        if plan is not None and "guard" not in plan:
            plan["guard"] = start(u, plan, row["base"])
        else:
            verify_base(u, row["base"], plan)
    if plan is not None:
        plan["guard"]["start"] = row["base"]

    def advance():
        require(read(u) == row, stale_message())
        latest = basis(u)
        if row["base"] != latest:
            put(u, dict(row, base=latest))

    try:
        yield
    except OSError:
        # Do not refresh a failed writer's lease on unrelated changes.
        if plan is not None and can_resume(u, plan):
            advance()
        raise
    if row:
        if plan is not None and "pins" in plan["guard"]:
            require(
                can_resume(u, plan),
                tr("Version changed during save. Keep the draft and reopen."),
            )
        advance()


def destination(path):
    path = Path(path)
    require(not path.is_symlink(), tr("Cannot save to a symbolic link"))
    path = path.resolve()
    for u in path.parents:
        if u.parent.name == "units" and (u.parent.parent / "project.toml").is_file():
            return path, u
    return path, None


def output_path(path, source=None):
    """Independent documents and already guarded composition outputs."""
    path, u = destination(path)
    require(
        u is None or (u == source and path.is_relative_to(u / "exports")),
        tr("Choose a file outside the episode. Use exports for renders inside it."),
    )
    return path


@contextmanager
def new_file(path, editor_turn=None):
    """A work export inside a unit participates in the same writer protocol."""
    from .store import unit, unit_lock

    path, u = destination(path)
    if u is None:
        with path.open("xb") as file:
            yield file
        return
    require(
        path.relative_to(u).parts[0] in ("runs", "exports"),
        tr("Export outside the episode or to its runs or exports folder."),
    )
    unit(u)
    with unit_lock(u), writing(u, "export", editor_turn), path.open("xb") as file:
        yield file

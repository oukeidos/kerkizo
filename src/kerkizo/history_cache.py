"""Private, disposable index of verified history for local CLI invocations.

The history and validation indexes contain no subtitle text or executable data.
The complete read set must have identical device, inode, ctime, mtime and
size. Changes, missing metadata or a different verifier force a fresh walk.
Read-only queries can also reuse validation of byte-identical v3 documents.
No project data is read from the index in place of the original bytes.
"""

import json
import os
import stat
import sys
import tempfile
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from importlib.metadata import version
from pathlib import Path

from . import inspection
from .environment import full_verify
from .formats import document, schema_raw, sha
from .i18n import tr

# Invalidate across verifier upgrades, including changes in editable installs.
VERSION = sha(
    schema_raw
    + repr((sys.version, version("jsonschema"), version("referencing"))).encode()
    + b"".join(
        Path(__file__).with_name(name + ".py").read_bytes()
        for name in (
            "output_review",
            "presentation",
            "bulk",
            "formats",
            "store",
            "history_cache",
            "rounds",
            "registration",
            "catalog",
            "adoption",
            "offers",
            "edit",
            "impact",
            "archival",
            "quality",
        )
    )
)


def private_root(exclude):
    root = (
        Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
        / "subwork"
        / "verified"
    )
    if not root.is_absolute() or (
        exclude is not None and root.resolve().is_relative_to(exclude)
    ):
        raise ValueError("nonlocal verification index")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = root.stat()
    if st.st_uid != os.getuid() or st.st_mode & 0o077 or root.is_symlink():
        raise ValueError("unsafe verification directory")
    return root


def location(u):
    return private_root(u.parent.parent) / (sha(str(u).encode()) + ".idx")


def _read_index(path):
    st = path.lstat()
    if st.st_uid != os.getuid() or st.st_mode & 0o077 or not stat.S_ISREG(st.st_mode):
        raise ValueError("unsafe verification index")
    checksum, payload = path.read_bytes().split(b"\n", 1)
    if sha(payload).encode() != checksum:
        raise ValueError("damaged verification index")
    return payload


def _replace(path, payload):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(sha(payload).encode() + b"\n" + payload)
            f.flush()
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


# Only the digest of the document kind and exact validated bytes is retained.
# Requests, responses, patches and snapshots cannot vouch for each other.
_LIMIT = 4096
_proofs = ContextVar("document_proofs", default=None)


def _read_proofs(path, header):
    try:
        if path.lstat().st_size > 65 + len(header) + 32 * _LIMIT:
            return {}
        payload = _read_index(path)
        if payload.startswith(header) and (len(payload) - len(header)) % 32 == 0:
            return dict.fromkeys(
                payload[i : i + 32] for i in range(len(header), len(payload), 32)
            )
    except (ValueError, OSError):
        pass
    return {}


@contextmanager
def document_proofs(u, query):
    try:
        path = None if full_verify() else location(u).with_suffix(".proof")
    except (ValueError, OSError):
        path = None
    if path is None:
        token = _proofs.set(None)
        try:
            yield
        finally:
            _proofs.reset(token)
        return
    header = bytes.fromhex(VERSION + path.stem)
    previous = _read_proofs(path, header)
    recent = {}
    token = _proofs.set((previous if query else {}, recent))
    try:
        yield
        if recent.keys() - previous.keys():
            # Bounded, private, disposable. Never publish after a failed command.
            for key in recent:
                previous.pop(key, None)
                previous[key] = None
            try:
                _replace(path, header + b"".join(list(previous)[-_LIMIT:]))
            except (ValueError, OSError):
                pass
    finally:
        _proofs.reset(token)


def _key(kind, fingerprint):
    return bytes.fromhex(sha((kind + ":" + fingerprint).encode()))


def matches(kind, fingerprint):
    proof = _proofs.get()
    return proof is not None and _key(kind, fingerprint) in proof[0]


def confirmed(kind, fingerprint):
    proof = _proofs.get()
    if proof is not None:
        proof[1][_key(kind, fingerprint)] = None


def checked_patch(raw):
    fingerprint = sha(raw)
    if matches("patch", fingerprint):
        return json.loads(raw)
    patch = document(raw, "patch")
    confirmed("patch", fingerprint)
    return patch


def restore(u, unchanged):
    try:
        path = location(u)
        payload = _read_index(path)
        version, unit, start, files, ids, ever, revs = json.loads(payload)
        if version != VERSION or unit != path.stem:
            return
        proof = {u / name: tuple(key) for name, key in files}
        if not unchanged(proof):
            return
        patches = []
        for pid in ids:
            inspection.report(
                tr("Verifying history · {current}/{total}").format(
                    current=len(patches), total=len(ids)
                )
            )
            file = u / "history/patches" / pid / "patch.json"
            if file not in proof:
                return
            patches.append(checked_patch(file.read_bytes()))
        if unchanged(proof):
            return start, proof, patches, set(ever), set(revs)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return


@lru_cache(maxsize=4096)
def _relative(file, unit):
    # Paths in the verified prefix are reused on each consecutive save.
    return str(file.relative_to(unit))


def remember(u, entry):
    start, proof, patches, ever, revs = entry
    try:
        path = location(u)
        payload = json.dumps(
            [
                VERSION,
                path.stem,
                start,
                [(_relative(f, u), v) for f, v in proof.items()],
                [p["patch_id"] for p in patches],
                sorted(ever),
                sorted(revs),
            ],
            separators=(",", ":"),
        ).encode()
        _replace(path, payload)
    except (ValueError, OSError):
        pass

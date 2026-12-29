"""Disposable private spectrogram indices. No paths or raw audio on disk."""

import hashlib
import os
import tempfile
from pathlib import Path

import numpy as np

from ..formats import digest
from ..store import stamp

VERSION = b"peaks-5ms-v1"
LIMIT = 128


def token(key, limit):
    media, *params = key
    if not params[2]:
        params[2] = digest(media)
    identity = stamp(media), params, limit
    return hashlib.sha256(VERSION + repr(identity).encode()).hexdigest()


def directory():
    return (
        Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
        / "subwork"
        / "spectrum"
    )


def read(name, width):
    try:
        path = directory() / name
        with path.open("rb") as f:
            raw = f.read(33 + 342 * width)
        if (
            len(raw) != 32 + 342 * width
            or hashlib.sha256(name.encode() + raw[32:]).digest() != raw[:32]
        ):
            return None
        return np.frombuffer(raw, np.uint8, offset=32).reshape(342, width)
    except OSError:
        return None


def store(name, indices):
    try:
        root = directory()
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        raw = indices.tobytes()
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as f:
            path = Path(f.name)
            f.write(hashlib.sha256(name.encode() + raw).digest())
            f.write(raw)
        path.replace(root / name)
        files = [
            p
            for p in root.iterdir()
            if len(p.name) == 64 and all(c in "0123456789abcdef" for c in p.name)
        ]
        if len(files) > LIMIT:
            for p in sorted(files, key=lambda p: p.stat().st_mtime_ns)[:-LIMIT]:
                p.unlink(missing_ok=True)
    except OSError:
        pass

"""A local proof of a previous complete media scan, independent of subtitle history."""

import hashlib
import os

from . import history_cache, inspection
from .formats import require, sha
from .i18n import tr

BLOCK = 64 * 1024


def changed_message():
    return tr("File changed during media check. Retry.")


def stamp(path):
    st = path.stat()
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def location(media, exclude):
    root = history_cache.private_root(exclude)
    return root / (sha(os.fsencode(media)) + ".media")


def sample(media, key):
    size = key[2]
    h = hashlib.sha256()
    with media.open("rb", buffering=0) as f:
        for offset in sorted({0, max(0, (size - BLOCK) // 2), max(0, size - BLOCK)}):
            f.seek(offset)
            raw = f.read(BLOCK)
            require(len(raw) == min(size, BLOCK), "short media sample")
            h.update(raw)
    return h.digest()


def fingerprint(media, key, scan, *, full=False, exclude=None):
    """Only a complete read may seed the cache. Never reuse on a failed stat check."""
    try:
        path = location(media, exclude)
    except (OSError, ValueError):
        path = None
    if path is not None:
        inspection.report(tr("Comparing file metadata and fingerprint samples"))
        header = hashlib.sha256(
            b"media-v1" + os.fsencode(media) + repr(key).encode() + sample(media, key)
        ).digest()
        require(key == stamp(media), changed_message())
        if not full:
            try:
                if path.lstat().st_size == 65 + 64:
                    payload = history_cache._read_index(path)
                    if len(payload) == 64 and payload[:32] == header:
                        return payload[32:].hex()
            except (OSError, ValueError):
                pass
    value = scan(media)
    require(key == stamp(media), changed_message())
    if path is not None:
        try:
            history_cache._replace(path, header + bytes.fromhex(value))
        except (OSError, ValueError):
            pass
    return value

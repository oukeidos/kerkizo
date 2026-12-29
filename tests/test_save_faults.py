import errno
import os
from pathlib import Path

import pytest
from recovery import current, make
from test_project_save import edit, session

from kerkizo.api import core
from kerkizo.document import replace_file
from kerkizo.formats import digest


@pytest.mark.parametrize("failure", [errno.ENOSPC, errno.EACCES, errno.EIO])
@pytest.mark.parametrize("target", ["draft", "user", "project"])
def test_storage_failure(monkeypatch, tmp_path, target, failure):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    s = session(u)
    edit(s)
    dest = tmp_path / "old.srt"
    dest.write_bytes(b"old")
    before = s.file.read_bytes()
    version = current(u)
    s.ui["note"] = "Follow-up draft"
    original = os.fsync
    hit = []

    def fail(fd):
        path = Path(os.readlink("/proc/self/fd/" + str(fd)))
        if target != "project" or path.is_relative_to(u / "history"):
            hit.append(path.name)
            raise OSError(failure, os.strerror(failure))
        original(fd)

    with monkeypatch.context() as m:
        m.setattr(os, "fsync", fail)
        with pytest.raises(OSError) as err:
            if target == "draft":
                s.save()
            elif target == "user":
                replace_file(dest, b"new", digest(dest))
            else:
                s.commit()
        assert hit and err.value.errno == failure
    assert current(u) == version
    assert dest.read_bytes() == b"old"
    if target == "draft":
        assert s.file.read_bytes() == before
    assert not list(s.cache.glob(".draft-*"))
    assert not list(u.rglob(".save-*"))
    assert s.commit()
    assert len(core("history", u)) == 1


def test_deleted_revision_track(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    s = session(u)
    edit(s)
    old = current(u)
    before = s.file.read_bytes()
    (old.parent / "tracks/ko.srt").unlink()
    with pytest.raises(OSError):
        s.commit()
    assert current(u) == old and s.file.read_bytes() == before

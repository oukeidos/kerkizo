"""Compare existing fixture reads, race writers and simulate a local sync reader."""

import fcntl
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from io_meter import Meter, emit, sandbox
from recovery import make

from kerkizo.api import core
from kerkizo.document import replace_file
from kerkizo.formats import digest
from kerkizo.store import inventory as fingerprint

ROOT = Path(__file__).resolve().parent / "fixtures/v3"


def read(root):
    return [
        (str(p.relative_to(root)), digest(p))
        for p in sorted(root.rglob("*"))
        if p.is_file()
    ]


def writer(path, expected, content):
    print("ready", flush=True)
    assert sys.stdin.readline().strip() == "go"
    try:
        replace_file(path, content.encode(), expected)
    except ValueError as exc:
        assert "External change" in str(exc)
        return
    raise SystemExit(10)


def scan(folder):
    print("ready", flush=True)
    while not (folder / "stop").exists():
        for p in folder.glob("*.subwork"):
            data = p.read_bytes()
            assert len(data) == 1048576 and data == data[:1] * len(data)
        time.sleep(0.002)


def bench():
    m = Meter()
    with sandbox() as root:
        copy = root / "copy"
        shutil.copytree(ROOT, copy)
        ref = read(ROOT)
        emit(
            files=len(ref),
            device_equal=ROOT.stat().st_dev == root.stat().st_dev,
            sha=[x[1] for x in ref],
        )
        for i in range(20):
            for name, folder in [("source-read", ROOT), ("local-read", copy)][
                :: 1 if i % 2 else -1
            ]:
                assert m.sample(name, read, folder) == ref
        folder = root / "simulate"
        folder.mkdir()
        path = folder / "file.subwork"
        value = replace_file(path, b"0" * 1048576)
        for scanning in (False, True):
            if scanning:
                proc = subprocess.Popen(
                    [sys.executable, __file__, "scan", folder],
                    stdout=subprocess.PIPE,
                    text=True,
                )
                assert proc.stdout.readline().strip() == "ready"
            try:
                for i in range(20):
                    value = m.sample(
                        "scan-save" if scanning else "local-save",
                        replace_file,
                        path,
                        bytes([i]) * 1048576,
                        value,
                    )
                    assert digest(path) == value
            finally:
                if scanning:
                    (folder / "stop").touch()
                    assert proc.wait(timeout=15) == 0
        jobs = [
            subprocess.Popen(
                [sys.executable, __file__, "writer", path, value, word],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            )
            for word in ("first", "other")
        ]
        try:
            for job in jobs:
                assert job.stdout.readline().strip() == "ready"
            for job in jobs:
                job.stdin.write("go\n")
                job.stdin.flush()
            assert sorted(job.wait(timeout=15) for job in jobs) == [0, 10]
            assert path.read_bytes() in (b"first", b"other")
        finally:
            for job in jobs:
                if job.poll() is None:
                    job.kill()
                    job.wait()
        u = make(root)
        before = core("handoff", u)
        with (u / "state/subwork.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                core("notice", u, dict(title="test", body="a"))
            except BlockingIOError:
                pass
            else:
                raise AssertionError("unit lock bypassed")
        assert before == core("handoff", u)
        msg = core("notice", u, dict(title="test", body="a"))
        p = u / "state/notices" / (msg["notice_id"] + ".json")
        old = fingerprint(u)
        temp = p.with_suffix(".tmp")
        temp.write_bytes(p.read_bytes().replace(b'"body": "a"', b'"body": "b"'))
        shutil.copystat(p, temp)
        os.replace(temp, p)
        assert core("notices", u)[0]["message"]["body"] == "b"
        changed = fingerprint(u) != old
        emit(replacement_detected=changed, locks_ok=True)
        m.report()
        assert changed, "same length and mtime external replacement missed"


if __name__ == "__main__":
    if len(sys.argv) == 1:
        bench()
    elif sys.argv[1] == "writer":
        writer(Path(sys.argv[2]), *sys.argv[3:])
    elif sys.argv[1] == "scan":
        scan(Path(sys.argv[2]))

"""Repeatable synthetic long-form benchmark. Run from the workspace root."""

import argparse
import cProfile
import json
import os
import pstats
import statistics
import subprocess
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

from recovery import make, run

from kerkizo.api import core
from kerkizo.editor.session import Session
from kerkizo.formats import digest


def timestamp(sec):
    return f"{sec // 3600:02}:{sec // 60 % 60:02}:{sec % 60:02},000"


def inputs(root, n):
    files = []
    for lang, word in (
        ("ja", "今日はいい天気ですね。"),
        ("ko", "오늘은 날씨가 참 좋네요."),
    ):
        path = root / (lang + ".srt")
        path.write_text(
            "\n\n".join(
                f"{i + 1}\n{timestamp(i * 3)} --> {timestamp(i * 3 + 2)}\n{word}"
                for i in range(n)
            )
            + "\n"
        )
        files.append(path)
    return files


def measure(fn, *args):
    start = time.perf_counter()
    out = fn(*args)
    return out, round((time.perf_counter() - start) * 1000, 3)


def emit(**kw):
    print(json.dumps(kw, ensure_ascii=False), flush=True)


def setup(root, n, files, *, candidates=0):
    u = make(root, initialize=False)
    path = root / "silent.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=8000:cl=mono",
            "-t",
            str(n * 3),
            "-c:a",
            "flac",
            "-fflags",
            "+bitexact",
            path,
        ],
        check=True,
    )
    fingerprint = digest(path)
    (u / "inputs/manifest.md").write_text(fingerprint)
    (u / "inputs/media.toml").write_text(
        f'edition_id="cut"\nmedia_sha256="{fingerprint}"\naudio_index=0\nduration_ms={n * 3000}\npath="{path}"\n'
    )
    ja = core("import", files[0], "ja", "ja", "transcript")
    ko = core("import", files[1], "ko", "ko", "translation", "ja")
    snap = dict(
        schema="subwork.snapshot.v3",
        identity=core("unit", u)["identity"],
        duration_ms=n * 3000,
        revision_id="r0",
        tracks=[ja, ko]
        + [
            core("import", files[0], f"sample-{i}", "ja", "candidate")
            for i in range(candidates)
        ],
        pending=[],
        deferred=[],
        links=[
            dict(source_ids=[x["cue_id"]], target_ids=[y["cue_id"]])
            for x, y in zip(ja["cues"], ko["cues"])
        ],
    )
    _, elapsed = measure(core, "init", u, snap)
    emit(n=n, init=elapsed, media=fingerprint)
    return u


def project(root, n, files, count, profile):
    u = setup(root, n, files)
    _, h = measure(core, "handoff", u)
    session, opened = measure(Session, SimpleNamespace(unit=u, media=None, audio=0))
    emit(n=n, history=0, handoff=h, opened=opened)
    for i in range(count):
        j = i % n
        key = session.state["tracks"][1]["cues"][j]["cue_id"]
        _, edit = measure(
            session.edit, 1, "edit", [key], f"수정 {i}", j * 3000, j * 3000 + 2000
        )
        _, save = measure(session.commit)
        row = dict(n=n, history=i + 1, edit=edit, save=save)
        if i < 2 or i + 1 in (10, 50, 100, count):
            _, row["handoff"] = measure(core, "handoff", u)
        if i + 1 in (10, 50, 100):
            ref, row["cli_handoff"] = measure(run, "handoff", u)
            assert ref["base"] == core("handoff", u)["base"]
        emit(**row)
    if profile:
        pr = cProfile.Profile()
        pr.runcall(core, "handoff", u)
        pstats.Stats(pr).strip_dirs().sort_stats("cumulative").print_stats(25)


def standalone(n, files, desktop):
    s = Session(
        SimpleNamespace(
            unit=None,
            media=None,
            audio=0,
            desktop=desktop,
            srt=[p.stem + "=" + str(p) for p in files],
            lang="ko",
        )
    )
    samples = []

    def update():
        s.save_position()
        if desktop:
            s.dirty()

    for i in range(12):
        s.ui["at"] = 500 * (i + 1)
        samples.append(measure(update)[1])
    emit(n=n, desktop=desktop, position=statistics.median(samples), samples=samples)
    if desktop:
        s.lease.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("sizes", type=int, nargs="+")
    p.add_argument("--history", type=int, default=0)
    p.add_argument("--profile", action="store_true")
    args = p.parse_args()
    for n in args.sizes:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            os.environ["XDG_CACHE_HOME"] = str(root / "cache")
            files = inputs(root, n)
            emit(n=n, sha=[digest(f) for f in files])
            for flag in (True, False):
                standalone(n, files, flag)
            if args.history:
                project(root, n, files, args.history, args.profile)

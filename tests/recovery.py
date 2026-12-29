import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from kerkizo.workspace import create_project, create_unit

S = str(Path(sys.executable).with_name("kerkizo"))


def run(*args, fail=0, stop=""):
    with tempfile.TemporaryDirectory() as tmp:
        cmd = [S]
        for i, x in enumerate(args):
            if isinstance(x, (list, dict)):
                p = Path(tmp) / str(i)
                p.write_text(json.dumps(x, ensure_ascii=False))
                x = p
            cmd.append(str(x))
        result = subprocess.run(
            cmd, capture_output=True, env=dict(os.environ, KERKIZO_FAIL=stop)
        )
        assert result.returncode == fail, (
            args[0],
            result.stderr.decode(),
            result.returncode,
        )
        if not fail:
            return json.loads(result.stdout)


def make(root, pid="sample", unit="main", initialize=True, *, target="ko"):
    media = root / (pid + unit + ".mkv")
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=160x96:r=25:d=6",
            "-f",
            "lavfi",
            "-i",
            "sine=d=6",
            "-c:a",
            "pcm_s16le",
            media,
        ],
        check=True,
    )
    proj = root / "projects" / pid
    u = proj / "units" / unit
    if not proj.exists():
        create_project(proj)
        if unit != "main":
            (proj / "units/main").rename(u)
        with (root / "workspace.toml").open("a") as f:
            f.write(
                f'[projects.{pid}]\npath="projects/{pid}"\nlayout="standard"\nread_only=false\n'
            )
        (proj / "project.toml").write_text(
            f'id="{pid}"\ntitle="demo"\nkind="{"film" if unit == "main" else "series"}"\nsource_language="ja"\ntarget_language="{target}"\n'
        )
    else:
        create_unit(u)
    digest = hashlib.sha256(media.read_bytes()).hexdigest()
    (u / "inputs/media.toml").write_text(
        f'edition_id="cut"\nmedia_sha256="{digest}"\naudio_index=0\nduration_ms=6000\npath="{media}"\n'
    )
    (u / "inputs/manifest.md").write_text(f"{media} {digest} PCM 0 / 6000ms")
    info = run("unit", u)
    tracks = []
    translation = {"ko": ["아침", "낮", "밤"], "en": ["Morning", "Noon", "Night"]}
    for lang, words in [("ja", ["朝", "昼", "夜"]), (target, translation[target])]:
        p = u / "inputs" / f"{lang}.srt"
        p.write_text(
            "\n\n".join(
                f"{i + 1}\n00:00:0{i},000 --> 00:00:0{i + 1},000\n{word}"
                for i, word in enumerate(words)
            )
            + "\n"
        )
        tracks.append(
            run(
                "import",
                p,
                lang,
                lang,
                *(["transcript"] if lang == "ja" else ["translation", "ja"]),
            )
        )
    links = [
        dict(source_ids=[x["cue_id"]], target_ids=[y["cue_id"]])
        for x, y in zip(*[t["cues"] for t in tracks])
    ]
    s = dict(
        schema="subwork.snapshot.v3",
        identity=info["identity"],
        duration_ms=6000,
        revision_id="r0",
        tracks=tracks,
        links=links,
        pending=[],
        deferred=[],
    )
    if initialize:
        run("init", u, s)
    return u


def current(u):
    return (
        u
        / "history/revisions"
        / (u / "state/current.txt").read_text().strip()
        / "snapshot.json"
    )


def edit(u, text):
    f = current(u)
    s = json.loads(f.read_bytes())
    s["tracks"][1]["cues"][1]["lines"][0]["text"] = text
    return run("diff", f, s)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        u = make(Path(tmp))
        for i, at in enumerate(
            ["patch", "snapshot", "tracks", "qa", "receipt", "pointer"]
        ):
            old = current(u)
            p = edit(u, f"Change{i}")
            run("apply", u, p, fail=91, stop=at)
            assert (current(u) == old) == (at != "pointer")
            run("open", u)
            assert run("apply", u, p) == run("apply", u, p)
            assert len(run("history", u)) == i + 1
            print(at, "recovered")
        p = run("reverse", u)
        run("apply", u, p)
        assert (
            run("open", u)["snapshot"]["tracks"][1]["cues"][1]["lines"][0]["text"]
            == "Change4"
        )
        print("reverse ok")

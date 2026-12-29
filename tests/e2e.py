"""Fresh local film and two episodes. All language data and judgments are synthetic."""

import json
import os
import subprocess
import tempfile
import tomllib
from pathlib import Path
from types import SimpleNamespace

from kerkizo.api import core
from kerkizo.editor.session import Session
from kerkizo.formats import bounds, digest, encode, import_srt, render, text, uid
from kerkizo.workspace import create_project, create_unit, initialize


def reject(*args):
    try:
        core(*args)
    except ValueError:
        return
    raise AssertionError("accepted " + args[0])


def snapshot(u):
    return (
        u
        / "history/revisions"
        / (u / "state/current.txt").read_text().strip()
        / "snapshot.json"
    )


def base(u):
    return core("open", u)["base"]


def agent(u, patch):
    p = patch
    before = snapshot(u)
    expected = core("preview", u, p)["snapshot"]
    receipt = core("apply", u, p)
    assert core("apply", u, p) == receipt
    assert json.loads(snapshot(u).read_bytes()) == expected
    d = u / "history/patches" / p["patch_id"]
    assert core(
        "receipt",
        before,
        d / "patch.json",
        snapshot(u),
        d / "qa.txt",
        d / "receipt.json",
    )


def keep(u, reason):
    status = core("status", u)
    evidence = [dict(kind="agent", locator="synthetic/qa")]
    for h in status["unprocessed"]:
        e = h["entry"]
        evidence.append(
            dict(
                kind="review",
                entry_id=e.get("note_id") or e["answer_id"],
                response_id=h["response_id"],
                response_sha256=h["sha256"],
            )
        )
    resolutions = [
        dict(row, issue_id="check", action="reviewed") for row in status["pending"]
    ]
    data = dict(
        base=base(u),
        issues=[
            dict(
                issue_id="check",
                reason=reason,
                certainty="confirmed",
                decision="keep",
                evidence=evidence,
            )
        ],
        resolutions=resolutions,
    )
    agent(u, core("decide", snapshot(u), data))


def setup(root, pid, ep, index):
    cfg = tomllib.loads((root / "workspace.toml").read_text())
    project = root / cfg["workspace"]["projects_dir"] / pid
    u = project / "units" / ep
    if pid not in cfg.get("projects", {}):
        create_project(project)
        if ep != "main":
            (project / "units/main").rename(u)
        kind = "film" if ep == "main" else "series"
        (project / "project.toml").write_text(
            f'id="{pid}"\ntitle="Synthetic"\nkind="{kind}"\nsource_language="ja"\ntarget_language="ko"\n'
        )
        with (root / "workspace.toml").open("a") as f:
            f.write(
                f'[projects.{pid}]\npath="projects/{pid}"\nlayout="standard"\nread_only=false\n'
            )
    else:
        create_unit(u)
    src = u / "inputs"
    media = root / (pid + ep + ".mkv")
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c={['red', 'blue', 'green'][index]}:s=320x180:r=25:d=8",
            "-f",
            "lavfi",
            "-i",
            f"sine=f={400 + index * 50}:d=8",
            "-c:a",
            "pcm_s16le",
            media,
        ],
        check=True,
    )
    h = digest(media)
    (src / "media.toml").write_text(
        f'edition_id="test"\nmedia_sha256="{h}"\naudio_index=0\nduration_ms=8000\npath="{media}"\n'
    )
    (src / "manifest.md").write_text(
        f"{media} {h} audio 0 / 8000 ms / mock transcript, alignment, translation"
    )
    print(pid, ep, h, flush=True)
    core("unit", u)
    run = u / "runs" / uid()
    run.mkdir()
    times = [(1000, 2000), (2500, 3500), (4000, 5500)]
    (run / "alignment.json").write_bytes(
        encode([dict(start_ms=l, end_ms=r) for l, r in times])
    )
    (run / "chunks.json").write_bytes(encode(["空", "海", "風"]))
    paths = []
    for lang, words in [
        ("ja", json.loads((run / "chunks.json").read_bytes())),
        ("ko", ["하늘", "바다", "바람"]),
    ]:
        f = src / (lang + ".srt")

        def time(t):
            return f"00:00:{t // 1000:02},{t % 1000:03}"

        f.write_text(
            "\n\n".join(
                f"{i + 1}\n{time(l)} --> {time(r)}\n{word}"
                for i, ((l, r), word) in enumerate(zip(times, words))
            )
            + "\n"
        )
        path = run / (lang + ".json")
        track = core(
            "import",
            f,
            lang,
            lang,
            *(["transcript"] if lang == "ja" else ["translation", "ja"]),
        )
        if lang == "ja":
            for c, a in zip(
                track["cues"],
                json.loads((run / "alignment.json").read_bytes()),
                strict=True,
            ):
                c["speech"] = a
        path.write_bytes(encode(track))
        paths.append(path)
    core("start", u, *paths)
    reject("start", u, *paths)
    s = json.loads(snapshot(u).read_bytes())
    links = []
    for original, translation in [("空", "하늘"), ("海", "바다"), ("風", "바람")]:
        (x,) = [c for c in s["tracks"][0]["cues"] if text(c) == original]
        (y,) = [
            c
            for c in s["tracks"][1]["cues"]
            if text(c) == translation and c["display"] == x["display"]
        ]
        links.append(dict(source_ids=[x["cue_id"]], target_ids=[y["cue_id"]]))
    s["links"] = links
    p = core("diff", snapshot(u), s)
    p["issues"][0].update(
        reason="synthetic matching text and time",
        evidence=[
            dict(
                kind="source",
                locator="alignment.json",
                sha256=digest(run / "alignment.json"),
            )
        ],
    )
    agent(u, p)
    reject("final", u, "ko")
    keep(u, "verified three synthetic pairs and complete source coverage")
    assert not core("status", u)["pending"]
    return u


def exercise(u, other):
    args = SimpleNamespace(unit=u, media=None, audio=0)
    session = Session(args)
    s = session.base
    x = s["tracks"][0]["cues"][1]
    y = s["tracks"][1]["cues"][1]
    k = x["cue_id"]
    q = core(
        "ask",
        u,
        [
            dict(
                item_id="listen",
                kind="listening",
                cue_ids=[k],
                window=x["display"],
                prompt="What do you hear?",
                blind_first=True,
                options=[dict(option_id="a", text="海", pronunciation="우미")],
            )
        ],
    )
    session = Session(args)
    review = session.reviews[0]
    session.submit(
        review,
        [dict(item_id="listen", answer_id="ans", outcome="select", option_id="a")],
    )
    response = next((u / "reviews" / q["request_id"] / "responses").glob("*.json"))
    reject("submit", other, response)
    keep(u, "mock listening confirmed")
    session = Session(args)
    session.edit(0, "edit", [k], "青い海", 2500, 3500)
    session = Session(args)
    assert text(session.state["tracks"][0]["cues"][1]) == "青い海"
    session.commit()
    assert session.base["tracks"][1] == s["tracks"][1]
    status = core("status", u)
    assert len(status["pending"]) == 1 and status["pending"][0]["cue_id"] == y["cue_id"]
    session.notes = [
        dict(
            note_id=uid(),
            at_ms=6500,
            cue_ids=[],
            quotes=[],
            category="scope/gap",
            memo="Check silence",
        ),
        dict(
            note_id=uid(),
            at_ms=2500,
            cue_ids=[],
            quotes=[],
            category="scope/unit",
            memo="Review all color terms",
        ),
    ]
    session.save()
    Session(args).submit()
    todo = core("status", u)["unprocessed"]
    assert len(todo) == 3
    stale = next(h for h in todo if h["recheck"])
    assert stale["entry"]["answer_id"] == "ans"
    todo = [h for h in todo if not h["recheck"]]
    target = json.loads(snapshot(u).read_bytes())
    target["tracks"][1]["cues"][1]["lines"][0]["text"] = "푸른 바다"
    p = core("diff", snapshot(u), target)
    p["issues"][0].update(
        certainty="confirmed",
        reason="Replayed the second line, corrected one color and kept two lines and the 6.5-second gap.",
        evidence=[
            dict(
                kind="review",
                response_id=h["response_id"],
                response_sha256=h["sha256"],
                entry_id=h["entry"]["note_id"],
            )
            for h in todo
        ]
        + [
            dict(
                kind="agent",
                locator=f"reassess/{stale['response_id']}/ans",
                sha256=stale["sha256"],
            )
        ],
    )
    reject("apply", other, p)
    agent(u, p)
    keep(u, "mock QA verified only second pair changed")
    assert all(not v for v in core("status", u).values())
    assert (
        len(core("compare", snapshot(u), "ko", u / "inputs/ko.srt")["unresolved"]) == 1
    )
    assert core("trace", u, y["cue_id"])["events"]
    for lang, expected in [("ja", "青い海"), ("ko", "푸른 바다")]:
        f = core("final", u, lang)
        path = Path(f["file"])
        assert digest(path) == f["sha256"] and expected in path.read_text()
        assert (
            path.read_bytes()
            == (snapshot(u).parent / "tracks" / (lang + ".srt")).read_bytes()
        )
        # A viewer consumes the delivered bytes. Reopen them independently
        # and compare time spans and dialogue, never sequence numbers alone.
        original = next(
            t for t in core("open", u)["snapshot"]["tracks"] if t["track_id"] == lang
        )
        imported = import_srt(path.read_bytes(), "delivery", lang, "other")
        assert [(bounds(c), text(c)) for c in imported["cues"]] == [
            (bounds(c), text(c)) for c in original["cues"]
        ]
        assert render(imported) == path.read_bytes()
        reject("final", u, lang)
        print(lang, f["sha256"])
    for new, old in zip(core("open", u)["snapshot"]["tracks"], s["tracks"]):
        for i in [0, 2]:
            assert new["cues"][i] == old["cues"][i]
    count = len(core("history", u))
    (u / "state/STATUS.md").write_text(
        f"Sample QA passed with {count} revisions and no open issues. Current revision {snapshot(u)}. Clean up the temporary environment."
    )
    print("history", count, "OK")


with tempfile.TemporaryDirectory() as d:
    root = Path(d) / "workspace"
    os.environ["XDG_CACHE_HOME"] = d
    initialize(root)
    units = [
        setup(root, p, e, i)
        for i, (p, e) in enumerate(
            [
                ("sample-film", "main"),
                ("sample-series", "s01e01"),
                ("sample-series", "s01e02"),
            ]
        )
    ]
    for i, u in enumerate(units):
        other = units[(i + 1) % 3]
        before = digest(snapshot(other))
        exercise(u, other)
        assert before == digest(snapshot(other))
    print("3 isolated units passed")

"""Run only on a fresh synthetic unit, using the installed command-line interface."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

from kerkizo.i18n import tr

here = Path(__file__).resolve().parent


def cli(*args, reject=False):
    cmd = [here.parent / "kerkizo"]
    for i, arg in enumerate(args):
        if isinstance(arg, (dict, list)):
            path = root / f"arg{i}.json"
            path.write_text(json.dumps(arg, ensure_ascii=False))
            arg = path
        cmd.append(arg)
    proc = subprocess.run(cmd, capture_output=True)
    if reject:
        assert proc.returncode == 2 and json.loads(proc.stderr)["error"]
        return
    assert not proc.returncode, proc.stderr.decode()
    return json.loads(proc.stdout)


def setup(transcript_only=False):
    u = root / "projects/rain/units/main"
    (u / "state").mkdir(parents=True)
    (u / "reviews").mkdir()
    inputs = u / "inputs"
    inputs.mkdir()
    (root / "workspace.toml").write_text(
        '[projects.rain]\npath="projects/rain"\nlayout="standard"\nread_only=false\n'
    )
    (u.parent.parent / "project.toml").write_text(
        'id="rain"\nkind="film"\ntitle="Rain"\nsource_language="ja"\ntarget_language="en"\n'
    )
    media = inputs / "tone.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=320x180:r=25:d=5",
            "-f",
            "lavfi",
            "-i",
            "sine=d=5",
            "-c:a",
            "pcm_s16le",
            media,
        ],
        check=True,
    )
    digest = hashlib.sha256(media.read_bytes()).hexdigest()
    (inputs / "manifest.md").write_text(digest)
    (inputs / "media.toml").write_text(
        f'path="tone.mkv"\nedition_id="demo"\nmedia_sha256="{digest}"\naudio_index=0\nduration_ms=5000\n'
    )
    ja = cli("import", here / "ja.srt", "ja", "ja", "transcript")
    if transcript_only:
        cli("start", u, ja)
        return u
    en = cli("import", here / "en.srt", "en", "en", "translation", "ja")
    cli("start", u, ja, en)
    return u


parser = argparse.ArgumentParser(description=__doc__)
mode = parser.add_mutually_exclusive_group()
mode.add_argument(
    "--tracks",
    action="store_true",
    help="Start with Japanese only, then register translations.",
)
mode.add_argument(
    "--practice",
    action="store_true",
    help="Create a fresh practice project for GUI review and print the unit path.",
)
mode.add_argument(
    "--collaboration",
    action="store_true",
    help="Compare candidates, review two proposals and compose final SRTs.",
)
mode.add_argument(
    "--turns",
    action="store_true",
    help="Check exclusive handoff across separate commands.",
)
args = parser.parse_args()
if args.turns:
    import os

    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        u = setup()
        before = cli("open", u)
        token = cli("begin", u)["token"]
        assert cli("turn", u)["owner"] == "agent"
        cli("notice", u, here / "notice.json", reject=True)
        assert cli("open", u) == before
        os.environ["KERKIZO_TURN"] = token
        assert cli("handoff", u, "--brief")
        cli("notice", u, here / "notice.json")
        assert len(cli("notices", u)) == 1
        assert cli("finish", u)["owner"] == "free"
        cli("notice", u, here / "notice.json", reject=True)
        del os.environ["KERKIZO_TURN"]
        print(
            tr(
                "Lock acquisition, write protection, reads, notices and release verified"
            )
        )
    raise SystemExit(0)
if args.collaboration:
    from collaboration_steps import exercise

    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        exercise(cli, setup(transcript_only=True), here)
    raise SystemExit(0)
if args.tracks:
    from translation_steps import exercise

    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        exercise(cli, setup(transcript_only=True), here)
    raise SystemExit(0)
if args.practice:
    root = Path(mkdtemp(prefix="kerkizo-practice-"))
    u = setup()
    cli("notice", u, here / "notice.json")
    cli("ask", u, here / "items.json")
    print(u)
    raise SystemExit(0)

with TemporaryDirectory() as tmp:
    root = Path(tmp)
    u = setup()
    assert cli("help", "--json")["start"] == "handoff UNIT"
    assert "unanswered_ids" in cli("capabilities")["features"]
    assert (
        "unanswered_ids" in cli("schema", "response")["$defs"]["response"]["properties"]
    )
    h = cli("handoff", u)
    snapshot = u / h["snapshot_file"]
    assert (
        hashlib.sha256(snapshot.read_bytes()).hexdigest()
        == h["base"]["snapshot_sha256"]
    )
    cli("notice", u, here / "notice.json")
    q = cli("ask", u, here / "items.json")
    h = cli("handoff", u)
    assert h["blockers"]["unanswered"] == 2 and h["notice_count"] == 1
    row = cli("open", u)["reviews"][0]
    # Stand in for the editor user only on this generated example.
    r = dict(
        schema="subwork.response.v3",
        identity=q["identity"],
        request_id=q["request_id"],
        request_sha256=row["sha256"],
        response_id="first",
        status="submitted",
        answers=[
            dict(
                answer_id="one", item_id="rain", outcome="suggest", memo="It’s raining."
            )
        ],
        unanswered_ids=["tone"],
        notes=[
            dict(
                note_id="memo",
                category="scope/gap",
                cue_ids=[],
                at_ms=4000,
                memo="No speech after this point",
            )
        ],
    )
    cli("submit", u, r)
    h = cli("handoff", u)
    assert (
        h["blockers"]["unanswered"] == 1
        and h["blockers"]["answers"] == h["blockers"]["comments"] == 1
    )
    assert h["unanswered"][0]["unanswered_ids"] == ["tone"]
    context = cli("handoff", u, "--context")
    assert context["handoff"] == h
    assert context["comments"][0]["decision"] == "pending"
    for name in ("comments", "notices", "status"):
        assert context[name] == cli(name, u)
    manual = cli("changes", u, "--since-last-handoff", "--actor", "human")
    assert not manual["patches"]
    assert cli("handoff", u, "--context", "--human-changes") == dict(
        context, changes=manual
    )
    print("Agent request, notice, partial answer and comment OK")

    def change(h):
        target = cli("open", u)["snapshot"]
        target["tracks"][1]["cues"][0]["lines"][0]["text"] = "It’s raining."
        p = cli("diff", snapshot, target)
        p["issues"][0].update(
            reason="Applied the suggested wording to the first line",
            evidence=[
                dict(
                    kind="review",
                    entry_id=a["entry_id"],
                    response_id=a["response_id"],
                    response_sha256=a["response_sha256"],
                )
                for a in h["answers"]
                if a["item_id"] == "rain"
            ],
        )
        return p

    first_cursor = h["checkpoint"]["token"]
    cli(
        "acknowledge",
        u,
        "--through",
        h["base"]["revision_id"],
        "--token",
        first_cursor,
        "--name",
        "First review",
    )
    after_ack = cli("handoff", u)
    assert not after_ack["checkpoint"]["new_responses"]
    assert all(
        after_ack[key] == h[key]
        for key in ("base", "blockers", "answers", "comments", "unanswered", "locks")
    )
    assert cli("status", u)["unprocessed"]
    old = change(h)
    cli("preview", u, old)
    r.pop("unanswered_ids")
    r.update(response_id="second", supersedes="first")
    r["answers"].append(dict(answer_id="two", item_id="tone", outcome="hold"))
    cli("correct", u, r)
    cli(
        "acknowledge",
        u,
        "--through",
        h["base"]["revision_id"],
        "--token",
        first_cursor,
        reject=True,
    )
    assert cli("handoff", u)["checkpoint"]["new_responses"]
    cli("apply", u, old, reject=True)
    h = cli("handoff", u)
    assert not h["unanswered"] and h["blockers"]["answers"] == 2
    p = change(h)
    expected = cli("preview", u, p)
    receipt = cli("apply", u, p)
    h = cli("handoff", u)
    assert (
        receipt["result"] == h["base"]
        and cli("open", u)["snapshot"] == expected["snapshot"]
    )
    assert (
        h["latest_patch"]["edits"][0]["put"] == 1
        and h["answers"][0]["outcome"] == "hold"
    )
    assert (
        h["comments"][0]["requires_reassessment"]
        and h["answers"][0]["requires_reassessment"]
    )
    assert len(cli("status", u)["unprocessed"]) == 2
    changes = cli(
        "changes", u, "--since-last-handoff", "--actor", "agent", "--track", "en"
    )
    assert changes["patches"][0]["events"][0]["before"]["text"] == "Rain."
    assert changes["patches"][0]["events"][0]["after"]["text"] == "It’s raining."
    assert not cli("changes", u, "--actor", "human")["patches"]
    print("Checkpoint, same-revision stale token, actor and subtitle diff OK")
    cli("final", u, "en", reject=True)
    print(
        "Stale evidence rejected, revised patch applied, hold and unresolved comment retained OK"
    )

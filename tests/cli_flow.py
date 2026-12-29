"""Exercise installed CLI entry points against generated and fixed v3 data."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from io_meter import Meter
from recovery import current, make, run

checked = set()
meter = Meter()


def cli(op, *args):
    result = meter.sample("cli-" + op, run, op, *args)
    checked.add(op)
    return result


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


with TemporaryDirectory() as tmp:
    root = Path(tmp)
    u = make(root, initialize=False)
    ref = Path(__file__).parent / "fixtures/v3/review"
    for kind in ("snapshot", "request", "response", "patch", "receipt"):
        path = ref / ("response2.json" if kind == "response" else f"{kind}.json")
        assert cli("check", kind, path)["sha256"] == digest(path)
    assert cli(
        "review", ref / "snapshot.json", ref / "request.json", ref / "response2.json"
    )
    assert cli(
        "receipt",
        *(
            ref / f
            for f in (
                "snapshot.json",
                "patch.json",
                "result.json",
                "qa.txt",
                "receipt.json",
            )
        ),
    )
    src = u / "inputs/ja.srt"
    before = digest(src)
    track = cli("import", src, "ja", "ja", "transcript")
    assert cli("render", track, root / "copy.srt") == before
    help_data = cli("help", "--json")
    assert help_data["commands"] == cli("capabilities")["commands"]
    assert cli("schema", "patch")["$ref"] == "#/$defs/patch"
    assert cli("schema") == json.loads(
        (Path(__file__).resolve().parents[1] / "schemas/v3.schema.json").read_bytes()
    )
    run("schema", "unknown", fail=2)
    assert cli("unit", u)["duration_ms"] == 6000
    cli("start", u, track)
    from types import SimpleNamespace

    from kerkizo import document, presentation, projection

    state = dict(tracks=[track], links=[], presentation=presentation.new("ja"))
    sample = SimpleNamespace(state=state, notes=[], media=None, missing=None, ui={})
    file = root / "input.subwork"
    file.write_bytes(document.serialize(sample, file))
    out = root / "test.ass"
    cli("export-profile", file, "main", "ass", out)
    assert out.read_bytes() == projection.project(state, "ass")[0]
    assert cli("inspect-ass", out)["status"] == "editable"
    assert cli("inspect-ass", out, file, "ja")["comparison"][0]["candidates"][0]["same"]
    initial = current(u)
    assert cli("produce", u, {"operation": "inspect"})["base"] == cli("open", u)["base"]
    hand = cli("handoff", u)
    assert u / hand["snapshot_file"] == initial
    assert hand["base"]["snapshot_sha256"] == digest(initial)
    assert cli("export", initial, "ja", root / "작업 결과.srt") == before
    run("render", track, src, fail=2)
    run("export", initial, "ja", src, fail=2)
    assert digest(src) == before
    assert cli("compare", initial, "ja", src)["unchanged"] == 3
    other = make(root, "second", initialize=False)
    snap = json.loads(initial.read_bytes())
    snap.update(
        identity=cli("unit", other)["identity"], pending=[], revision_id="fresh"
    )
    assert cli("init", other, snap)["revision_id"] == "fresh"
    assert cli(
        "add-track",
        other,
        "--id",
        "ko",
        "--language",
        "ko",
        "--role",
        "translation",
        "--source",
        "ja",
    )["result"]
    assert cli("pending", other, "--track", "ko", "--limit", "1")["total"] == 3
    assert cli("compare-tracks", other, "ja", "ko")["total"] == 3
    cli(
        "add-track",
        other,
        "--id",
        "alt",
        "--language",
        "ja",
        "--role",
        "candidate",
        "--srt",
        u / "inputs/ko.srt",
    )
    view = cli("open", other)
    a, b = view["snapshot"]["tracks"][::2]
    spec = dict(
        base=view["base"],
        target="ja",
        source="alt",
        target_ids=[a["cues"][0]["cue_id"]],
        source_ids=[b["cues"][0]["cue_id"]],
        fields=["text"],
        reason="fixture",
    )
    assert cli("adopt", other, spec)["edits"]
    assert cli("track-state", other, "ko", "archive")["result"]
    assert len(cli("tracks", other)["tracks"]) == 2
    cli("track-state", other, "ko", "restore")
    rid = cli(
        "add-track",
        other,
        "--id",
        "lyric",
        "--language",
        "ja",
        "--role",
        "other",
        "--content",
        "lyrics",
        "--srt",
        src,
    )["result"]["revision_id"]
    manifest = dict(
        overlap="keep",
        tracks=[
            dict(track_id=k, revision_id=rid, sha256=cli("final", other, k)["sha256"])
            for k in ("ja", "lyric")
        ],
    )
    assert cli("compose", other, manifest, root / "mix.srt")["cues"] == 6
    candidate = cli("open", u)["snapshot"]
    candidate["tracks"][0]["cues"][0]["lines"][0]["text"] = "晴"
    offer = cli("propose", initial, cli("diff", initial, candidate), "Correction")
    assert offer["scope"] == ["ja"]
    oid = cli("offer", u, offer)["offer_id"]
    token = cli("proposals", u, oid)["token"]
    assert (
        cli(
            "proposal-plan",
            u,
            dict(offer_id=oid, token=token, action="hold", reason="Wait"),
        )["operation"]
        == "decision"
    )
    assert cli("request", initial)["mode"] == "playback"
    assert not cli("status", u)["warnings"]
    assert cli("final", u, "ja")["sha256"] == before
    run("final", u, "ja", fail=2)
    print("v3 documents, initial state, output and duplicate protection OK")
    cli("notice", u, dict(title="Notice", body="Check input"))
    assert len(cli("notices", u)) == 1
    q = cli("ask", u, [])
    qp = u / "reviews" / q["request_id"] / "request.json"
    draft = dict(
        schema="subwork.response.v3",
        identity=q["identity"],
        request_id=q["request_id"],
        request_sha256=digest(qp),
        response_id="a",
        status="draft",
        answers=[],
        notes=[
            dict(
                note_id="n",
                at_ms=700,
                memo="Check input",
                category="scope/gap",
                cue_ids=[],
            )
        ],
    )
    cli("draft", u, draft)
    assert not cli("comments", u)
    first = dict(draft, status="submitted")
    cli("submit", u, first)
    cli("correct", u, dict(first, response_id="b", supersedes="a"))
    notes = cli("comments", u)
    assert {n["response_id"]: n["superseded"] for n in notes} == {"a": True, "b": False}
    info = cli("open", u)
    assert info["comments"] == notes
    h = cli("status", u)["unprocessed"][0]
    evidence = dict(
        kind="review", entry_id="n", response_id="b", response_sha256=h["sha256"]
    )
    decision = cli(
        "decide",
        initial,
        dict(
            base=info["base"],
            issues=[
                dict(
                    issue_id="check",
                    reason="Check",
                    decision="keep",
                    certainty="confirmed",
                    evidence=[evidence],
                )
            ],
            resolutions=[],
        ),
    )
    cli("apply", u, decision)
    assert not cli("status", u)["unprocessed"]
    base = current(u)
    target = json.loads(base.read_bytes())
    cue = target["tracks"][0]["cues"][0]
    cue["lines"][0]["text"] = "Verify"
    patch = cli("diff", base, target)
    expected = cli("simulate", base, patch)
    assert cli("preview", u, patch)["snapshot"] == expected and base == current(u)
    saved = cli("apply", u, patch)
    assert (
        saved == cli("apply", u, patch)
        and json.loads(current(u).read_bytes()) == expected
    )
    assert cli("trace", u, cue["cue_id"])["events"]
    cli("apply", u, cli("reverse", u))
    assert len(cli("history", u)) == 3
    assert cli("open", u)["snapshot"]["tracks"][0]["srt_sha256"] == before
    cursor = cli("handoff", u)
    assert (
        len(cli("changes", u, "--since-last-handoff", "--actor", "agent")["patches"])
        == 3
    )
    cli(
        "acknowledge",
        u,
        "--through",
        cursor["base"]["revision_id"],
        "--token",
        cursor["checkpoint"]["token"],
    )
    assert not cli("changes", u, "--summary")["patches"]
    question = cli(
        "ask",
        u,
        [
            dict(
                item_id="x",
                kind="translation",
                prompt="Check",
                cue_ids=[],
                window=dict(start_ms=0, end_ms=800),
            )
        ],
    )
    cli("withdraw", u, question["request_id"], "x", "Duplicate")
    (prior_note,) = cli("status", u)["unprocessed"]
    assert prior_note["recheck"] and prior_note["entry"]["note_id"] == "n"
    quality_unit = make(root, "quality")
    candidate = cli("open", quality_unit)["snapshot"]
    cue = candidate["tracks"][0]["cues"][0]
    cue["display"]["end_ms"] = 350
    cli("apply", quality_unit, cli("diff", current(quality_unit), candidate))
    exception = cli(
        "qa-approve",
        quality_unit,
        dict(
            base=cli("handoff", quality_unit)["base"],
            track="ja",
            cue_id=cue["cue_id"],
            warning="short",
            reason="Short reply",
            evidence="Check sample dialogue",
        ),
    )
    cli("apply", quality_unit, exception)
    assert not cli("status", quality_unit, "--track", "ja")["warnings"]
    import os

    log = cli("log", u)
    point = cli("commit", u, dict(token=log["token"], title="Review"))
    cli("tag", u, dict(token=cli("log", u)["token"], title="Baseline", end=point["id"]))
    assert cli("compare-commits", u, "ROOT", "@Baseline")["end"] == point["end"]
    from recovery import edit

    restore_unit = make(root, "restore")
    cli("apply", restore_unit, edit(restore_unit, "수정"))
    cli("branch", restore_unit, "HEAD", root / "review.subwork")
    spec = dict(
        title="Demo restore", source="ROOT", token=cli("log", restore_unit)["token"]
    )
    plan = cli("restore-plan", restore_unit, spec)
    assert cli("restore-apply", restore_unit, spec, "--approve", plan["approval"])[
        "commit"
    ]
    doc = root / "review.subwork"
    for name in ("first", "next"):
        spec = {"title": name}
        entry = cli("project-plan", doc, spec)
        cli("project-commit", doc, spec, "--approve", entry["approval"])
    b, a = cli("project-log", doc)
    assert (
        cli("project-diff", doc, a["id"], b["id"])["documents"]["document"]["status"]
        == "same"
    )
    cli("project-copy", doc, b["id"], "document", root / "copy.subwork")
    token = cli("begin", u)["token"]
    assert cli("turn", u)["owner"] == "agent"
    os.environ["KERKIZO_TURN"] = token
    assert cli("finish", u)["owner"] == "free"
    del os.environ["KERKIZO_TURN"]
    assert cli("reclaim", u, "--confirm", cli("begin", u)["id"])["owner"] == "free"
    registry = root / "workspace.toml"
    registry.write_text(
        registry.read_text().replace("read_only=false", "read_only=true")
    )
    orig = digest(current(u))
    run("apply", u, patch, fail=2)
    assert digest(current(u)) == orig
    expected_ops = {op for row in run("help") for op in row.split()[0].split("|")} - {
        "editor"
    }
    assert checked == expected_ops, checked ^ expected_ops
    assert set(meter.rows) == {"cli-" + op for op in checked}
    meter.report()
    print(len(checked), "CLI commands OK", sorted(checked))

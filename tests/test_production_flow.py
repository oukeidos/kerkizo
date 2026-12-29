"""Synthetic end-to-end release and revision. All decisions below are fixture answers."""

import subprocess
from pathlib import Path

import pytest
from recovery import make
from test_project_save import session as gui

from kerkizo.api import core
from kerkizo.formats import digest, import_srt, names, render, stamp, tracks
from kerkizo.production import session


def long_unit(root):
    u = make(root, initialize=False)
    movie = root / "film.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=32x32:r=1:d=320",
            "-f",
            "lavfi",
            "-i",
            "sine=d=320:r=8000",
            "-c:a",
            "pcm_s16le",
            movie,
        ],
        check=True,
    )
    h = digest(movie)
    (u / "inputs/media.toml").write_text(
        f'edition_id="cut"\nmedia_sha256="{h}"\naudio_index=0\nduration_ms=320000\npath="{movie}"\n'
    )
    (u / "inputs/manifest.md").write_text(h)

    def make_track(tid, role, start, n):
        raw = "".join(
            f"{i + 1}\n{stamp(1000 * k)} --> {stamp(1000 * k + 850)}\n예 {i}\n\n"
            for i, k in enumerate(range(start, start + n))
        )
        return import_srt(raw.encode(), tid, "ja", role)

    src = make_track("ja", "transcript", 0, 314)
    screen = make_track("sign", "reference", 314, 6)
    core("start", u, src, screen)
    return u, names(src["cues"]), names(screen["cues"])


def plan(u, name, op, **args):
    spec = dict(operation=op, run=name, base=core("open", u)["base"], args=args)
    result = core("produce", u, spec)
    assert core("open", u)["base"] == spec["base"]
    core(
        "produce",
        u,
        dict(operation="publish", run=name, approved_sha256=result["plan_sha256"]),
    )
    return result


def solve(u, name, items):
    selections = []
    for r in items:
        k = r["cue_id"]
        action = (
            "omit"
            if "untranslated" in r["flags"]
            else "retire"
            if "retired" in r["flags"]
            else "reviewed"
        )
        selections.append(
            dict(
                cue_id=k,
                action=action,
                reason=f"Compare with expected result {k}",
                evidence=[dict(kind="agent", locator="synthetic/" + name)],
            )
        )
    plan(u, name, "decide", track="ko", selections=selections)
    assert not any(core("status", u, "--track", "ko").values())


def test_new_to_final(tmp_path):
    u, ja, sign = long_unit(tmp_path)
    rows = [dict(source_ids=[k], text=f"번역 {i}") for i, k in enumerate(ja[:269])]
    rows.extend(
        dict(source_ids=ja[i : i + 2], text=f"Merge {i}") for i in range(269, 309, 2)
    )
    rows.extend(dict(screen_id=k, text=f"글 {i}") for i, k in enumerate(sign))
    common = dict(source="ja", language="ko", reason="Sample baseline")
    sample = plan(
        u,
        "pilot",
        "translation",
        target="sample",
        candidate=True,
        rows=rows[:97],
        **common,
    )
    result = plan(
        u,
        "main",
        "translation",
        target="ko",
        rows=rows[97:],
        sample=sample["mapping"],
        omissions={k: "Unclear" for k in ja[309:]},
        **common,
    )
    with session(u) as w:
        p = w.pending_review("ko", result["mapping"])
        assert p["counts"] == dict(sample=97, translation=192, screen=6, omission=5)
        assert len(p["items"]) == 300 and not w.audit("ko", result["mapping"])["issues"]
        assert render(tracks(w.snapshot)["ko"]).startswith(sample["srt"].encode())
    with pytest.raises(ValueError):
        core("final", u, "ko")
    solve(u, "review", p["items"])
    out = Path(core("final", u, "ko")["file"])
    assert out.read_bytes() == result["srt"].encode()
    # A later omission affects the translation only. Keep the original release.
    key = result["mapping"]["rows"][120]["target_id"]
    plan(
        u,
        "revise",
        "edit",
        track="ko",
        actions=[dict(action="omit", cue_id=key, reason="Korean margin")],
    )
    with session(u) as w:
        assert names(tracks(w.snapshot)["ja"]["cues"]) == ja
        p = w.pending_review("ko")
        assert any(x["cue_id"] == ja[120] for x in p["items"])
    solve(u, "revision-review", p["items"])
    again = Path(core("final", u, "ko")["file"])
    assert again != out and out.read_bytes() == result["srt"].encode()
    assert again.read_bytes() == render(tracks(core("open", u)["snapshot"])["ko"])


@pytest.mark.parametrize("legacy", [False, True])
def test_revision_manual(tmp_path, legacy):
    u = make(tmp_path)
    g = gui(u)
    ids = names(tracks(g.state)["ko"]["cues"])
    merged = g.edit(1, "merge", ids[:2], "아침과 낮")
    if legacy:
        # Older editors removed the two original links without a replacement.
        g.state["links"] = [
            r for r in g.state["links"] if merged[0] not in r["target_ids"]
        ]
    g.commit()
    before = core("open", u)
    candidates = core(
        "produce",
        u,
        dict(operation="suggest-links", base=before["base"], args=dict(track="ko")),
    )["rows"]
    if not legacy:
        assert not candidates
        assert (
            dict(source_ids=names(tracks(g.base)["ja"]["cues"])[:2], target_ids=merged)
            in g.base["links"]
        )
    else:
        (x,) = candidates
        plan(
            u,
            "links",
            "edit",
            track="ko",
            actions=[
                dict(
                    action="restore",
                    cue_id=x["target_id"],
                    source_ids=x["source_ids"],
                    reason="Restore two source lines",
                )
            ],
        )
    with session(u) as w:
        assert w.snapshot["tracks"] == before["snapshot"]["tracks"]
        pending = w.pending_review("ko")
    solve(u, "verify", pending["items"])
    assert Path(core("final", u, "ko")["file"]).read_bytes() == render(
        tracks(before["snapshot"])["ko"]
    )


def test_revised_sample(tmp_path):
    u = make(tmp_path, initialize=False)
    src = core("import", u / "inputs/ja.srt", "ja", "ja", "transcript")
    core("start", u, src)
    a, b, c = names(src["cues"])
    pilot = plan(
        u,
        "first",
        "translation",
        target="pilot",
        source="ja",
        language="ko",
        candidate=True,
        reason="Test",
        rows=[dict(source_ids=[a], text="첫 줄")],
    )
    ref = dict(run="first", plan_sha256=pilot["plan_sha256"])
    revised = plan(
        u,
        "refresh",
        "edit",
        track="pilot",
        mapping=ref,
        actions=[
            dict(
                action="replace",
                cue_id=pilot["mapping"]["rows"][0]["target_id"],
                text="수정한 줄",
                reason="Tone",
            )
        ],
    )
    args = dict(
        target="ko",
        source="ja",
        language="ko",
        reason="Review",
        rows=[dict(source_ids=[b, c], text="이후")],
    )
    with pytest.raises(ValueError, match="sample changed"):
        plan(u, "wrong", "translation", sample=ref, **args)
    res = plan(
        u,
        "right",
        "translation",
        sample=dict(run="refresh", plan_sha256=revised["plan_sha256"]),
        **args,
    )
    assert "수정한 줄" in res["srt"]
    assert not res["audit"]["issues"]


def test_insert_and_pin(tmp_path):
    u = make(tmp_path)
    actions = [
        dict(
            action="insert",
            start_ms=start,
            end_ms=start + 850,
            text="글",
            reason="Sign",
        )
        for start in (4800, 3200)
    ]
    before = core("produce", u, dict(operation="inspect"))
    spec = dict(
        operation="edit",
        run="title",
        base=before["base"],
        args=dict(track="ko", actions=actions),
    )
    planned = core("produce", u, spec)
    stamp_file = u / "runs/title/plan.json"
    fingerprint = digest(stamp_file)
    assert fingerprint == planned["plan_sha256"]
    with pytest.raises(ValueError, match="run exists"):
        core("produce", u, spec)
    assert digest(stamp_file) == fingerprint
    with (u.parent.parent / "project.toml").open("a") as f:
        f.write("\n[production_qa.ko]\nmax_lines=2\n")
    with pytest.raises(ValueError, match="project changed"):
        core(
            "produce",
            u,
            dict(operation="publish", run="title", approved_sha256=fingerprint),
        )
    assert core("open", u)["base"] == before["base"]
    assert core("turn", u)["owner"] == "free"

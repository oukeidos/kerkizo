import os
import tempfile
from pathlib import Path
from types import SimpleNamespace

from recovery import current, make, run

from kerkizo.editor.session import Session
from kerkizo.formats import bounds, export, text

with tempfile.TemporaryDirectory() as tmp:
    os.environ["XDG_CACHE_HOME"] = tmp
    u = make(Path(tmp))
    opt = SimpleNamespace(unit=u, media=None, audio=0)
    s = Session(opt)
    ko = s.base["tracks"][1]

    def rows():
        return s.state["tracks"][0]["cues"]

    x, y, z = [c["cue_id"] for c in rows()]
    merged = s.edit(0, "merge", [x, z], "朝 夜")
    assert rows()[1]["cue_id"] == y
    s.restore(False)
    assert len(rows()) == 3
    s.restore(True)
    split = s.edit(0, "split", merged, "朝 夜", 1500, cut=1)
    s.edit(0, "move", [y], l=-1000)
    s.edit(0, "up", [y])
    assert rows()[0]["cue_id"] == y and bounds(rows()[0]) == (0, 1000)
    s.edit(0, "down", [y])
    s.edit(0, "down", [y])
    added = s.edit(0, "add", [], "新", 4100, 5100)
    s.edit(0, "delete", [split[1]])
    s.edit(0, "edit", added, "新しい", 4200, 5200)
    s = Session(opt)
    assert text(rows()[-1]) == "新しい"
    s.commit()
    assert s.state["tracks"][1] == ko
    out = u / "runs/test.srt"
    export(s.state["tracks"][0], out)
    assert out.read_bytes() == (current(u).parent / "tracks/ja.srt").read_bytes()
    print("mixed edits, undo/redo, resume, opposite track, SRT OK")
    r = run("reverse", u)
    assert r["edits"][0]["lineage"]
    # Reverting a manual edit needs the same evidence as any other replacement.
    run("apply", u, r, fail=2)
    for issue in r["issues"]:
        issue.update(
            reason="Restore the original state after comparison with the source SRT",
            certainty="confirmed",
            evidence=[dict(kind="agent", locator="inputs/ja.srt")],
        )
    run("apply", u, r)
    assert (current(u).parent / "tracks/ja.srt").read_bytes() == (
        u / "inputs/ja.srt"
    ).read_bytes()
    print("reverse with retired IDs OK")
    local = SimpleNamespace(
        unit=None,
        media=None,
        audio=0,
        srt=["ko=" + str(u / "inputs/ko.srt")],
        lang="ko",
    )
    standalone = Session(local)
    key = standalone.state["tracks"][0]["cues"][0]["cue_id"]
    standalone.edit(0, "edit", [key], "Restore", 0, 1000)
    reopened = Session(local)
    assert (
        text(reopened.state["tracks"][0]["cues"][0]) == "Restore"
        and not reopened.conflict
    )
    print("standalone SRT draft resume OK")
    reopened.edit(0, "edit", [key], "Restore", 0, 950, shared=True)
    tr = reopened.state["tracks"][0]
    assert bounds(tr["cues"][1]) == (950, 2000)
    reopened.edit(0, "slot", [key], l=2)
    assert text(reopened.state["tracks"][0]["cues"][2]) == "Restore"
    print("shared edge and three-slot reorder OK")
    dest = make(Path(tmp), "converted", initialize=False)
    local.media = Path(run("unit", dest)["path"])
    local.srt = [
        "ja=" + str(dest / "inputs/ja.srt"),
        "ko=" + str(dest / "inputs/ko.srt"),
    ]
    local = Session(local)
    k = local.state["tracks"][1]["cues"][0]["cue_id"]
    local.edit(1, "edit", [k], "새 아침", 0, 950)
    local.notes = [
        dict(
            note_id="test",
            category="scope/gap",
            memo="memo",
            cue_ids=[],
            quotes=[],
            at_ms=4500,
        )
    ]
    project = local.promote(dest, ["transcript", "translation:t0"])
    assert project.state["tracks"][1]["cues"] == local.state["tracks"][1]["cues"]
    assert project.notes == local.notes and project.state["pending"]
    print("verified standalone to project transfer OK")
    try:
        standalone.save()
        raise AssertionError("stale draft writer")
    except ValueError:
        assert standalone.conflict.is_file()
    print("concurrent local draft preserved")

from longform import inputs, setup
from recovery import current
from test_project_save import session
from test_quality import spec

from kerkizo.api import core
from kerkizo.formats import render
from kerkizo.store import project


def test_unchanged(tmp_path):
    files = inputs(tmp_path, 16)
    for path in files:
        path.write_text(
            "\n\n".join(
                b.split("\n", 2)[0] + "\n" + b.split("\n")[1] + "\n- A\n- B"
                for b in path.read_text().strip().split("\n\n")
            )
            + "\n"
        )
    u = setup(tmp_path, 16, files)
    s = session(u)
    for i, n in enumerate((15, 14)):
        t = s.state["tracks"][i]
        s.edit(i, "speaker_format", [c["cue_id"] for c in t["cues"][:n]])
        now = s.state["tracks"][i]
        assert render(now) == files[i].read_bytes()
        assert [c["layout"] for c in now["cues"]] == ["dialogue"] * n + ["plain"] * (
            16 - n
        )
    s.commit()
    after = core("open", u)
    for t, p in zip(after["snapshot"]["tracks"], files):
        assert render(t) == p.read_bytes()
    log = core("changes", u, "--since", "r0")
    assert all(e["kinds"] == ["format"] for e in log["patches"][0]["events"])


def test_group(tmp_path):
    u = setup(tmp_path, 16, inputs(tmp_path, 16))
    for n in range(3):
        s = core("open", u)["snapshot"]
        for c in s["tracks"][0]["cues"][:13]:
            c["lines"][0]["text"] = str(n)
            c["display"]["end_ms"] = c["display"]["start_ms"] + 350
        core("apply", u, core("diff", current(u), s))
    for i, c in enumerate(s["tracks"][0]["cues"][:13]):
        approval = dict(spec(u, c["cue_id"]), evidence=f"Sample segment {i}")
        core("apply", u, core("qa-approve", u, approval))
    group = project("review-log", u)["groups"][0]
    saves = group["saves"]
    assert len(saves) == 16
    assert len({s["approval"]["evidence"] for s in saves if s["approval"]}) == 13

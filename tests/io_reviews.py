"""Measure many independent review folders on one revision and later edits."""

import argparse
import cProfile
import pstats
from types import SimpleNamespace

from io_meter import Meter, sandbox
from longform import inputs, setup
from recovery import current, run

from kerkizo.api import core
from kerkizo.editor.project_save import reply
from kerkizo.editor.session import Session
from kerkizo.editor.targets import capture
from kerkizo.formats import encode, request, sha
from kerkizo.notices import notice
from kerkizo.store import inventory as fingerprint
from kerkizo.store import load, persist


def seed(u, s, raw, i):
    # Direct fixture construction avoids timing quadratic setup. Reads verify all files.
    q = request(
        s,
        raw,
        [
            dict(
                item_id="review",
                kind="translation",
                prompt="Check translation",
                cue_ids=[],
                window=dict(start_ms=0, end_ms=900),
            )
        ],
    )
    folder = u / "reviews" / q["request_id"]
    persist(folder / "request.json", encode(q))
    prev = None
    for revision in range(2):
        a = dict(
            item_id="review",
            answer_id="ans",
            outcome="suggest",
            memo=f"Suggestion {revision}",
        )
        n = dict(
            note_id="gap",
            category="scope/gap",
            at_ms=2500,
            cue_ids=[],
            memo=f"Memo {i}",
        )
        r = reply(q, sha(encode(q)), [a], [n], prev)
        persist(folder / "responses" / (r["response_id"] + ".json"), encode(r))
        prev = {"response": r}
    msg = notice(s, dict(title="Notice", body=str(i)))
    persist(u / "state/notices" / (msg["notice_id"] + ".json"), encode(msg))


def bench(n, sizes, count, profile):
    m = Meter()
    with sandbox() as root:
        u = setup(root, n, inputs(root, n))
        s, raw = load(u, "r0")
        last = 0
        for k in sizes:
            assert k >= last
            for i in range(last, k):
                seed(u, s, raw, i)
            last = k
            signature = fingerprint(u)
            for _ in range(count):
                assert m.sample("poll", fingerprint, u) == signature
                h = m.sample("handoff", core, "handoff", u)
                assert len(h["answers"]) == len(h["comments"]) == h["notice_count"] == k
                data = m.sample("open", core, "open", u)
                assert len(data["comments"]) == 2 * k
                assert len(m.sample("comments", core, "comments", u)) == 2 * k
                assert len(m.sample("notices", core, "notices", u)) == k
                assert not m.sample("changes", core, "changes", u)["patches"]
            assert m.sample("cli-handoff", run, "handoff", u) == h
            combined = m.sample("cli-context", run, "handoff", u, "--context")
            assert combined["handoff"] == h
            assert combined["comments"] == data["comments"]
            assert combined["status"] == core("status", u)
            assert combined["notices"] == core("notices", u)
            m.report(cues=n, size=k)
        if profile:
            pr = cProfile.Profile()
            pr.runcall(core, "open", u)
            pstats.Stats(pr).strip_dirs().sort_stats("cumulative").print_stats(22)
        m.sample(
            "acknowledge",
            core,
            "acknowledge",
            u,
            "--through",
            s["revision_id"],
            "--token",
            h["checkpoint"]["token"],
        )
        session = Session(SimpleNamespace(unit=u, media=None, audio=0))
        note = capture(
            "gap", session.state["tracks"][1], [], 2300, s["revision_id"], session.limit
        )
        session.notes.append(dict(note, memo="Check again"))
        assert m.sample("comment-save", session.commit)
        target = core("open", u)["snapshot"]
        target["tracks"][1]["cues"][1]["lines"][0]["text"] = "수정"
        patch = m.sample("diff", core, "diff", current(u), target)
        before = current(u)
        m.sample("preview", core, "preview", u, patch)
        assert current(u) == before
        m.sample("apply", core, "apply", u, patch)
        assert current(u) != before
        assert len(m.sample("after-changes", core, "changes", u)["patches"]) == 1
        assert len(core("handoff", u)["comments"]) == last + 1
        m.report(cues=n, size=last)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cues", type=int)
    p.add_argument("sizes", nargs="+", type=int)
    p.add_argument("--count", type=int, default=3)
    p.add_argument("--profile", action="store_true")
    args = p.parse_args()
    bench(args.cues, args.sizes, args.count, args.profile)

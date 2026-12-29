"""Independent editor and project operations on the same synthetic inputs."""

import argparse
from types import SimpleNamespace

from io_meter import Meter, emit, sandbox
from longform import inputs, setup

from kerkizo.api import core
from kerkizo.editor import local
from kerkizo.editor.session import Session
from kerkizo.formats import digest, export, render


def bench(m, n, count):
    with sandbox() as root:
        files = inputs(root, n)
        emit(cues=n, source=[digest(f) for f in files])
        args = SimpleNamespace(
            unit=None,
            media=None,
            lang="ko",
            desktop=True,
            audio=0,
            srt=[p.stem + "=" + str(p) for p in files],
        )
        one = Session(SimpleNamespace(**dict(vars(args), srt=args.srt[:1])))
        doc = root / "roundtrip.subwork"
        dest = root / "copy.srt"
        s = m.sample("open-pair", Session, args)
        m.sample("draft-first", s.save)
        for i in range(count):
            s.ui["at"] = 500 * (i + 1)
            m.sample("position", s.save_position)
            for _ in range(5):
                s.ui["at"] += 10
                m.sample("position-repeat", s.save_position)
            s.ui["bookmarks"] = [s.ui["at"]]
            m.sample("bookmark", s.save)
            m.sample("document-write", s.write, doc, s.expected)
            opened = m.sample(
                "document-open",
                Session,
                SimpleNamespace(**dict(vars(args), document=doc)),
            )
            assert opened.ui["bookmarks"] == s.ui["bookmarks"]
            opened.lease.close()
            m.sample("recent", local.remember, s)
            m.sample("preferences", local.preferences, "ko", 200, 20)
            assert local.read()["recent"][0]["at"] == s.ui["at"]
            m.sample("single-write", one.write, dest, None if not i else one.expected)
            assert dest.read_bytes() == files[0].read_bytes()
            for j, track in enumerate(s.state["tracks"]):
                path = root / f"track-{j}-{i}.srt"
                m.sample("export", export, track, path)
                again = m.sample("import", core, "import", path, "new", "ko", "other")
                assert render(again) == files[j].read_bytes()
        s.lease.close()
        one.lease.close()
        m.sample("draft-list", lambda: list(local.drafts()))
        m.report(cues=n)
        u = m.sample("fixture-and-init", setup, root, n, files)
        args.unit = u
        s = m.sample("project-open", Session, args)
        for i in range(count):
            j = i % n
            key = s.state["tracks"][1]["cues"][j]["cue_id"]
            m.sample(
                "edit", s.edit, 1, "edit", [key], f"수정 {i}", j * 3000, j * 3000 + 2000
            )
            assert m.sample("project-save", s.commit)
            h = m.sample("handoff", core, "handoff", u)
            assert h["base"]["revision_id"] == s.base["revision_id"]
            m.sample("project-history", core, "history", u)
        s.lease.close()
        reopened = m.sample("project-reopen", Session, args)
        assert reopened.state["tracks"] == s.state["tracks"]
        reopened.lease.close()
        m.report(cues=n)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("sizes", nargs="+", type=int)
    p.add_argument("--count", type=int, default=5)
    args = p.parse_args()
    m = Meter()
    for n in args.sizes:
        bench(m, n, args.count)

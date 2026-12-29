import os

import pytest
from recovery import edit, make

from kerkizo import production as prod
from kerkizo.api import core
from kerkizo.store import StaleRead


def test_release(tmp_path):
    u = make(tmp_path)
    with pytest.raises(ValueError, match="nested"):
        with prod.session(u) as w:
            assert w.snapshot["revision_id"] == w.base["revision_id"]
            with prod.session(u):
                pass
    assert core("turn", u)["owner"] == "free" and "KERKIZO_TURN" not in os.environ
    with prod.session(u) as w:
        w.verify_inputs(["inputs/ko.srt"])
        (u / "inputs/ko.srt").write_text("changed")
        with pytest.raises(ValueError, match="input changed"):
            w.check()


def test_after_write(tmp_path, monkeypatch):
    u = make(tmp_path)
    with prod.session(u) as w:
        h = w.prepare("one", edit(u, "둘"))
    calls = []

    def flaky(op, *args):
        if op == "apply":
            calls.append("write")
        if op == "handoff" and calls == ["write"]:
            calls.append("stale")
            raise StaleRead("test")
        return core(op, *args)

    monkeypatch.setattr(prod, "core", flaky)
    for _ in range(2):
        with prod.session(u) as w:
            w.publish("one", approved_sha256=h)
    assert calls == ["write", "stale"] and len(core("history", u)) == 1

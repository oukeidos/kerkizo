import os
from pathlib import Path

import pytest
from io_meter import Meter, sandbox, stats


def test_counter_scope(capsys):
    import json

    m = Meter()
    prev = os.environ.get("XDG_CACHE_HOME")
    with sandbox() as root:
        assert Path(os.environ["XDG_CACHE_HOME"]).parent == root
        p = root / "data"
        payload = b"a" * 65536
        m.sample("noop", lambda: None)
        assert m.sample("write", p.write_bytes, payload) == len(payload)
        assert m.sample("read", p.read_bytes) == payload
        with pytest.raises(FileNotFoundError):
            m.sample("missing", (root / "missing").read_bytes)
        assert not m.active
        m.report()
    assert not root.exists() and os.environ.get("XDG_CACHE_HOME") == prev
    output = capsys.readouterr().out
    assert str(root) not in output
    rows = {r["case"]: r for r in map(json.loads, output.splitlines())}
    assert rows["noop"]["events"] == {}
    assert rows["write"]["events"]["open"] == rows["read"]["events"]["open"] == 1
    assert (
        rows["write"]["io"]["wchar"] >= 65536 and rows["read"]["io"]["rchar"] >= 65536
    )
    assert stats(range(1, 21)) == dict(n=20, median=10.5, mean=10.5, p95=19, maximum=20)


def test_io_regression_limits():
    from io_regression import assess

    row = dict(
        case="position-repeat", ms=stats([1, 2, 3]), io=dict(rchar=450, wchar=288)
    )
    assert not assess(row)
    assert assess(dict(row, ms=stats([1, 2, 11])))
    with pytest.raises(AssertionError):
        assess(dict(row, io=dict(rchar=5_000_000, wchar=288)))
    with pytest.raises(AssertionError):
        assess(dict(row, case="poll", events={"open": 1}))
    with pytest.raises(AssertionError):
        assess(dict(row, case="revisit", events={"subprocess.Popen": 1}))


def test_mixed_regression():
    from compare_perf import compare

    key = ("save", 3000, 100)
    old = {key: 200}
    assert not list(compare(old, {key: 190}))[0]["regression"]
    row = list(compare(old, {key: 380}))[0]
    assert row["regression"] and not row["exceeded"]
    assert list(compare(old, {key: 410}))[0]["exceeded"]
    with pytest.raises(ValueError):
        list(compare(old, {("save", 100, 0): 500}))


def test_mixed_checkpoints_are_distinct(tmp_path):
    from compare_perf import metrics

    p = tmp_path / "run.log"
    p.write_text(
        '{"n": 3000,"groups":100,"opened":150}\n'
        '{"n":3000,"i":1,"cli":405,"save":200,"handoff":76}\n'
        '{"n":3000,"i":10,"cli":420,"save":300,"handoff":90}\n'
    )
    data = metrics(p)
    assert len(data) == 4 and data["cli", 3000, (100, 1)] == 405
    assert data["handoff", 3000, (100, 10)] == 90

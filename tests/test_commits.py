from copy import deepcopy

import pytest
from recovery import edit, make, run
from test_rounds import ask, judge, reply

from kerkizo.api import core
from kerkizo.commit_diff import blocks, compare
from kerkizo.commits import submissions


@pytest.fixture
def unit(tmp_path):
    return make(tmp_path)


def commit(u, name="Work", **spec):
    return core("commit", u, dict(title=name, token=core("log", u)["token"], **spec))


def test_endpoints_and_tag(unit):
    u = unit
    with pytest.raises(ValueError):
        commit(u)
    for t in ("a", "b"):
        core("apply", u, edit(u, t))
    c = commit(u)
    m = dict(title="Demo", token=core("log", u)["token"])
    run("tag", u, m)
    with pytest.raises(ValueError):
        core("tag", u, m)
    with pytest.raises(ValueError):
        core("tag", u, dict(m, token=core("log", u)["token"]))
    core("apply", u, edit(u, "c"))
    d = commit(u)
    data = core("compare-commits", u, "PARENT", c["id"])
    assert (
        data["blocks"] == [[0, 3000]]
        and len(data["events"]) == 1
        and len(data["decisions"]) == 2
    )
    assert (
        core("compare-commits", u, "@Demo", d["id"])["events"][0]["before"][0]["lines"][
            0
        ]["text"]
        == "b"
    )
    assert core("compare-commits", u, c["id"], "HEAD", {"track": "ja"})["events"] == []
    with pytest.raises(ValueError):
        core("compare-commits", u, "HEAD", "ROOT")
    log = core("log", u)
    assert len(log["records"]) == 3
    f = next((u / "state/commits").glob("*.json"))
    f.write_text(f.read_text().replace("Work", "Test").replace("Demo", "Test"))
    with pytest.raises(ValueError):
        core("log", u)


def test_review_only(unit):
    u = unit
    r = ask(u)
    old = core("log", u)
    reply(u, r, "r1", dict(a="Comment"))
    with pytest.raises(ValueError):
        core("commit", u, dict(token=old["token"], title="First review"))
    c = commit(u)
    judge(u)
    d = commit(u)
    a = core("compare-commits", u, "PARENT", c["id"])
    assert len(a["responses"]) == 1 and not a["events"]
    b = core("compare-commits", u, c["id"], d["id"])
    assert not b["events"] and len(b["decisions"]) == 1 and not b["responses"]
    assert b["linked_reviews"][0]["entry"]["memo"] == "Comment"
    assert b["linked_reviews"][0]["result"]["reason"] == "Sample decision"
    assert submissions(core("open", u)["reviews"]) == c["end"]["responses"]


def test_gap():
    def e(n):
        return dict(after=[], before=[dict(display=dict(start_ms=n, end_ms=n + 100))])

    assert blocks([e(1201), e(600), e(0)], 2000, 0) == [[0, 700], [1201, 1301]]
    with pytest.raises(ValueError):
        blocks([], 2000, -1)


def test_links_and_track(unit):
    a = core("open", unit)["snapshot"]
    b = deepcopy(a)
    b["links"].pop()
    assert len(compare(a, b, kind="links")["events"]) == 2
    assert len(compare(a, b, pair=["ja", "ko"])["events"]) == 3
    b["tracks"].pop()
    assert len(compare(a, b, kind="delete")["events"]) == 3

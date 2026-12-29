import shutil

import pytest
from recovery import current, edit, make
from test_commits import commit
from test_document import new
from test_restore_commit import change

from kerkizo import document
from kerkizo.api import core
from kerkizo.series import Series


def publish(p, s):
    q = core("project-plan", p, s)
    return core("project-commit", p, s, "--approve", q["approval"])["id"]


def test_registered(tmp_path):
    u, v = [make(tmp_path, unit=k) for k in ("w1", "w2")]
    p = u.parents[1]
    spec = dict(title="Series", units=dict(w1="HEAD", w2="ROOT"))
    base = current(u)
    a = publish(p, spec)
    assert base == current(u)
    assert core("project-log", p)[0]["id"] == a
    first = core("project-plan", p, spec)
    core("apply", u, edit(u, "Change"))
    c = commit(u)
    with pytest.raises(ValueError):
        core("project-commit", p, spec, "--approve", first["approval"])
    assert len(core("project-log", p)) == 1
    spec["units"]["w1"] = c["id"]
    b = publish(p, spec)
    diff = core("project-diff", p, a, b)
    assert (
        diff["units"]["w1"]["events"] == 1 and diff["units"]["w2"]["status"] == "same"
    )
    assert len(core("project-diff", p, a, b, "w1")["units"]["w1"]["events"]) == 1
    assert not core("history", v)
    with pytest.raises(ValueError):
        publish(p, dict(spec, units={"../w1": "HEAD"}))
    with pytest.raises(ValueError):
        publish(p, dict(spec, units={"unknown": "HEAD"}))


def test_document_in_project(tmp_path):
    u = make(tmp_path)
    p = u.parents[1]
    f = tmp_path / "weekly.subwork"
    core("branch", u, "HEAD", f)
    d = u / "runs" / f.name
    shutil.copyfile(f, d)
    spec = dict(title="Standalone copy", documents={"main": "runs/" + f.name})
    a = publish(p, spec)
    change(f, "Content")
    shutil.copyfile(f, d)
    b = publish(p, spec)
    assert core("project-diff", p, a, b)["documents"]["main"]["events"] == 1
    with pytest.raises(ValueError):
        publish(p, dict(spec, documents={"main": str(d)}))
    out = tmp_path / "copy.subwork"
    core("project-copy", p, a, "main", out)
    assert document.read(out)[0]["tracks"] == core("open", u)["snapshot"]["tracks"]
    with pytest.raises(FileExistsError):
        core("project-copy", p, b, "main", out)


def test_standalone(tmp_path, monkeypatch):
    s, _, f = new(tmp_path, monkeypatch)
    s.write(f)
    spec = {"title": "Working copy"}
    a = publish(f, spec)
    old = f.read_bytes()
    s.edit(0, "add", [], "두 번째", 1100, 1500)
    s.write(f, s.expected)
    q = core("project-plan", f, spec)
    b = publish(f, spec)
    with pytest.raises(ValueError):
        core("project-commit", f, spec, "--approve", q["approval"])
    assert core("project-diff", f, a, b)["documents"]["document"]["events"] == 1
    out = tmp_path / "copy.subwork"
    core("project-copy", f, a, "document", out)
    assert out.read_bytes() == old
    blob = Series(f).blob(core("project-log", f)[0]["documents"]["document"]["sha256"])
    blob.write_bytes(old)
    with pytest.raises(ValueError):
        core("project-copy", f, b, "document", tmp_path / "bad.subwork")


def test_no_partial_record(tmp_path, monkeypatch):
    u = make(tmp_path)
    p = u.parents[1]
    spec = dict(title="Working copy", units={"main": "HEAD"})
    old = core("project-plan", p, spec)
    (tmp_path / "workspace.toml").write_text(
        (tmp_path / "workspace.toml")
        .read_text()
        .replace("read_only=false", "read_only=true")
    )
    with pytest.raises(ValueError):
        core("project-commit", p, spec, "--approve", old["approval"])
    assert not (p / "commits").exists()

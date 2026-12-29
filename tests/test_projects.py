import subprocess
from types import SimpleNamespace

import pytest

from kerkizo.api import core
from kerkizo.editor.projects import create
from kerkizo.editor.session import Session
from kerkizo.workspace import create_project, initialize


def fixture(root, custom=False):
    registry = initialize(root)
    if custom:
        template = root / "templates/project"
        create_project(template)
        (template / "references/custom.txt").write_text("Custom template")
        with registry.open("a") as config:
            config.write('project_template="templates/project"\n')
    video = root / "demo.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=d=2",
            "-c:a",
            "pcm_s16le",
            video,
        ],
        check=True,
    )
    opt = SimpleNamespace(media=video, unit=None, audio=0, srt=[], lang="ja")
    return registry, opt


@pytest.mark.parametrize("custom", [False, True])
def test_create(tmp_path, monkeypatch, custom):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    root = tmp_path / "workspace"
    registry, opt = fixture(root, custom)
    s = Session(opt)
    s.edit(0, "add", [], "朝", 10, 500)
    args = [s, registry, "sample", "Coast", "s01e01", "cut", "ja", "ko"]
    raw = registry.read_bytes()
    with pytest.raises(ValueError):
        create(*args, ["translation:t0"])
    assert registry.read_bytes() == raw and not (root / "projects/sample").exists()
    target = create(*args, ["transcript"])
    assert core("open", target)["snapshot"]["tracks"][0]["role"] == "transcript"
    assert (target.parent.parent / "references/custom.txt").is_file() == custom
    assert target.name == "s01e01"
    assert (target / "inputs/manifest.md").read_text().startswith("# Input video")
    status = (target / "state/STATUS.md").read_text()
    assert "Coast · s01e01" in status and "Initial snapshot registered" in status
    raw = registry.read_bytes()
    with pytest.raises(ValueError):
        create(*args, ["transcript"])
    assert raw == registry.read_bytes()


def test_existing_registry_is_preserved(tmp_path):
    root = tmp_path / "workspace"
    registry = initialize(root)
    registry.write_text("existing")
    with pytest.raises(FileExistsError):
        initialize(root)
    assert registry.read_text() == "existing"

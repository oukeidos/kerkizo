import json
import sys
from pathlib import Path

import pytest

from kerkizo.scratch import run


@pytest.mark.parametrize("status", [0, 3])
def test_cleanup(tmp_path, status):
    log = tmp_path / "record"
    out = tmp_path / "diag"
    command = """
import os, sys, json, pathlib
work = pathlib.Path(os.environ['KERKIZO_TMP'])
assert os.environ['SUBWORK_TMP'] == str(work)
assert os.environ['SUBWORK_ARTIFACTS'] == os.environ['KERKIZO_ARTIFACTS']
assert work.stat().st_mode & 0o077 == 0
assert os.environ['TMPDIR'] == str(work)
art = pathlib.Path(os.environ['KERKIZO_ARTIFACTS']) / 'asr'
art.mkdir()
(work / 'input.wav').write_bytes(b'input')
(art / 'chunk.WAV').write_bytes(b'audio')
(art / 'clip.mp4').write_bytes(b'clip')
(art / 'call.json').write_text('{}')
pathlib.Path(sys.argv[1]).write_text(str(work))
sys.exit(int(sys.argv[2]))
"""
    assert run(out, [sys.executable, "-c", command, str(log), str(status)]) == status
    assert not Path(log.read_text()).exists()
    assert (out / "asr/call.json").read_text() == "{}"
    assert len(list((out / "asr").iterdir())) == 1
    info = json.loads((out / "scratch.json").read_bytes())
    assert info["exit"] == status
    assert set(info["temporary"]) == {"asr/chunk.WAV", "asr/clip.mp4"}
    with pytest.raises(FileExistsError):
        run(out, ["unused"])


def test_diagnostics_failure_preserves_temp(tmp_path, capsys):
    import shutil

    record = tmp_path / "path"
    dest = tmp_path / "diag"
    command = """
import os, pathlib, sys
art = pathlib.Path(os.environ['KERKIZO_ARTIFACTS'])
pathlib.Path(sys.argv[1]).write_text(str(art))
(art / 'call.json').write_text('{}')
(art / 'link').symlink_to('call.json')
"""
    with pytest.raises(ValueError):
        run(dest, [sys.executable, "-c", command, str(record)])
    art = Path(record.read_text())
    assert (art / "call.json").exists() and not (dest / "link").exists()
    assert str(art.parent) in capsys.readouterr().err
    shutil.rmtree(art.parent)


def test_restore_selection(tmp_path):
    import subprocess

    from kerkizo.formats import digest, sha
    from kerkizo.restore_media import extract, relative, restore

    media = tmp_path / "audio.wav"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=0.25", media],
        check=True,
    )
    (tmp_path / "inputs").mkdir()
    (tmp_path / "inputs/media.toml").write_text(
        f'path = "audio.wav"\nmedia_sha256 = "{digest(media)}"\n'
    )
    recipes = {"mix": dict(stream=0, mode="mono")}
    source = extract(media, recipes, tmp_path)["mix"]
    recipes["mix"]["sha256"] = digest(source)
    chunk = b"head" + source.read_bytes()[128:256]
    entry = dict(
        source="mix",
        header=b"head".hex(),
        offset=128,
        size=len(chunk),
        sha256=sha(chunk),
    )
    key = "runs/a/chunks/001.wav"
    plan = dict(
        version=1,
        sources=recipes,
        media_sha256=digest(media),
        files={key: entry, "runs/b.wav": dict(entry, sha256="bad")},
    )
    (tmp_path / "media-restore.json").write_text(json.dumps(plan))
    out = tmp_path / "out"
    restore(tmp_path, tmp_path, out, [key])
    assert (out / key).read_bytes() == chunk and not (out / "runs/b.wav").exists()
    with pytest.raises(FileExistsError):
        restore(tmp_path, tmp_path, out)
    with pytest.raises(ValueError, match="fingerprint"):
        restore(tmp_path, tmp_path, tmp_path / "bad", ["runs/b.wav"])
    for name in ("../outside", "/etc", "x/../y"):
        with pytest.raises(ValueError):
            relative(name)

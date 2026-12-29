import base64
import json
import subprocess
import zipfile

import pytest

from kerkizo.formats import sha
from kerkizo.review import Review, bundle, preview, validate_command
from kerkizo.scratch import publish


def test_shared_assets(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    data = b'<img src="data:image/png;base64,YQ==">'
    for name in ["a.html", "b.html"]:
        (source / name).write_bytes(data)
    dest = tmp_path / "dst"
    publish(source, dest, 0)
    assert len(list((dest / "assets").iterdir())) == 1
    key = "assets/" + sha(b"a") + ".png"
    assert (dest / "a.html").read_text() == f'<img src="{key}">'
    assert (dest / key).read_bytes() == b"a"
    bundle(dest, ["a.html", key], tmp_path / "review.zip")
    with zipfile.ZipFile(tmp_path / "review.zip") as f:
        assert f.read(key) == b"a"
    with pytest.raises(ValueError):
        bundle(dest, ["../src/a.html"], tmp_path / "escape.zip")


def test_preview(tmp_path):
    (tmp_path / "inputs").mkdir()
    (tmp_path / "inputs/media.toml").write_text('path="video.mkv"\naudio_index=0\n')
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=256x144:d=2",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=2",
            tmp_path / "video.mkv",
        ],
        check=True,
    )
    (tmp_path / "track.srt").write_text("1\n00:00:01,000 --> 00:00:01,990\nKerkizo\n")
    dest = tmp_path / "out"
    dest.mkdir()
    preview(tmp_path, "track.srt", 1000, 1800, dest)
    raw = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            dest / "preview.mp4",
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "gray",
            "-",
        ]
    )
    assert max(raw) > 128 and not (dest / "track.srt").exists()


def test_original_archive(tmp_path):
    page = b'<img src="data:image/png;base64,YQ==">'
    compact = b'<img src="a.png">'
    (tmp_path / "a.png").write_bytes(b"a")
    (tmp_path / "a.html").write_bytes(compact)
    z = tmp_path / "original.zip"
    with zipfile.ZipFile(z, "x") as f:
        f.writestr("a.html", page)
    raw = z.read_bytes()
    prefix, tail = raw.split(page)
    files = {
        "a.html": dict(
            page="a.html",
            compact=sha(compact),
            sha256=sha(page),
            edits=[[10, 5, "data:image/png;base64,", "a.png"]],
        ),
        "a.zip": dict(
            members=[[base64.b64encode(prefix).decode(), "a.html", None]],
            tail=base64.b64encode(tail).decode(),
            sha256=sha(raw),
        ),
    }
    (tmp_path / "review-restore.json").write_text(
        json.dumps(dict(version=1, files=files))
    )
    review = Review(tmp_path, tmp_path / "out")
    assert review.restore("a.zip").read_bytes() == raw
    (tmp_path / "a.png").write_bytes(b"other")
    with pytest.raises(ValueError):
        Review(tmp_path, tmp_path / "new").restore("a.html")


def test_invalid_command():
    with pytest.raises(ValueError):
        validate_command(
            dict(
                args=["ffmpeg", "-n", "-i", "../clip.mp4", "out.mp4"],
                outputs={"out.mp4": ""},
            )
        )


def test_ass_movie(tmp_path):
    from kerkizo import ass
    from kerkizo import presentation as pr
    from kerkizo.formats import import_srt
    from kerkizo.review import replay

    test_preview(tmp_path)
    cue = import_srt((tmp_path / "track.srt").read_bytes(), "test", "ko", "other")[
        "cues"
    ][0]
    p = pr.new("test")
    # Draw red above blue even though the blue event comes last.
    for key, color in [("Main", "&H000000FF"), ("Label", "&H00FF0000")]:
        p["styles"][key].update(Fontsize="200", PrimaryColour=color)
    path = tmp_path / "sample.ass"
    path.write_bytes(
        ass.write(
            p,
            [
                (
                    cue,
                    dict(
                        pr.event(p, "k", sign),
                        pos=[960, 250],
                        an=5,
                        layer=int(not sign),
                    ),
                )
                for sign in (False, True)
            ],
        )
    )
    dest = tmp_path / "movie"
    dest.mkdir()
    preview(tmp_path, path.name, 1000, 1800, dest)
    raw = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            dest / "preview.mp4",
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ]
    )
    top = raw[: 256 * 72 * 3]
    assert max(top[::3]) > 160 and max(top[2::3]) < 100 and max(raw[len(top) :]) < 50
    restored = tmp_path / "second"
    restored.mkdir()
    replay(tmp_path, dest / "preview.json", restored)
    assert (dest / "preview.mp4").read_bytes() == (
        restored / "preview.mp4"
    ).read_bytes()
    path.write_bytes(path.read_bytes().replace(b"Kerkizo", b"Updated"))
    with pytest.raises(ValueError, match="input mismatch"):
        replay(tmp_path, dest / "preview.json", restored)
    path.write_bytes(b"bad")
    with pytest.raises(ValueError, match="ASS"):
        preview(tmp_path, path.name, 0, 1000, restored)

"""V3 transition and failure between staging files and switching revisions."""

import json
from hashlib import sha256
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from recovery import current, edit, make

from kerkizo import store
from kerkizo.api import core
from kerkizo.formats import document, validate

root = Path(__file__).resolve().parents[1]
original = root / "schemas/v3-initial"


def test_original_and_extended():
    for name, key in [
        # The English edition describes the same frozen JSON schema.
        ("v3.md", "9e3505e21a465573f247de5c7dc3bb673490a549e9f4c00cd7dc4bc0b09a78b6"),
        (
            "v3.schema.json",
            "b1d1a8e202bfc152e6b52560049853662d1b853a5ed7224a566cc60c161baf37",
        ),
    ]:
        assert sha256((original / name).read_bytes()).hexdigest() == key
    old = Draft202012Validator(json.loads((original / "v3.schema.json").read_bytes()))
    examples = root / "tests/fixtures/v3/review"
    for kind in ["patch", "snapshot", "receipt", "response", "request"]:
        name = "response2" if kind == "response" else kind
        raw = (examples / (name + ".json")).read_bytes()
        data = document(raw, kind)
        old.validate(data)
        if kind == "patch":
            for extra in [
                dict(actor=dict(type="agent", source="cli")),
                dict(operation="edit"),
                dict(protection=[dict(cue_id="x", fields=["text"])]),
            ]:
                upgraded = dict(data, **extra)
                validate(upgraded, "patch")
                assert not old.is_valid(upgraded)
        if kind == "response":
            partial = dict(data, unanswered_ids=["y"])
            validate(partial, "response")
            assert not old.is_valid(partial)


@pytest.mark.parametrize(
    "file",
    [
        "snapshot.json",
        "tracks/ko.srt",
        "parent",
        "patch.json",
        "receipt.json",
        "qa.txt",
    ],
)
def test_damage_before_publish(tmp_path, monkeypatch, file):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    u = make(tmp_path)
    old = current(u)
    patch = edit(u, "새 대사")
    target = (
        store.patch_dir(u, patch["patch_id"])
        if file in ("patch.json", "receipt.json", "qa.txt")
        else store.revision(u, patch["next_revision_id"])
    ) / file

    def damage(stage):
        if stage == "receipt":
            target.write_bytes(b"unexpected external content")

    monkeypatch.setattr(store, "stop", damage)
    with pytest.raises(ValueError, match="staged"):
        core("apply", u, patch)
    assert current(u) == old and target.read_bytes() == b"unexpected external content"
    with pytest.raises(ValueError, match="collision"):
        core("apply", u, patch)
    assert current(u) == old

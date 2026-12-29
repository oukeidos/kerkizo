import json
from pathlib import Path

from jsonschema import Draft202012Validator

from kerkizo.catalog import deliverable
from kerkizo.formats import import_srt, schema, shape


def test_new_and_legacy_shapes():
    old = json.loads(
        (
            Path(__file__).resolve().parents[1] / "schemas/v3-initial/v3.schema.json"
        ).read_bytes()
    )
    validator = Draft202012Validator({"$defs": old["$defs"], "$ref": "#/$defs/track"})
    Draft202012Validator.check_schema(schema)
    raw = b"1\n00:00:00,000 --> 00:00:01,000\nTest\n"
    track = import_srt(raw, "x", "fr", "other")
    assert validator.is_valid(track) and deliverable(track)
    for change in [
        dict(role="reference"),
        dict(archived=True),
        dict(label="A", content="lyrics"),
    ]:
        new = dict(track, **change)
        assert shape(new, "track") and not validator.is_valid(new)

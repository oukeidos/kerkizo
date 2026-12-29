from copy import deepcopy

import pytest

from kerkizo.editor.targets import capture, validate_target

TRACK = dict(
    track_id="ko",
    cues=[
        dict(cue_id=str(i), display=dict(start_ms=i * 1000, end_ms=i * 1000 + 500))
        for i in range(3)
    ],
)


def make(scope, cues=(), interval=None):
    return capture(scope, TRACK, list(cues), 2320, "r1", 4000, interval)


def test_bindings():
    assert make("gap")["at_ms"] == 2320
    assert make("range", interval=(810, 1720))["at_ms"] == 810
    assert "check_tracks" not in make("unit")
    n = make("track")
    assert n["check_tracks"] == ["ko"]
    with pytest.raises(ValueError):
        validate_target(n, [], 4000)
    cues = deepcopy(TRACK["cues"][::2])
    n = make("cue", cues)
    assert n["cue_ids"] == ["0", "2"] and n["at_ms"] == 0
    cues[0]["display"]["end_ms"] = 900
    validate_target(n, [TRACK], 4000)
    with pytest.raises(ValueError, match="Target changed"):
        validate_target(n, [dict(TRACK, cues=cues)], 4000)
    with pytest.raises(ValueError):
        validate_target(n, [dict(TRACK, cues=[])], 4000)
    with pytest.raises(ValueError):
        make("cue")


@pytest.mark.parametrize("span", [None, (0, 0), (900, 80), (-1, 30), (100, 4001)])
def test_bad_ranges(span):
    with pytest.raises(ValueError):
        make("range", interval=span)

"""The display clock must stay smooth and bounded between decoder samples."""

import pytest

from kerkizo.editor.playhead import Playhead


@pytest.mark.parametrize("speed", [0.5, 0.75, 1, 1.25, 1.5])
@pytest.mark.parametrize("hz", [60, 120])
def test_film_rate(speed, hz):
    playhead = Playhead(0, 0, speed)
    poll = 0
    previous = 0
    for i in range(1, 5 * hz):
        now = 1000 * i / hz
        while poll <= now:
            media = poll * speed
            at = round(int(media * 24 / 1000) * 1000 / 24)
            playhead.observe(at, poll, speed)
            poll += 20
        shown = playhead.frame(now, 10000)
        assert shown > previous
        assert abs(shown - now * speed) < 35
        assert shown <= playhead.sample + 75
        previous = shown


def test_speed_and_repeat():
    cursor = Playhead(1000, 0, 1)
    assert cursor.frame(10, 1600) == 1010
    cursor.observe(1040, 40, 0.5)
    assert cursor.frame(60, 1600) == 1050
    assert cursor.frame(80, 1055) == 1055
    cursor.observe(500, 90, 0.5)
    assert cursor.frame(90, 1600) == 500
    cursor.observe(5000, 110, 1)
    assert cursor.frame(110, 6000) == 5000


def test_stall_and_old_clock_sample():
    cursor = Playhead(100, 20, 1)
    assert cursor.frame(40, 1000) == cursor.frame(38, 1000) == 120
    for now in range(60, 2000, 20):
        cursor.observe(100, now, 1)
        assert cursor.frame(now, 1000) <= 175
    cursor.observe(142, 2000, 1)
    assert cursor.frame(2000, 1000) == 142

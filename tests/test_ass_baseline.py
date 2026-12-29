"""Independent synthetic oracle. No product conversion functions."""

import pytest

BODY = [(i * 2500 + 500, i * 2500 + 2300, f"편지 {i}") for i in range(218)]
SIGNS = [
    (0, 500, "우체국"),
    *((i * 2500 + 250, i * 2500 + 2450, f"역 {i}") for i in range(1, 5)),
    (13123, 23567, "북쪽 지점\n안내원"),
]


def expected():
    rows = BODY.copy()
    for i in range(1, 5):
        a, b, t = rows[i]
        rows[i] = (a - 100, b, SIGNS[i][2] + "\n" + t)
    rows[8] = (20500, 22300, "안내원\n편지 8")
    return [SIGNS[0], *rows]


def check(rows):
    assert rows == expected()
    assert all(a[1] <= b[0] for a, b in zip(rows, rows[1:]))


def test_oracle():
    check(expected())
    assert [i for i, (a, b, _) in enumerate(BODY) if a < 23567 and b > 13123] == list(
        range(5, 10)
    )
    for change in [
        [],
        [BODY[8]] * 2,
        [(20500, 22300, "안내원")],
        [(20500, 22300, "북쪽 지점\n편지 8")],
        [(20499, 22300, "안내원\n편지 8")],
    ]:
        bad = expected()
        bad[9:10] = change
        with pytest.raises(AssertionError):
            check(bad)

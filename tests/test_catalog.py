from itertools import product

import pytest

from kerkizo.catalog import check_catalog, deliverable, visible
from kerkizo.formats import tracks


def test_catalog_states():
    for roles in product(
        ("transcript", "translation", "other", "candidate", "reference"), repeat=2
    ):
        for a, b in product((False, True), repeat=2):
            ts = {
                k: dict(
                    track_id=k,
                    role=role,
                    archived=archive,
                    cues=[],
                    **(
                        {"source_track_id": str(1 - i)} if role == "translation" else {}
                    ),
                )
                for i, (k, role, archive) in enumerate(
                    zip("01", roles, (a, b), strict=True)
                )
            }
            valid = not (a and b)
            for i, r in enumerate(roles):
                if r == "translation":
                    valid &= roles[1 - i] == "transcript" and (
                        (a, b)[i] or not (a, b)[1 - i]
                    )
            if not valid:
                with pytest.raises(ValueError):
                    check_catalog(ts)
                continue
            check_catalog(ts)
            assert not any(map(deliverable, ts.values()))
            assert visible(ts) == [
                k for k, hidden in zip("01", (a, b), strict=True) if not hidden
            ]
            assert visible(ts, True) == ["0", "1"]
            before = ts["0"].copy()
            ts["1"] = dict(ts["1"], cues=[{}])
            assert deliverable(ts["1"]) == (
                not b and roles[1] in ("transcript", "translation", "other")
            )
            assert ts["0"] == before


def test_invalid_reference_and_duplicate():
    for k in ("a", "missing"):
        with pytest.raises(ValueError):
            check_catalog({"a": dict(role="translation", source_track_id=k)})
    with pytest.raises(ValueError):
        tracks(dict(tracks=[dict(track_id="a")] * 2))

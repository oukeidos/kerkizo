"""Policy for stable track identities, dependencies and visibility."""

from .formats import require

AUXILIARY = ("candidate", "reference")


def check_catalog(ts):
    """A single transcript parent bounds dependency depth to one."""
    require(any(not t.get("archived") for t in ts.values()), "last active track")
    for tid, t in ts.items():
        source = t.get("source_track_id")
        if t["role"] == "translation":
            require(
                source in ts and source != tid and ts[source]["role"] == "transcript",
                "invalid transcript source",
            )
            require(
                t.get("archived") or not ts[source].get("archived"), "active dependency"
            )
        else:
            require(source is None, "unexpected source")
        if "label" in t:
            require(t["label"].strip(), "blank label")


def visible(ts, include_archived=False):
    return [k for k, t in ts.items() if include_archived or not t.get("archived")]


def deliverable(t):
    return t["role"] not in AUXILIARY and not t.get("archived") and bool(t["cues"])

"""Informational messages, separate from v3 decisions and review submissions."""

from datetime import UTC, datetime

from .formats import bound, parse, require, shape, uid


def validate_message(data, snapshot):
    require(
        isinstance(data, dict)
        and set(data) in ({"title", "body"}, {"title", "body", "window"}),
        "notice needs title, body and optional window",
    )
    for field in ("title", "body"):
        value = data[field]
        require(
            isinstance(value, str) and value.strip() and "\0" not in value,
            "empty notice " + field,
        )
    if "window" in data:
        shape(data["window"], "range")
        bound(data["window"], snapshot["duration_ms"])
    return data


def notice(snapshot, data):
    return dict(
        schema="subwork.notice.v1",
        notice_id=uid(),
        identity=snapshot["identity"],
        revision_id=snapshot["revision_id"],
        created_at=datetime.now(UTC).isoformat(),
        message=validate_message(data, snapshot),
    )


def read_notices(unit, snapshot):
    results = []
    for path in (unit / "state/notices").glob("*.json"):
        value = parse(path.read_bytes())
        require(
            isinstance(value, dict)
            and value.get("schema") == "subwork.notice.v1"
            and value.get("identity") == snapshot["identity"]
            and value.get("notice_id") == path.stem
            and isinstance(value.get("created_at"), str)
            and isinstance(value.get("revision_id"), str),
            "invalid notice origin",
        )
        validate_message(value.get("message"), snapshot)
        results.append(value)
    return sorted(results, key=lambda n: n["created_at"], reverse=True)

"""Insert a literal SRT gloss after an explicitly selected raw-text span."""

import re
from copy import deepcopy

from . import presentation
from .formats import bounds, displayed, displayed_line, require, shape
from .i18n import tr


def _fingerprint(cue):
    # Includes speaker IDs and every hard break. A move or ID remap alone
    # preserves this anchor. Timing and current target ID are checked separately.
    return presentation.digest([cue["layout"], cue["lines"]])


def validate_rule(rule):
    """Check structure only. A stale anchor must remain editable in a saved file."""
    require(
        isinstance(rule, dict)
        and rule.keys() == {"mode", "body_cue_id", "short_text", "anchor", "reason"}
        and rule["mode"] == "inline"
        and isinstance(rule["reason"], str)
        and rule["reason"].strip(),
        tr("Check inline SRT annotation target and evidence"),
    )
    shape(rule["body_cue_id"], "id")
    a = rule["anchor"]
    require(
        isinstance(a, dict)
        and a.keys() == {"line", "start", "quote", "body_sha256", "sign_sha256"}
        and all(type(a[k]) is int and a[k] >= 0 for k in ("line", "start"))
        and isinstance(a["quote"], str)
        and a["quote"].strip()
        and not re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", a["quote"]),
        tr("Recheck annotation line, offset and quote"),
    )
    for k in ("body_sha256", "sign_sha256"):
        shape(a[k], "digest")
    text = rule["short_text"]
    require(
        isinstance(text, str)
        and text.strip()
        and not re.search(
            r"[{}<>\\\x00-\x1f\x7f-\x9f\u2028-\u202e\u2066-\u2069\ufeff]", text
        ),
        tr("Use one line without tags for inline SRT annotations"),
    )


def _position(body, sign, rule):
    validate_rule(rule)
    a = rule["anchor"]
    i, start, quote = a["line"], a["start"], a["quote"]
    l, r = bounds(body)
    require(
        bounds(sign)[0] <= l < r <= bounds(sign)[1],
        tr("Ensure the entire cue fits within the annotation interval"),
    )
    require(
        body["cue_id"] == rule["body_cue_id"]
        and _fingerprint(body) == a["body_sha256"]
        and _fingerprint(sign) == a["sign_sha256"]
        and i < len(body["lines"])
        and body["lines"][i]["text"].startswith(quote, start),
        tr(
            "SRT annotation {cue} · Recheck dialogue, screen text and insertion point"
        ).format(cue=sign["cue_id"]),
    )
    require(len(body["lines"]) <= 2, tr("Inline SRT annotations allow up to two lines"))
    if body["layout"] == "dialogue":
        line = body["lines"][i]
        hidden = len(line["text"]) - len(displayed_line(body, line)) + 2
        require(start >= hidden, tr("Exclude the speaker mark from the quote"))
    require(
        rule["short_text"] not in displayed(body),
        tr("SRT annotation already present in dialogue"),
    )
    return i, start + len(quote)


def make_rule(body, sign, line, start, quote, text, reason):
    """Use zero-based offsets into the stored line, before speaker formatting."""
    rule = dict(
        mode="inline",
        body_cue_id=body["cue_id"],
        short_text=text,
        reason=reason,
        anchor=dict(
            line=line,
            start=start,
            quote=quote,
            body_sha256=_fingerprint(body),
            sign_sha256=_fingerprint(sign),
        ),
    )
    _position(body, sign, rule)
    return rule


def insert(body, sign, rule):
    i, at = _position(body, sign, rule)
    result = deepcopy(body)
    text = body["lines"][i]["text"]
    result["lines"][i]["text"] = text[:at] + rule["short_text"] + text[at:]
    return result


def without_gloss(body, result, rule):
    """Undo exactly the authorized insertion in the final, speaker-formatted text."""
    a = rule["anchor"]
    i = a["line"]
    original = body["lines"][i]
    shift = len(displayed_line(body, original)) - len(original["text"])
    pos = a["start"] + len(a["quote"]) + shift
    lines = displayed(result).split("\n")
    gloss = rule["short_text"]
    require(
        result["display"] == body["display"]
        and i < len(lines)
        and lines[i].startswith(gloss, pos),
        tr("Annotation position or cue timing changed"),
    )
    lines[i] = lines[i][:pos] + lines[i][pos + len(gloss) :]
    return "\n".join(lines)

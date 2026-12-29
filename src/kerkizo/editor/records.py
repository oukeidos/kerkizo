"""Create localized records and recognize follow-ups saved in earlier sessions."""

from functools import cache

from ..i18n import LANGUAGES, catalog, tr


def request(text, history):
    return (
        tr("Follow-up · {text}").format(text=text)
        + "\n\n"
        + tr("[Previous decision]")
        + "\n"
        + history
    )


@cache
def _markers():
    # The Korean catalog preserves the original follow-up delimiters.
    pairs = []
    for language in LANGUAGES:
        translate = catalog(language).gettext
        prefix = translate("Follow-up · {text}").removesuffix("{text}")
        separator = "\n\n" + translate("[Previous decision]") + "\n"
        pairs.append((prefix, separator))
    return pairs


def split_request(memo):
    if "\n\n" in memo:
        for prefix, separator in _markers():
            if memo.startswith(prefix):
                body, sep, history = memo.partition(separator)
                if sep:
                    return tr("Follow-up · {text}").format(
                        text=body.removeprefix(prefix)
                    ), history
    return memo, None


def decision_labels():
    return {
        "pending": tr("Pending"),
        "keep": tr("Keep"),
        "change": tr("Changed"),
        "defer": tr("On hold"),
        "resolved": tr("Hold resolved"),
        "recheck": tr("Recheck"),
    }


def history(previous, result, parent, patch):
    return (
        tr("Previous comment · {text}\nDecision · {decision} · {reason}").format(
            text=previous,
            decision=decision_labels()[result["decision"]],
            reason=result["reason"],
        )
        + "\n"
        + tr("Original item {parent} · Decision record {patch}").format(
            parent=parent, patch=patch
        )
    )


def restore_fields():
    return {
        "text": tr("Text"),
        "display": tr("Display time"),
        "speech": tr("Speech time"),
        "format": tr("Format and combined text"),
        "links": tr("Source link"),
    }


def restore_title(attr):
    return tr("Restore selection · {field}").format(field=restore_fields()[attr])

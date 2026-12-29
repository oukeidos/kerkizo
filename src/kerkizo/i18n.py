"""Process-local UI language. Never change the numeric locale or subtitle language."""

import gettext
import os
from functools import cache
from importlib.resources import files

LANGUAGES = {
    "ko": "한국어",
    "en": "English",
    "ja": "日本語",
    "zh-Hans": "简体中文",
    "zh-Hant": "繁體中文",
}
OPTIONS = ("auto", *LANGUAGES)


def preference(config):
    choice = config.get("ui_language", "en")
    return choice if choice in OPTIONS else "en"


def match(tag):
    """Match a BCP 47 tag or a POSIX locale. A script overrides the region."""
    parts = tag.split(".")[0].split("@")[0].replace("_", "-").lower().split("-")
    base = parts[0]
    if base in ("c", "posix"):
        return "en"
    if base == "zh":
        if "hant" in parts:
            return "zh-Hant"
        if "hans" in parts:
            return "zh-Hans"
        return "zh-Hant" if {"tw", "hk", "mo"}.intersection(parts) else "zh-Hans"
    return base if base in LANGUAGES else None


def option(tag):
    return match(tag) or tag


def resolve(request, environ=None):
    if request != "auto":
        return match(request) or "en"
    env = os.environ if environ is None else environ
    for key in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        for tag in env.get(key, "").split(":"):
            if language := match(tag):
                return language
        if key != "LANGUAGE" and env.get(key):
            break
    return "en"


@cache
def catalog(code):
    if code == "en":
        return gettext.NullTranslations()
    if code not in LANGUAGES:
        raise ValueError(code)
    path = files("kerkizo").joinpath("locale", code, "LC_MESSAGES", "kerkizo.mo")
    with path.open("rb") as stream:
        return gettext.GNUTranslations(stream)


# Tools and library callers can opt in without reading desktop preferences.
# The editor configures its language before importing any label tables.
language = resolve(os.environ.get("KERKIZO_UI_LANG", "en"))
_messages = None


def configure(choice):
    global language, _messages
    language = resolve(choice)
    _messages = catalog(language)


def messages():
    global _messages
    if _messages is None:
        _messages = catalog(language)
    return _messages


def tr(message):
    return messages().gettext(message)


def plural(one, many, count):
    return messages().ngettext(one, many, count)

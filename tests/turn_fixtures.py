"""Synthetic linked tracks and a one-shot external edit."""

from recovery import current
from test_finalization import approve, register

from kerkizo.api import core
from kerkizo.formats import names, tracks


def keys(s):
    return names(tracks(s.base)["ja"]["cues"])


def change(u, fn):
    snap = core("open", u)["snapshot"]
    fn(snap)
    core("apply", u, core("diff", current(u), snap))


def pair(u):
    register(u, "ko")
    approve(u, "ko")

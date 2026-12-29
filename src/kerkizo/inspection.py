"""Cooperative progress for a single read, independent of the UI toolkit."""

from concurrent.futures import CancelledError
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock

from .i18n import tr

_current = ContextVar("inspection", default=None)


class Inspection:
    def __init__(self, output=None):
        self._lock = Lock()
        self._output = output
        self.message = tr("Checking files")
        self.cancelled = self.finished = False

    def cancel(self):
        with self._lock:
            if not self.finished:
                self.cancelled = True
                self.message = tr("Canceling check…")

    def progress(self, message, final=False):
        with self._lock:
            if self.finished:
                return
            if self.cancelled:
                raise CancelledError()
            self.message = message
            self.finished = final
        # The final transition can run under the unit lock. A slow progress
        # consumer must never hold up a writer.
        if self._output and not final:
            self._output(message)


@contextmanager
def tracking(inspection):
    token = _current.set(inspection)
    try:
        yield
    finally:
        _current.reset(token)


def active():
    task = _current.get()
    return task is not None and not task.finished


def report(message):
    if task := _current.get():
        task.progress(message)


def complete():
    # Cross the cancellation boundary before publishing a verified index,
    # acquiring an editor lease or resuming an interrupted save.
    if task := _current.get():
        task.progress(tr("Check complete · Finishing up"), final=True)

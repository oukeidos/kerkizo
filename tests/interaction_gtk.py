"""Time measured GTK actions through the next paint, on an isolated display."""

import sys
import time
from types import SimpleNamespace

from io_gtk import pump
from io_meter import sandbox, stats
from longform import emit, inputs

from kerkizo.editor.app import Editor, GLib
from kerkizo.formats import digest


class Trial(Editor):
    def smoke(self):
        return False


def trial(n, tracks):
    with sandbox() as root:
        files = inputs(root, n)
        emit(n=n, sha=[digest(f) for f in files], tracks=tracks)
        spec = [f"t{i}={files[i % 2]}" for i in range(tracks)]
        before = time.monotonic()
        e = Trial(
            SimpleNamespace(
                media=None, unit=None, audio=0, lang="ko", srt=spec, smoke=True
            )
        )
        pump(lambda: e.list.get_width() > 0)
        clock = e.win.get_frame_clock()

        def paint(fn):
            t = time.monotonic()
            done = []
            hook = clock.connect(
                "after-paint", lambda *_: done.append(time.monotonic())
            )
            try:
                fn()
                e.list.queue_draw()
                pump(lambda: done)
                return (done[-1] - t) * 1000
            finally:
                clock.disconnect(hook)

        paint(lambda: None)
        emit(n=n, first_ms=(time.monotonic() - before) * 1000)

        def search(value):
            e.find.set_text(value)
            e.populate()

        emit(
            n=n,
            search_ms=paint(lambda: search("없는검색결과")),
            restore_ms=paint(lambda: search("")),
        )
        assert len(e.visible) == n

        def select(i):
            e.busy = True
            e.list.unselect_all()
            e.list.select_row(e.list.get_row_at_index(i))
            e.busy = False
            e.select()
            assert e.selection == [e.visible[i]["cue_id"]]

        emit(n=n, selection=stats([paint(lambda: select(i)) for i in range(20)]))
        if e.s.longform():
            assert len(e.list.bound) < 500
        select(0)
        if e.s.longform():
            e.list.multi.select_range(1, 3, False)
        else:
            for i in range(1, 4):
                e.list.select_row(e.list.get_row_at_index(i))
        assert len(e.selection) == 4
        select(n - 2)
        e.neighbor(1)
        assert e.selection == [e.visible[-1]["cue_id"]]
        paint(lambda: None)
        if e.s.longform():
            assert n - 1 in e.list.bound
        while GLib.MainContext.default().pending():
            GLib.MainContext.default().iteration(False)
        e.win.close()


if __name__ == "__main__":
    for n in map(int, sys.argv[1:]):
        trial(n, 2)

"""Real engine round trip on a disposable X11 server and temporary IBus profile."""

import os
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from recovery import make

from kerkizo.api import core
from kerkizo.editor.app import GLib, options, string
from kerkizo.editor.desktop import Desktop
from kerkizo.formats import text


def wait(delay=0.15):
    stop = time.monotonic() + delay
    while time.monotonic() < stop:
        GLib.MainContext.default().iteration(False)
        time.sleep(0.002)


def send(*args):
    p = subprocess.Popen(["xdotool", *map(str, args)])
    while p.poll() is None:
        wait(0.01)
    assert not p.returncode
    wait()


def key(*args):
    send("key", "--delay", "40", *args)


def focus(e):
    from gi.repository import GdkX11

    wait(0.4)
    xid = GdkX11.X11Surface.get_xid(e.win.get_surface())
    send("windowraise", xid, "windowfocus", xid)


def convert(w):
    w.grab_focus()
    wait()
    assert not string(w)
    key(*raw)
    assert w in e.preedit
    if engine == "mozc-jp":
        key("space", "Return")
    elif engine == "hangul":
        key("space", "BackSpace")
    else:
        key("space")
    result = string(w)
    print("committed", repr(result), "preedit", bool(e.preedit))
    assert not e.preedit and result in expected
    return result


if __name__ == "__main__":
    # Only address a fresh, isolated display with its own IBus daemon.
    home = Path.home().resolve()
    if (
        not home.is_relative_to("/tmp")
        or os.getenv("XAUTHORITY") != str(home / "auth")
        or os.getenv("DISPLAY", "").split(".")[0] in ("", ":0")
        or str(home) not in subprocess.check_output(["ibus", "address"], text=True)
    ):
        raise SystemExit("Isolated X11 display and IBus required")
    engine = sys.argv[1]
    assert engine == subprocess.check_output(["ibus", "engine"], text=True).strip()
    raw, expected, switch = {
        "mozc-jp": ("kanji", ("漢字", "感じ"), "Zenkaku_Hankaku"),
        "libpinyin": ("nihao", ("你好",), None),
        "hangul": ("gksrmf", ("한글",), "Hangul"),
    }[engine]
    with TemporaryDirectory() as tmp:
        u = make(Path(tmp))
        core(
            "ask",
            u,
            [
                dict(
                    item_id="one",
                    kind="translation",
                    prompt="확인",
                    window=dict(start_ms=1000, end_ms=2000),
                    cue_ids=[],
                )
            ],
        )
        app = Desktop(options([]))
        assert app.register()
        app.activate()
        opt = options(["--unit", str(u)])
        e = app.launch(opt)
        focus(e)
        e.scope.set_active(2)
        e.note.grab_focus()
        wait()
        if switch:
            key(switch)
        if engine == "hangul":
            e.pin_button.emit("clicked")
            pin = e.anchor
            assert pin
            key("g")
            assert e.note in e.preedit
            key("BackSpace")
            assert e.note not in e.preedit and not string(e.note)
            assert e.anchor is pin
        else:
            key(*raw)
            assert e.note in e.preedit
            key("Escape")
            assert not string(e.note) and not e.preedit
        note = convert(e.note)
        key("ctrl+Return")
        memos = [note]
        if engine == "hangul":
            e.note.grab_focus()
            wait()
            key(
                *"g k s r m f Return q k e c l a Return g k s r m f Return q k e c l a".split(),
                "ctrl+Return",
            )
            memos.append("한글\n받침\n한글\n받침")
        assert sorted(n["memo"] for n in e.s.notes) == sorted(memos)
        e.agent_tab.emit("clicked")
        e.open_item(e.entries[0])
        e.radios["suggest", None].set_active(True)
        reply = convert(e.reply)
        e.record()
        e.cue_tab.emit("clicked")
        e.list.unselect_all()
        e.list.select_row(e.list.get_row_at_index(0))
        wait()
        track = e.track.get_active()
        e.body.grab_focus()
        wait()
        key("ctrl+a", "BackSpace")
        content = convert(e.body)
        key("ctrl+Return")
        assert text(e.current()["cues"][0]) == content
        key("ctrl+s")
        wait(0.7)
        assert not e.s.dirty()
        e.win.close()
        wait()
        e = app.launch(options(["--unit", str(u)]))
        focus(e)
        assert sorted(n["memo"] for n in e.s.submitted_notes) == sorted(memos)
        if engine == "hangul":
            saved = next(n for n in e.s.submitted_notes if n["memo"] == note)
            assert saved["note_id"] == pin["note_id"]
        assert text(e.s.state["tracks"][track]["cues"][0]) == content
        assert any(
            a.get("memo") == reply
            for r in e.s.reviews
            if r["head"]
            for a in r["head"]["response"]["answers"]
        )
        e.win.close()
        print(engine, "comment, reply, cue, save and reopen OK")

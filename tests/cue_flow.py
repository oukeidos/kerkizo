"""Exercise the actual GTK cue controls against disposable linked subtitles."""

import gc
import json
import os
import weakref
from pathlib import Path
from tempfile import TemporaryDirectory

from recovery import make

from kerkizo.editor.app import Editor, options, put, string
from kerkizo.formats import bounds, text


class Trial(Editor):
    def smoke(self):
        return False


def choose(*indices):
    ed.list.unselect_all()
    for index in indices:
        check = ed.list.get_row_at_index(index).get_child().get_first_child()
        check.set_active(True)
    assert len(ed.selected()) == len(indices)


def preview(button):
    assert button.is_sensitive()
    button.emit("clicked")
    assert ed.cue_dialog and ed.s.state == base
    return ed.cue_dialog


def apply_and_restore(v):
    assert v.accept.is_sensitive()
    nxt, keys = v.plan
    count = len(ed.s.undo)
    v.accept.emit("clicked")
    assert ed.cue_dialog is None and ed.s.state == nxt
    assert ed.selection == keys and len(ed.s.undo) == count + 1
    assert not ed.pending and not ed.changed
    saved = json.loads(ed.s.file.read_text())
    assert saved["state"] == nxt and saved["ui"]["pending"] is None
    ed.undo(False)
    assert ed.s.state == base
    ed.undo(True)
    assert ed.s.state == nxt
    ed.undo(False)
    print("preview, apply, draft, undo, redo OK", v.kind)


with TemporaryDirectory() as tmp:
    os.environ["XDG_CACHE_HOME"] = tmp
    os.environ["XDG_CONFIG_HOME"] = tmp
    unit = make(Path(tmp))
    opt = options(["--unit", str(unit)])
    opt.smoke = True
    ed = Trial(opt)
    ed.track.set_active(1)
    base = ed.s.state
    first, second, last = ed.current()["cues"]
    choose(0)
    assert not ed.merge_cue.is_sensitive()
    v = preview(ed.swap_cue)
    assert not v.up.is_sensitive() and v.down.is_sensitive()
    assert [text(c) for c in v.plan[0]["tracks"][1]["cues"]] == ["낮", "아침", "밤"]
    apply_and_restore(v)
    assert ed.slot(first["cue_id"], last)
    v = ed.cue_dialog
    assert [text(c) for c in v.plan[0]["tracks"][1]["cues"]] == ["낮", "밤", "아침"]
    apply_and_restore(v)
    choose(0)
    ed.at = 390
    v = preview(ed.split_cue)
    assert v.slider.get_value() == 390
    assert "0.5초" in v.warning.get_text()
    assert "상대 자막 1개와의 연결을 유지" in v.warning.get_text()
    v.slider.set_value(0)
    assert not v.accept.is_sensitive()
    v.slider.set_value(610)
    buf = v.body.get_buffer()
    buf.place_cursor(buf.get_start_iter())
    assert not v.accept.is_sensitive()
    buf.place_cursor(buf.get_iter_at_offset(1))
    assert [bounds(c) for c in v.plan[0]["tracks"][1]["cues"]][:2] == [
        (0, 610),
        (610, 1000),
    ]
    apply_and_restore(v)
    choose(1)
    v = preview(ed.split_cue)
    assert not v.accept.is_sensitive()
    v.win.close()
    choose(0, 2)
    assert not ed.split_cue.is_sensitive() and not ed.edit_cue.is_sensitive()
    v = preview(ed.merge_cue)
    assert "2번" in v.warning.get_text() and "겹침" in v.warning.get_text()
    put(v.body, "아침\n\n밤")
    assert not v.accept.is_sensitive()
    put(v.body, "아침과 밤")
    assert text(v.plan[0]["tracks"][1]["cues"][0]) == "아침과 밤"
    apply_and_restore(v)
    choose(0)
    v = preview(ed.move_cue)
    v.offset.set_text("1.300")
    assert "1번 → 2번" in v.warning.get_text()
    v.cancel()
    choose(0, 2)
    v = preview(ed.move_cue)
    for bad in ("", "0", "-0.001", "3.001", "nan", "1.2345"):
        v.offset.set_text(bad)
        assert not v.accept.is_sensitive() and v.plan is None
    v.offset.set_text("0.300")
    assert v.accept.get_label() == "0.3초 늦추기"
    assert [bounds(c) for c in v.plan[0]["tracks"][1]["cues"]] == [
        (300, 1300),
        (1000, 2000),
        (2300, 3300),
    ]
    apply_and_restore(v)
    choose(0, 2)
    ed.s.submitted_notes.append(dict(cue_ids=[first["cue_id"]]))
    v = preview(ed.delete_cue)
    assert "코멘트 1개" in v.warning.get_text()
    ed.s.submitted_notes.pop()
    assert v.accept.get_label() == "2개 삭제"
    assert v.plan[0]["tracks"][1]["cues"] == [second]
    assert v.plan[0]["tracks"][0] == base["tracks"][0]
    apply_and_restore(v)
    choose(0)
    put(ed.body, "한글")
    assert not ed.new_cue.is_sensitive()
    v = preview(ed.edit_cue)
    put(v.body, "취소할 글")
    released = weakref.ref(v)
    v.win.close()
    del v
    gc.collect()
    assert released() is None
    assert string(ed.body) == "한글" and ed.pending and ed.s.state == base
    ed.shared.set_active(True)
    v = preview(ed.edit_cue)
    v.body.emit("preedit-changed", "ㅎ")
    assert not v.accept.is_sensitive()
    v.body.emit("preedit-changed", "")
    v.right.set_text("1.250")
    assert bounds(v.plan[0]["tracks"][1]["cues"][1]) == (1250, 2000)
    apply_and_restore(v)
    choose()
    put(ed.body, "저녁")
    v = preview(ed.new_cue)
    assert string(v.body) == "저녁"
    v.left.set_text("3.000")
    v.right.set_text("4.750")
    assert v.plan[0]["tracks"][1]["cues"][-1]["lines"][0]["text"] == "저녁"
    apply_and_restore(v)
    ed.s.edit(1, "add", [], "같은 시작", 0, 1350)
    base = ed.s.state
    ed.refresh()
    choose(0)
    v = preview(ed.swap_cue)
    assert "목록 순서만" in v.info.get_text()
    assert [bounds(c) for c in v.plan[0]["tracks"][1]["cues"]][:2] == [
        (0, 1350),
        (0, 1000),
    ]
    apply_and_restore(v)
    ed.win.close()

with TemporaryDirectory() as tmp:
    from kerkizo.api import core

    os.environ["XDG_CACHE_HOME"] = tmp
    os.environ["XDG_CONFIG_HOME"] = tmp
    unit = make(Path(tmp))
    core("track-state", unit, "ko", "archive")
    ed = Trial(options(["--unit", str(unit), "--smoke"]))
    base = ed.s.state
    choose(0, 1)
    v = preview(ed.merge_cue)
    put(v.body, "朝と昼")
    assert v.accept.is_sensitive()
    v.accept.emit("clicked")
    ed.commit()
    assert core("open", unit)["snapshot"] == ed.s.base
    assert ed.s.base["tracks"][1] == base["tracks"][1]
    ed.win.close()
    print("Archived translation, active source merge and save OK")

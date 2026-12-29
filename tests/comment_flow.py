"""Comment targets in an isolated GTK project, including actual v3 submissions."""

import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from recovery import current, make

from kerkizo.api import core
from kerkizo.editor.app import Editor, GLib, options, put, string


class Trial(Editor):
    def smoke(self):
        return False


def pump(until, seconds=6):
    end = time.monotonic() + seconds
    while not until():
        assert time.monotonic() < end
        GLib.MainContext.default().iteration(False)
        time.sleep(0.003)


with TemporaryDirectory() as temp:
    os.environ["XDG_CACHE_HOME"] = temp
    unit = make(Path(temp))
    opt = SimpleNamespace(unit=unit, media=None, audio=0, smoke=True)
    ed = Trial(opt)
    try:
        pump(lambda: ed.ready and ed.spec and ed.canvas.get_width() > 0)
        ed.scope.set_active(0)
        assert not ed.note.get_editable() and not ed.add_note.get_sensitive()
        for index in (0, 2):
            ed.list.select_row(ed.list.get_row_at_index(index))
        assert "2개" in ed.summary.get_text() and "#3" in ed.cue_details.get_text()
        put(ed.note, "두 대사 확인")
        target = ed.anchor
        ed.track.set_active(1)
        assert ed.anchor is target and "일본어" in ed.summary.get_text()
        ed.pin_button.emit("clicked")
        assert ed.rebinding and not ed.add_note.get_sensitive()
        ed.back_target.emit("clicked")
        assert ed.anchor is target and not ed.rebinding
        ed.addnote()
        ed.scope.set_active(3)
        ed.track_choice.set_active(0)
        assert ed.track.get_active() == 1 and "일본어" in ed.summary.get_text()
        put(ed.note, "트랙 확인")
        ed.addnote()
        assert any(
            n.get("check_tracks") == ["ja"] and n["category"] == "scope/track"
            for n in ed.s.notes
        )
        ed.scope.set_active(4)
        assert "전체 2개" in ed.summary.get_text()
        put(ed.note, "전체 확인")
        ed.addnote()
        ed.scope.set_active(2)
        ed.seek(2320)
        put(ed.note, "현재 위치 확인")
        ed.seek(3200)
        assert (
            "00:02.320" in ed.summary.get_text() and string(ed.note) == "현재 위치 확인"
        )
        ed.addnote()
        print("Cue preview, frozen target, independent track, unit and point OK")
        ed.scope.set_active(1)
        assert not ed.add_note.get_sensitive()
        ed.fit(0)
        ed.seek(2400)
        ed.mark_start.emit("clicked")
        ed.seek(3200)
        ed.mark_end.emit("clicked")
        assert ed.valid_interval() == (2400, 3200)
        ed.note_end.set_text("00:01.000")
        assert not ed.valid_interval() and not ed.range_repeat.get_sensitive()
        ed.clear_range.emit("clicked")
        put(ed.body, "보호할 본문")
        form = ed.form()

        def drag(start, end):
            x = ed.x(start)
            dx = ed.x(end) - x
            ed.begin(None, x, 53)
            ed.drag_preview(None, dx, 0)
            ed.finish(dx)

        drag(3800, 1150)
        assert ed.valid_interval() == (1150, 3800)
        drag(1150, 1700)
        drag(3800, 3500)
        assert ed.valid_interval() == (1700, 3500) and ed.form() == form
        ed.range_repeat.emit("clicked")
        assert ed.region == (1700, 3500, True)
        ed.range_repeat.emit("clicked")
        ed.range_listen.emit("clicked")
        assert ed.region == (1700, 3500, False)
        ed.toggle_play()
        put(ed.note, "정확한 구간")
        ed.seek(4300)
        assert ed.anchor["window"] == dict(start_ms=1700, end_ms=3500)
        ed.addnote()
        assert ed.form() == form and not ed.valid_interval()
        print("Independent interval, reverse drag, handles, listen and loop OK")
        ed.cue_tab.emit("clicked")
        assert len(ed.commented_cues) == 2 and ed.global_notes.get_visible()
        ed.begin(None, ed.x(3200), 119)
        ed.finish(0)
        assert ed.focused_note["category"] == "scope/range" and ed.at == 1700
        assert ed.pages.get_visible_child_name() == "notes"
        assert (
            ed.hit_comment(ed.x(2320), ed.x)
            and ed.focused_note["category"] == "scope/gap"
        )
        ed.fit(2)
        marker = ed.mini.get_width() * 450 / 6000
        ed.mini_begin(None, marker, 8)
        ed.mini_end(None, 0, 0)
        assert ed.focused_note["category"] == "scope/cue" and ed.at == 0
        assert ed.start == 0 and ed.start + ed.width() >= 3000
        assert not ed.hit_comment(ed.x(5200), ed.x)
        assert ed.form() == form
        print("Point, non-contiguous cues, interval and global comment navigation OK")
        ed.undo(False)
        ed.state_filter.set_active(1)
        ed.scope_filter.set_active(2)
        assert len(ed.shown_notes) == 1
        ed.scope_filter.set_active(0)
        ed.commit()
        assert (
            not ed.s.notes and not ed.shown_notes and ed.state_filter.get_active() == 1
        )
        ed.state_filter.set_active(0)
        assert len(ed.shown_notes) == 5
        assert all(n["decision"] == "pending" for n in ed.shown_notes)
        assert not ed.s.dirty()
        ed.state_filter.set_active(1)
        assert not ed.shown_notes
        ed.state_filter.set_active(2)
        ed.check_updates(True)
        pump(lambda: not ed.refreshing)
        assert len(ed.shown_notes) == 5 and len(ed.commented_cues) == 2
        ed.win.close()
        ed = Trial(opt)
        assert len(ed.s.submitted_notes) == 5
        print("Submitted read-only cards, filters, original quotes and reopen OK")
        pump(lambda: ed.ready and ed.spec)
        ed.scope.set_active(1)
        ed.note_start.set_text("00:01.250")
        ed.note_end.set_text("00:03.750")
        put(ed.note, "범위 초안")
        ed.win.close()
        ed = Trial(opt)
        assert ed.valid_interval() == (1250, 3750)
        assert string(ed.note) == "범위 초안" and not ed.changing()
        print("Locked range and draft text restored together OK")
        pump(lambda: ed.ready and ed.spec)
        put(ed.note, "")
        ed.win.close()
        core(
            "ask",
            unit,
            [
                dict(
                    item_id="tone",
                    kind="translation",
                    prompt="말투",
                    cue_ids=[],
                    window=dict(start_ms=500, end_ms=1000),
                )
            ],
        )
        ed = Trial(opt)
        pump(lambda: bool(ed.entries))
        ed.open_item(ed.entries[0])
        put(ed.reply, "내 답변")
        qid = ed.review["request"]["request_id"]
        ed.record(True)
        ed.commit()
        review = next(r for r in ed.s.reviews if r["request"]["request_id"] == qid)
        assert ed.group_for(review)["tone"]["memo"] == "내 답변"
        n = ed.s.submitted_notes[0]
        evidence = dict(
            kind="review",
            response_id=n["response_id"],
            entry_id=n["note_id"],
            response_sha256=n["response_sha256"],
        )
        patch = core(
            "decide",
            current(unit),
            dict(
                base=core("open", unit)["base"],
                issues=[
                    dict(
                        issue_id="test",
                        decision="keep",
                        reason="원문 대조",
                        certainty="confirmed",
                        evidence=[evidence],
                    )
                ],
            ),
        )
        ed.win.close()
        core("apply", unit, patch)
        ed = Trial(opt)
        assert ed.s.submitted_notes[0]["decision"] == "keep"
        assert ed.s.base["revision_id"] == patch["next_revision_id"]
        print("Recorded answers and agent decisions through sequential handoff OK")
    finally:
        ed.win.close()

    local = options([])
    local.smoke = True
    ed = Trial(local)
    try:
        pump(lambda: ed.canvas.get_width() > 100)
        ed.scope.set_active(1)
        ed.note_start.set_text("00:10.000")
        ed.note_end.set_text("00:21.000")
        put(ed.note, "영상이 없는 구간")
        assert ed.length() == 21000
        ed.addnote()
        ed.fit(0)
        assert ed.length() == 21000 and abs(ed.width() - 21000) < 1
        ed.fit(2)
        ed.focus_comment(ed.s.notes[0])
        assert ed.start <= 10000 and ed.start + ed.width() >= 21000
        print("Independent timeline covers comments after last cue OK")
    finally:
        ed.win.close()

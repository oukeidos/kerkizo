"""Run with an isolated cache and a display."""

import os
import traceback
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from recovery import make, run

from kerkizo.editor.app import Editor, Gdk, GLib, put
from kerkizo.formats import text


class Probe(Editor):
    passed = False

    def smoke(self):
        try:
            if not self.ready or not self.spec:
                return True
            assert self.player.prop("aid") == "1"
            self.list.select_row(self.list.get_row_at_index(0))
            # Ordinary clicks replace a selection, explicit modifiers extend it.
            assert len(self.list.get_selected_rows()) == 1
            gesture = SimpleNamespace(
                get_current_event_state=lambda: Gdk.ModifierType.CONTROL_MASK
            )
            self.start_selection(gesture, 1, 1, 1)
            assert len(self.list.get_selected_rows()) == 1
            gesture.get_current_event_state = lambda: 0
            self.start_selection(gesture, 1, 1, 1)
            assert not self.list.get_selected_rows()
            self.list.select_row(self.list.get_row_at_index(0))
            self.list.grab_focus()
            assert self.shortcut(None, Gdk.KEY_Down, 0, 0)
            assert self.at == 1000 and len(self.selected()) == 1
            assert self.shortcut(None, Gdk.KEY_Up, 0, 0)
            assert self.at == 0 and len(self.selected()) == 1
            self.seek(500)
            self.agent_tab.emit("clicked")
            assert (
                self.pages.get_visible_child_name() == "agent"
                and len(self.entries) == 4
            )
            assert len(self.markers) == 3
            self.open_item(self.entries[2])
            assert self.reviewrange == (2700, 3700)
            self.mark_read()
            assert self.item_status(*self.entries[2]) == "read"
            self.open_item(self.entries[3])
            assert not self.reviewrange
            self.mark_read()
            self.inbox_list()
            assert self.agent_tab.get_label().endswith("2")
            self.next_review()
            assert self.blind and self.player.prop("sid") in ("no", "")
            self.record(True)
            assert self.blind and self.player.prop("sid") in ("no", "")
            assert self.is_draft(self.review)
            self.reveal()
            self.radios["select", "a"].set_active(True)
            put(self.reply, "첫 음절 확인")
            self.cue_tab.emit("clicked")
            assert not self.blind
            assert self.open_marker(0, 1)
            self.reveal()
            assert self.reply_value() == (["select", "a"], "첫 음절 확인")
            self.record()
            assert self.is_draft(self.review)
            self.next_review()
            assert self.reviewrange == (1200, 2200) and not self.blind
            put(self.reply, "말투 확인 필요")
            self.record(True)
            assert self.item_status(*self.active_mail) == "held"
            self.open_item(self.entries[0])
            assert self.blind and self.is_draft(self.review)
            self.commit()
            first = self.s.reviews[0]["head"]["response"]
            assert first["answers"][0]["memo"] == "첫 음절 확인"
            assert first["answers"][1]["outcome"] == "hold"
            assert self.agent_tab.get_label().endswith("1")
            self.open_item(self.entries[1])
            self.radios["suggest", None].set_active(True)
            put(self.reply, "낮이네")
            self.record()
            self.commit()
            revised = self.s.reviews[0]["head"]["response"]
            assert revised["supersedes"] == first["response_id"]
            assert revised["answers"][0] == first["answers"][0]
            assert self.agent_tab.get_label().endswith("0")
            print("GTK notices, masking, draft, hold, group submit, correction OK")
            self.unloop()
            self.player.cmd("set", "pause", "yes")
            self.show_tab("cues")
            put(self.body, "아침 朝")
            self.action("edit")
            self.commit()
            self.scope.set_active(2)
            put(self.note, "다시 확인")
            self.addnote()
            self.commit()
            self.seek(500)
            GLib.timeout_add(700, self.check)
        except Exception:
            traceback.print_exc()
            self.win.close()
        return False

    def check(self):
        try:
            print("subtitle", self.player.prop("sub-text"))
            assert "아침 朝" in self.player.prop("sub-text")
            assert (
                text(run("open", self.s.unit)["snapshot"]["tracks"][0]["cues"][0])
                == "아침 朝"
            )
            todo = [x["entry"] for x in run("status", self.s.unit)["unprocessed"]]
            assert len(todo) == 3 and {x.get("item_id") for x in todo} == {
                None,
                "question",
                "translate",
            }
            assert [x["memo"] for x in todo if "note_id" in x] == ["다시 확인"]
            self.passed = True
        finally:
            self.win.close()
        return False


with TemporaryDirectory() as d:
    os.environ["XDG_CACHE_HOME"] = d
    u = make(Path(d))
    c = run("open", u)["snapshot"]["tracks"][0]["cues"][0]
    run(
        "ask",
        u,
        [
            dict(
                item_id="question",
                kind="listening",
                window=c["display"],
                cue_ids=[c["cue_id"]],
                prompt="첫 음절",
                options=[dict(option_id="a", text="朝", pronunciation="아사")],
            ),
            dict(
                item_id="translate",
                kind="translation",
                prompt="말투를 확인해 주세요",
                cue_ids=[],
                window=dict(start_ms=1200, end_ms=2200),
            ),
        ],
    )
    run("notice", u, dict(title="말투", body="반말을 썼습니다."))
    run(
        "notice",
        u,
        dict(
            title="두 대사",
            body="분리했습니다.",
            window=dict(start_ms=2700, end_ms=3700),
        ),
    )
    run(
        "notice",
        u,
        dict(
            title="범위 오류", body="타임코드", window=dict(start_ms=2700, end_ms=7000)
        ),
        fail=2,
    )
    assert len(run("notices", u)) == 2
    app = Probe(SimpleNamespace(unit=u, media=None, audio=0, smoke=True))
    app.loop.run()
    assert app.passed
    print("GTK project review, update, commit and note OK")

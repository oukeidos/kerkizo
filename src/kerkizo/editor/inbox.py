"""Project review and informational messages in the editor side panel."""

from gi.repository import Gtk, Pango

from ..formats import uid
from ..i18n import tr
from . import replies
from .replies import head_id
from .results import Results
from .review_views import ReviewViews, mail_key
from .widgets import center_on, incremental, label, row, scroll, stamp
from .worklog import show_worklog

MAIL_LABELS = {
    "read": tr("Read"),
    "new": tr("New"),
    "withdrawn": tr("Withdrawn"),
    "draft": tr("Drafting"),
    "required": tr("Needs review"),
    "recheck": tr("Recheck"),
    "held": tr("On hold"),
    "done": tr("Done"),
    "answered": tr("Answered"),
    "unsaved": tr("Recorded · Unsaved"),
}
KINDS = {
    "listening": tr("Listening check"),
    "translation": tr("Translation review"),
    "speaker": tr("Speaker identification"),
    "timing": tr("Sync check"),
    "gap": tr("Gap"),
    "other": tr("Review request"),
}
RELATIONS = {
    "previous": tr("Same as previous speaker"),
    "next": tr("Same as next speaker"),
    "both": tr("Same as both"),
    "distinct": tr("Different speaker"),
    "overlap": tr("Overlapping speech"),
}
DECISIONS = {
    "none": tr("None of these"),
    "partial": tr("Partially heard"),
    "confirm": tr("Confirm as is"),
    "suggest": tr("Suggest wording"),
    "hold": tr("On hold"),
}


def paragraph(box, text, css=None):
    w = Gtk.Label(
        label=text,
        xalign=0,
        wrap=True,
        wrap_mode=Pango.WrapMode.WORD_CHAR,
        max_width_chars=38,
    )
    if css:
        w.add_css_class(css)
    box.append(w)
    return w


def masked(item):
    return item.get("blind_first", item["kind"] == "listening")


class Inbox(ReviewViews, Results):
    def setup_inbox(self):
        self.markers = []
        self.reviewrange = None
        self.active_mail = None
        label(self.tab_bar)
        self.agent_tab = self.btn(self.tab_bar, tr("Agent"), self.open_inbox)
        self.agent_tab.add_css_class("agent")
        self.mail_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        self.mail_scroll = Gtk.ScrolledWindow(min_content_height=200, vexpand=True)
        self.mail_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.mail_scroll.set_child(self.mail_box)
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        self.mail_filters(panel)
        panel.append(self.mail_scroll)
        self.pages.add_named(panel, "agent")
        self.update_mail()

    def set_mask(self, hidden):
        self.blind = hidden
        self.update_output()
        self.update_pin()
        for name in (
            "track",
            "compare-tracks",
            "proposals",
            "export-notes",
            "export",
            "all",
            "import",
        ):
            action = self.win.lookup_action(name)
            if action:
                action.set_enabled(not hidden)
        for widget in (
            self.cue_tab,
            self.note_tab,
            self.agent_tab,
            self.conflict_button,
            self.global_notes,
        ):
            widget.set_sensitive(not hidden)
        if hidden:
            self.status.set_text(
                tr("Blind listening · Reveal candidates to edit or compare.")
            )
            self.mask_note = bool(
                self.ui.get("note") or self.note.get_buffer().get_char_count()
            )
        if getattr(self, "mask_note", False):
            self.composer.set_opacity(0 if hidden else 1)
            self.composer.set_sensitive(not hidden)
        self.canvas.queue_draw()

    def end_listening(self):
        self.leave_item()
        self.inbox_list()

    def open_inbox(self):
        self.show_tab("agent")

    def leave_item(self):
        if self.active_mail and self.player:
            self.player.cmd("set", "pause", "yes")
            self.unloop()
        self.active_mail = self.review = self.reviewrange = None
        if self.blind:
            self.set_mask(False)
            self.subtitles()
        self.update_pin()
        self.canvas.queue_draw()

    def group_for(self, review):
        return replies.group(self.ui, review)

    def is_draft(self, review):
        qid = review["request"]["request_id"]
        return bool(self.ui.get("answers", {}).get(qid)) and self.ui.get(
            "answer_heads", {}
        ).get(qid) == head_id(review)

    def item_status(self, review, item):
        if not review:
            return (
                "read"
                if item["notice_id"] in self.ui.get("read_notices", [])
                else "new"
            )
        if item["item_id"] in review.get("withdrawn", {}):
            return "withdrawn"
        key = review["request"]["request_id"] + "/" + item["item_id"]
        draft = self.ui.get("reply_input", {}).get(key)
        if draft and draft["head"] == head_id(review):
            return "draft"
        answer = self.group_for(review).get(item["item_id"])
        if not answer:
            return "required"
        outcome = review.get("decisions", {}).get(answer["answer_id"])
        if outcome:
            return {"recheck": "recheck", "defer": "held"}.get(
                outcome["decision"], "done"
            )
        if answer["outcome"] == "hold":
            return "held"
        saved = review["head"] and answer in review["head"]["response"]["answers"]
        return "answered" if saved else "unsaved"

    def update_mail(self):
        self.entries = [(r, i) for r in self.s.reviews for i in r["request"]["items"]]
        self.entries.extend((None, n) for n in self.s.notices)
        self.markers = []
        pending = 0
        for pair in self.entries:
            review, item = pair
            state = self.item_status(*pair)
            view = self.mail_state(*pair)
            pending += view["new"] or (
                not view["archived"]
                and state not in ("read", "answered", "done", "withdrawn")
            )
            window = (item if review else item["message"]).get("window")
            if window and self.marker_visible(
                view, "questions" if review else "notices", state == "held"
            ):
                self.markers.append((window["start_ms"], pair, state))
        self.agent_tab.set_label(
            tr("Agent · Pending {pending}").format(pending=pending)
        )
        self.agent_tab.set_tooltip_text(
            tr(
                "Recent work and handoff · Count includes pending, unsaved, held and unread items"
            )
        )

    def clear_mail(self):
        self.mail_epoch = object()
        box = self.mail_box
        while box.get_first_child():
            box.remove(box.get_first_child())
        self.mail_scroll.get_vadjustment().set_value(0)
        return box

    def inbox_list(self):
        if self.blind:
            return
        self.return_mail = mail_key(*self.active_mail) if self.active_mail else None
        self.leave_item()
        self.select_page("agent")
        self.mail_controls.set_visible(bool(self.s.unit))
        self.update_mail()
        box = self.clear_mail()
        if not self.s.unit:
            paragraph(
                box,
                tr("Open a project to see agent requests and notices."),
            )
            paragraph(
                box,
                tr(
                    "In standalone mode, leave comments below the video and save them in the work file."
                ),
                "muted",
            )
            return
        show_worklog(self, box)
        if self.s.notice_error:
            paragraph(box, self.s.notice_error)
        visible = self.matching_mail()
        for review_group in (True, False):
            rows = [pair for pair in visible if bool(pair[0]) == review_group]
            line = row(box)
            title = tr("Review requests") if review_group else tr("Notices")
            label(line, f"{title}  {len(rows)}").add_css_class("heading")
            if not rows:
                paragraph(
                    box,
                    tr("No matching requests.")
                    if review_group
                    else tr("No matching notices."),
                    "muted",
                )
            group = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            box.append(group)
            epoch = self.mail_epoch
            incremental(
                group,
                rows,
                self.mail_card,
                lambda: not self.closed and self.mail_epoch is epoch,
            )
        self.mini.queue_draw()

    def mail_card(self, box, pair):
        review, item = pair
        data = item if review else item["message"]
        when = (
            stamp(data["window"]["start_ms"])
            if "window" in data
            else tr("Entire episode")
        )
        kind = KINDS[item["kind"]] if review else tr("Notices")
        button = self.btn(box, "", lambda pair=pair: self.open_item(pair))
        button.add_css_class("mail")
        if self.return_mail == mail_key(*pair):
            center_on(self.mail_scroll, button)
        button.set_tooltip_text(
            tr("Open request and jump to its range.")
            if review
            else tr("Open and read the notice.")
        )
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        button.set_child(card)
        line = row(card)
        label(line, kind + "    " + when).add_css_class("agent-title")
        state = self.mail_state(*pair)
        prefix = ("★ " if state["pinned"] else "") + (
            tr("New result · ") if state["new"] and state["token"] else ""
        )
        line.append(Gtk.Label(label=prefix + MAIL_LABELS[self.item_status(*pair)]))
        title = (
            (
                tr("Blind listening · Listen to the original audio first")
                if masked(item)
                else item["prompt"]
            )
            if review
            else data["title"]
        )
        label(card, title)

    def open_marker(self, ms, scale):
        if self.blind or not self.markers or self.preedit:
            return False
        detail = abs(scale - self.zoom / 1000) < 1e-9
        project = self.x if detail else lambda t: t * scale
        hits = self.agent_hits(project(ms), project)
        if not hits:
            return False
        index = next(
            (i + 1 for i, (_, pair, _) in enumerate(hits) if pair == self.active_mail),
            0,
        )
        self.open_item(hits[index % len(hits)][1])
        return True

    def open_item(self, pair):
        if self.blind:
            self.leave_item()
        self.open_inbox()
        self.active_mail = pair
        self.review, self.item = pair
        data = self.item if self.review else self.item["message"]
        self.set_mask(bool(self.review and masked(self.item)))
        self.update_pin()
        self.subtitles()
        if self.player:
            self.player.cmd("set", "pause", "yes")
        if "window" in data:
            self.reviewrange = tuple(data["window"][k] for k in ("start_ms", "end_ms"))
            self.seek(self.reviewrange[0])
        self.detail()

    def next_review(self):
        if not self.entries:
            raise ValueError(tr("No messages"))
        index = self.entries.index(self.active_mail) + 1 if self.active_mail else 0
        self.open_item(self.entries[index % len(self.entries)])

    def reveal(self):
        self.set_mask(False)
        self.subtitles()
        self.update_pin()
        self.canvas.queue_draw()
        self.detail()

    def mark_read(self):
        key = self.item["notice_id"]
        seen = self.ui.setdefault("read_notices", [])
        if key in seen:
            seen.remove(key)
        else:
            seen.append(key)
        self.changed = True
        self.inbox_list()
        self.flush()

    def detail(self):
        box = self.clear_mail()
        self.mail_controls.set_visible(False)
        nav = row(box)
        if self.blind:
            self.btn(nav, tr("Reveal before returning"), self.end_listening)
        else:
            self.btn(nav, tr("← List"), self.inbox_list, tip="list")
        entries = self.matching_mail()
        label(
            nav,
            f"{entries.index(self.active_mail) + 1} / {len(entries)}"
            if self.active_mail in entries
            else tr("Record"),
        )
        if not self.blind:
            self.btn(nav, tr("Next ›"), self.next_review, tip="next")
            self.view_actions(nav, self.mail_state(*self.active_mail), True)
        item = self.item
        title = KINDS[item["kind"]] if self.review else tr("Notices")
        times = (
            " – ".join(map(stamp, self.reviewrange))
            if self.reviewrange
            else tr("Entire episode")
        )
        paragraph(box, title + "    " + times, "agent-title")
        if (
            self.review
            and self.review["request"]["base"]["revision_id"]
            != self.s.base["revision_id"]
        ):
            paragraph(
                box,
                tr(
                    "This request refers to an earlier subtitle version. Check the original range."
                ),
                "warning",
            )
        if self.blind:
            paragraph(
                box,
                tr(
                    "First listen · Subtitles and candidates are hidden. Listen before revealing them."
                ),
            )
        elif self.review:
            paragraph(box, item["prompt"], "heading")
            if item.get("context"):
                paragraph(box, item["context"], "muted")
        else:
            paragraph(box, item["message"]["title"], "heading")
            if item["revision_id"] != self.s.base["revision_id"]:
                paragraph(
                    box, tr("This notice was written for an earlier base."), "muted"
                )
            paragraph(box, item["message"]["body"])
        if self.reviewrange and self.player:
            line = row(box)
            self.btn(line, tr("▶ Play range"), self.listen, tip="play-range")
            self.btn(line, tr("Loop / Stop"), self.repeat, tip="stop")
            label(line, "F8 · F9").add_css_class("muted")
        if not self.review:
            read = self.item_status(*self.active_mail) == "read"
            self.btn(
                box,
                tr("Mark unread") if read else tr("Mark read"),
                self.mark_read,
                tip="unread" if read else "read",
            )
            return
        if item["item_id"] in self.review.get("withdrawn", {}):
            paragraph(
                box, tr("Withdrawn · ") + self.review["withdrawn"][item["item_id"]]
            )
            return
        if self.blind:
            line = row(box)
            self.btn(
                line, tr("Reveal candidates"), self.reveal, tip="reveal"
            ).add_css_class("suggested-action")
            self.btn(line, tr("On hold"), lambda: self.record(True), tip="hold")
            return
        answer = self.group_for(self.review).get(item["item_id"], {})
        decision = self.review.get("decisions", {}).get(answer.get("answer_id"))
        if decision:
            from .comments import STATUS

            paragraph(
                box,
                STATUS[decision["decision"]] + " · " + decision["reason"],
                "agent-title",
            )
            self.result_actions(
                box,
                decision,
                dict(
                    item,
                    answer_id=answer["answer_id"],
                    response_id=self.review["head"]["response"]["response_id"],
                    response_sha256=self.review["head"]["sha256"],
                ),
            )
        self.answer_form(box)

    def form_key(self):
        return self.review["request"]["request_id"] + "/" + self.item["item_id"]

    def answer_form(self, box):
        item = self.item
        answers = self.group_for(self.review)
        saved = answers.get(item["item_id"], {})
        selected, memo = replies.form(saved)
        draft = self.ui.get("reply_input", {}).get(self.form_key())
        if draft and draft["head"] == head_id(self.review):
            selected, memo = draft["choice"], draft["memo"]
        if saved:
            paragraph(
                box,
                MAIL_LABELS[self.item_status(*self.active_mail)]
                + tr(" · Record again after editing."),
                "muted",
            )
        choices = [
            ("select", o["option_id"], o["text"] + "  " + o.get("pronunciation", ""))
            for o in item.get("options", [])
        ]
        if item["kind"] == "speaker":
            choices.extend(("speaker", k, v) for k, v in RELATIONS.items())
        choices.extend((k, None, v) for k, v in DECISIONS.items() if k != "hold")
        self.radios = {}
        first = None
        for outcome, value, caption in choices:
            radio = Gtk.CheckButton()
            radio.set_child(
                Gtk.Label(
                    label=caption,
                    xalign=0,
                    wrap=True,
                    wrap_mode=Pango.WrapMode.WORD_CHAR,
                    max_width_chars=32,
                )
            )
            if first:
                radio.set_group(first)
            else:
                first = radio
            radio.set_tooltip_text(
                {
                    "select": tr("Choose from the revealed candidates."),
                    "partial": tr("Write only what you heard in the notes."),
                    "suggest": tr("Enter your suggestion in the notes."),
                    "speaker": tr("Record the speaker relationship to adjacent lines."),
                    "confirm": tr("Record confirmation of the current content."),
                    "none": tr("Choose if no candidate fits."),
                }.get(outcome, caption)
            )
            self.radios[outcome, value] = radio
            box.append(radio)
            radio.set_active([outcome, value] == selected)
        self.reply = Gtk.TextView(
            wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=4, left_margin=6
        )
        self.reply.set_tooltip_text(tr("Notes · What you heard or propose"))
        paragraph(box, tr("Notes · Heard text or suggestion"), "muted")
        scroll(box, self.reply, 52)
        self.reply.get_buffer().set_text(memo)
        self.reply.connect(
            "preedit-changed",
            lambda w, s: self.preedit.add(w) if s else self.preedit.discard(w),
        )
        self.reply.get_buffer().connect("changed", self.cache_reply)
        for radio in self.radios.values():
            radio.connect("toggled", self.cache_reply)
        line = row(box)
        self.btn(line, tr("On hold"), lambda: self.record(True), tip="hold")
        self.btn(line, tr("Record reply"), self.record, tip="record").add_css_class(
            "agent"
        )
        self.cancel_input = self.btn(line, tr("Cancel input"), self.cancel_reply)
        self.cancel_input.set_tooltip_text(
            tr(
                "Clear only this item's draft selection and notes and return to its last record."
            )
        )
        self.cancel_input.set_sensitive(
            bool(draft and draft["head"] == head_id(self.review))
        )
        paragraph(
            box,
            tr(
                "Batch {count} / {count2} recorded · Ctrl+S saves recorded replies only."
            ).format(count=len(answers), count2=len(self.review["request"]["items"])),
            "muted",
        )

    def reply_value(self):
        selected = next(
            (list(k) for k, w in self.radios.items() if w.get_active()), [None, None]
        )
        buf = self.reply.get_buffer()
        return selected, buf.get_text(*buf.get_bounds(), True)

    def cache_reply(self, *_):
        choice, memo = self.reply_value()
        replies.update(self.ui, self.review, self.item["item_id"], choice, memo)
        self.cancel_input.set_sensitive(self.form_key() in self.ui["reply_input"])
        self.changed = True

    def cancel_reply(self):
        if self.blind or self.preedit:
            return
        drafts = self.ui.get("reply_input", {})
        key = self.form_key()
        if key not in drafts or drafts[key]["head"] != head_id(self.review):
            return
        del drafts[key]
        self.changed = True
        self.detail()
        self.update_mail()
        self.flush()
        if not self.changed:
            self.status.set_text(tr("Canceled draft input for this item only."))

    def copy_replies(self, ui):
        items = {
            r["request"]["request_id"] + "/" + i["item_id"]: i
            for r in self.s.reviews
            for i in r["request"]["items"]
        }

        def describe(key, answer):
            outcome, value = answer.get(
                "choice",
                [
                    answer.get("outcome"),
                    answer.get("option_id", answer.get("relation")),
                ],
            )
            fields = []
            if outcome == "select":
                option = next(
                    (
                        o
                        for o in items.get(key, {}).get("options", [])
                        if o["option_id"] == value
                    ),
                    {},
                )
                fields.append(tr("Candidate {value}").format(value=value))
                if option.get("text"):
                    fields.append(option["text"])
            elif outcome == "speaker":
                fields.append(tr("Speaker · ") + RELATIONS.get(value, str(value)))
            else:
                fields.append(DECISIONS.get(outcome, outcome or tr("Not selected")))
            fields.extend(answer[k] for k in ("memo", "heard") if answer.get(k))
            return " · ".join(fields)

        for key, answer in ui.get("reply_input", {}).items():
            yield tr("Draft reply · {key} · {value}").format(
                key=key, value=describe(key, answer)
            )
        for qid, group in ui.get("answers", {}).items():
            for item, answer in group.items():
                key = qid + "/" + item
                yield tr("Recorded reply · {key} · {value}").format(
                    key=key, value=describe(key, answer)
                )

    def record(self, hold=False):
        if self.preedit:
            return
        if self.blind and not hold:
            raise ValueError(tr("Show candidates first"))
        (outcome, value), memo = (
            ([None, None], "") if self.blind else self.reply_value()
        )
        if hold:
            if self.blind:
                draft = self.ui.get("reply_input", {}).get(self.form_key())
                if draft and draft["head"] == head_id(self.review):
                    memo = draft["memo"]
            outcome = "hold"
        if not outcome:
            raise ValueError(tr("Choose an answer or put it on hold"))
        if outcome in ("partial", "suggest") and not memo.strip():
            raise ValueError(tr("Enter what you heard or suggest"))
        answer = dict(item_id=self.item["item_id"], answer_id=uid(), outcome=outcome)
        if outcome in ("select", "speaker"):
            answer["option_id" if outcome == "select" else "relation"] = value
        if memo.strip():
            answer["heard" if outcome == "partial" else "memo"] = memo.strip()
        q = self.review["request"]
        qid = q["request_id"]
        group = dict(self.group_for(self.review))
        group[answer["item_id"]] = answer
        self.ui.setdefault("answers", {})[qid] = group
        self.ui.setdefault("answer_heads", {})[qid] = head_id(self.review)
        self.ui.get("reply_input", {}).pop(self.form_key(), None)
        self.changed = True
        self.flush()
        self.update_mail()
        # Deferring a masked question does not authorize revealing its options.
        self.detail()
        self.status.set_text(
            tr("Hold recorded · Unsaved") if hold else tr("Reply recorded · Unsaved")
        )

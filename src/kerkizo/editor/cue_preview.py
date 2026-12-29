"""Preview the exact session change before modifying the editor's draft."""

import re
from decimal import Decimal

from gi.repository import Gdk, Gtk, Pango

from ..formats import bounds, display_count, displayed, text
from ..i18n import plural, tr
from .comments import track_label, wrapped
from .diagnostics import describe as diagnostic
from .style import style
from .widgets import button, entry, label, put, row, scroll, stamp, string


def seconds(ms):
    return f"{ms / 1000:.3f}"


def duration(ms):
    return seconds(ms).rstrip("0").rstrip(".") + tr("s")


def millis(field):
    value = field.get_text().strip().replace(",", ".").replace("−", "-")
    if not re.fullmatch(r"[+-]?(?:\d{1,13}(?:\.\d{0,3})?|\.\d{1,3})", value):
        raise ValueError(
            tr("Enter seconds with up to three decimal places, e.g. 0.300")
        )
    return int(Decimal(value) * 1000)


def length(c):
    a, b = bounds(c)
    return b - a


def short(c):
    s = text(c).replace("\n", " ")
    return s if len(s) <= 30 else s[:29] + "…"


def cell(grid, column, index, value, css=""):
    w = Gtk.Label(
        label=value,
        xalign=0,
        wrap=True,
        wrap_mode=Pango.WrapMode.WORD_CHAR,
        hexpand=column > 0,
        max_width_chars=24 if column else -1,
    )
    if css:
        w.add_css_class(css)
    grid.attach(w, column, index, 1, 1)


def card(box, title, cues, accent=False, replacement=None):
    grid = Gtk.Grid(column_spacing=16, row_spacing=9)
    grid.add_css_class("cue-card")
    box.append(grid)
    titles = (
        [tr("Display duration"), tr("Current line"), tr("After")]
        if replacement
        else [title, tr("Dialogue")]
    )
    for col, value in enumerate(titles):
        cell(grid, col, 0, value, "cue-accent" if accent else "muted")
    for i, c in enumerate(cues, 1):
        a, b = bounds(c)
        cell(grid, 0, i, f"{stamp(a)} – {stamp(b)}\n{duration(b - a)}", "cue-time")
        cell(grid, 1, i, displayed(c), "cue-accent" if accent else "")
        if replacement:
            cell(grid, 2, i, displayed(replacement[i - 1]), "cue-accent")


def impacts(ed, before, after, plan):
    touched = {c["cue_id"] for c in before}
    if after:
        from ..intervals import analyze

        track = plan["tracks"][ed.track.get_active()]
        rows = track["cues"]
        changed = {c["cue_id"] for c in after}
        numbers = {c["cue_id"]: i for i, c in enumerate(rows, 1)}
        hits = [
            tr("{value} and {value2} · {value3}").format(
                value=numbers[a], value2=numbers[b], value3=describe_time(span)
            )
            for (_, a, b), span in analyze({"tracks": [track]}).pairs.items()
            if a in changed or b in changed
        ]
        if hits:
            yield (
                tr("Overlap · After change ")
                + ", ".join(hits[:3])
                + (
                    tr(" and {value} more").format(value=len(hits) - 3)
                    if len(hits) > 3
                    else ""
                )
            )
        from ..quality import DEFAULT

        policy = getattr(ed.s, "qa_policy", DEFAULT)
        for key, kind in (
            ("min_ms", tr("Required limits")),
            ("short_ms", tr("Review limits")),
        ):
            if any(length(c) < policy[key] for c in after):
                yield tr("Some cues are shorter than {kind} {value}.").format(
                    kind=kind, value=duration(policy[key])
                )
                break
        if any(
            display_count(c) * 1000 > policy["speed_cps"] * length(c) for c in after
        ):
            yield tr("Some cues exceed {speed_cps} characters per second.").format(
                speed_cps=policy["speed_cps"]
            )
    from .links import quote_notice

    if message := quote_notice(ed.s.state, plan):
        yield message

    def opposite(snapshot, keys):
        return {
            k
            for link in snapshot["links"]
            for side, other in (
                ("source_ids", "target_ids"),
                ("target_ids", "source_ids"),
            )
            if keys.intersection(link[side])
            for k in link[other]
        }

    linked = opposite(ed.s.state, touched)
    if linked:
        remaining = opposite(plan, {c["cue_id"] for c in after})
        if lost := linked - remaining:
            yield tr(
                "Links to {count} other cues will be removed. Other tracks keep their cues."
            ).format(count=len(lost))
        if kept := linked & remaining:
            yield tr("Keep links to {count} other cues.").format(count=len(kept))
    notes = sum(
        bool(touched.intersection(n.get("cue_ids", [])))
        for n in ed.s.notes + ed.s.submitted_notes
    )
    if notes:
        yield tr(
            "Check targets of {notes} linked comments. Their contents are kept."
        ).format(notes=notes)


class CuePreview:
    def __init__(self, ed, kind, *, key=None, dest=None, delta=300, span=None):
        self.ed = ed
        self.span = span
        self.base = ed.s.state
        self.track = ed.track.get_active()
        self.rows = ed.current()["cues"]
        self.keys = [key] if key else ed.selection.copy()
        ids = set(self.keys)
        self.chosen = [c for c in self.rows if c["cue_id"] in ids]
        n = len(self.chosen)
        if not n and kind != "add":
            raise ValueError(tr("Select a cue in the list first."))
        if kind in ("edit", "split", "swap", "up", "down", "slot") and n != 1:
            raise ValueError(tr("Select exactly one cue."))
        self.index = self.rows.index(self.chosen[0]) if n else None
        self.kind = "swap" if kind in ("up", "down") else kind
        self.dest = dest
        self.plan = None
        self.composing = False
        self.handlers = []
        title, self.verb = {
            "swap": (tr("Swap the two cues?"), tr("Reorder")),
            "slot": (tr("Use this order?"), tr("Reorder")),
            "move": (tr("When should the cues appear?"), tr("Shift")),
            "split": (tr("Where should the cue split?"), tr("Split into two cues")),
            "merge": (
                tr("Merge {n} cues into one?").format(n=n),
                tr("Merge {n}").format(n=n),
            ),
            "delete": (
                plural("Delete {n} cue?", "Delete {n} cues?", n).format(n=n),
                tr("Delete {n}").format(n=n),
            ),
            "edit": (tr("Edit cue text"), tr("Apply edits")),
            "add": (tr("Create a cue"), tr("Add cue")),
        }[self.kind]
        win = self.win = Gtk.Window(
            title=tr("Preview cue changes"),
            modal=True,
            transient_for=ed.win,
            destroy_with_parent=True,
            default_width=580,
        )
        if self.kind in ("edit", "add", "merge", "move", "split"):
            height = 565 if self.kind != "add" else 470
            win.set_default_size(580, min(height, max(380, ed.win.get_height() - 90)))
        style(win)
        outer = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=10,
            margin_start=18,
            margin_end=18,
            margin_top=15,
            margin_bottom=15,
        )
        win.set_child(outer)
        name = track_label(ed.current())
        label(outer, tr("Preview changes / {name}").format(name=name)).add_css_class(
            "cue-accent"
        )
        label(outer, title).add_css_class("cue-title")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        sw = scroll(outer, box, 140)
        sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sw.set_max_content_height(max(260, min(550, ed.win.get_height() - 250)))
        sw.set_propagate_natural_height(True)
        sw.set_vexpand(True)
        self.info = wrapped(box)
        self.info.add_css_class("muted")
        self.tools = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        box.append(self.tools)
        self.result = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.append(self.result)
        self.warning = wrapped(outer)
        self.warning.set_lines(5)
        self.warning.set_ellipsize(Pango.EllipsizeMode.END)
        self.warning.add_css_class("warning")
        self.error = wrapped(outer)
        self.error.add_css_class("cue-error")
        foot = row(outer)
        label(foot, tr("You can undo after applying")).add_css_class("muted")
        button(foot, tr("Cancel"), self.cancel, tip="cancel")
        self.accept = button(foot, self.verb, self.apply)
        self.accept.set_tooltip_text(tr("Apply this preview. Undo with Ctrl+Z."))
        self.accept.add_css_class(
            "cue-danger" if kind == "delete" else "suggested-action"
        )
        win.connect("close-request", self.close)
        controller = Gtk.EventControllerKey()
        controller.connect("key-pressed", self.key_pressed)
        win.add_controller(controller)
        self.build(kind, delta)
        self.update()

    def watch(self, widget, signal):
        self.handlers.append((widget, widget.connect(signal, self.update)))

    def cancel(self):
        self.win.close()

    def close(self, *_):
        self.ed.cue_dialog = None
        for widget, handle in self.handlers:
            widget.disconnect(handle)
        self.handlers.clear()
        # Break signal cycles when dismissed, including from the title bar.
        for name, value in vars(self).items():
            if isinstance(value, Gtk.Widget):
                setattr(self, name, None)
        return False

    def key_pressed(self, _, key, *args):
        if key == Gdk.KEY_Escape and not self.composing:
            self.win.close()
            return True
        return False

    def build(self, kind, delta):
        box = self.tools
        if self.kind == "swap":
            self.direction = (
                kind
                if kind != "swap"
                else ("down" if self.index + 1 < len(self.rows) else "up")
            )
            actions = row(box)
            actions.set_homogeneous(True)
            for k, caption, valid in (
                ("up", tr("↑ Swap with previous"), self.index > 0),
                ("down", tr("↓ Swap with next"), self.index + 1 < len(self.rows)),
            ):
                b = button(actions, caption, lambda k=k: self.choose(k))
                b.set_sensitive(valid)
                b.set_tooltip_text(
                    tr("Check order and timing after the swap.")
                    if valid
                    else tr("No neighboring cue in this direction.")
                )
                setattr(self, k, b)
            if not getattr(self, self.direction).get_sensitive():
                self.direction = "down" if self.direction == "up" else "up"
        elif kind == "move":
            self.info.set_text(
                tr(
                    "Move both edges, preserving durations and gaps between selected cues."
                )
            )
            line = row(box)
            label(
                line, tr("Shift (seconds) · Negative for earlier, positive for later")
            )
            self.offset = entry(line, seconds(delta), 10)
            self.watch(self.offset, "changed")
            actions = row(box)
            actions.set_homogeneous(True)
            for step in (-500, -100, 100, 500):
                button(
                    actions,
                    ("−" if step < 0 else "+") + duration(abs(step)),
                    lambda d=step: self.nudge(d),
                ).set_tooltip_text(
                    tr("Add {step} ms to the shift.").format(step=f"{step:+d}")
                )
        elif kind == "split":
            self.split_controls()
        elif kind in ("edit", "add", "merge"):
            self.text_controls()
        elif kind == "delete":
            self.info.set_text(
                tr(
                    "Delete only the cues below in this track. Keep other tracks and video."
                )
            )

    def choose(self, k):
        self.direction = k
        self.update()

    def nudge(self, d):
        try:
            value = millis(self.offset)
        except ValueError:
            value = 0
        self.offset.set_text(seconds(value + d))

    def text_controls(self):
        l, r, value, dialogue = self.ed.form()
        if self.kind == "merge":
            self.info.set_text(
                tr(
                    "Show one cue from first start to last end. You can edit the merged text."
                )
            )
            value = "\n".join(map(text, self.chosen))
        else:
            if self.span:
                l, r = self.span
                value, dialogue = "", False
            elif self.kind == "add" and self.chosen:
                a = max(bounds(c)[1] for c in self.chosen)
                l, r, value, dialogue = a, min(a + 1000, self.ed.s.limit), "", False
            self.info.set_text(
                tr("Start and end are in seconds. Check duration and text below.")
            )
            line = row(self.tools)
            for field, caption, v in (
                ("left", tr("Start (s)"), l),
                ("right", tr("End (s)"), r),
            ):
                label(line, caption)
                w = entry(
                    line,
                    seconds(int(v))
                    if str(v).lstrip("-").isdigit() and len(str(v)) < 18
                    else "",
                    10,
                )
                self.watch(w, "changed")
                setattr(self, field, w)
            self.dialogue = Gtk.CheckButton(label=tr("Two speakers"), active=dialogue)
            line.append(self.dialogue)
            self.watch(self.dialogue, "toggled")
        self.body = Gtk.TextView(
            wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=8, top_margin=4
        )
        scroll(self.tools, self.body, 65)
        put(self.body, value)
        self.body.connect("preedit-changed", self.preedit)
        self.watch(self.body.get_buffer(), "changed")
        self.win.set_focus(self.body)

    def preedit(self, _, s):
        self.composing = bool(s)
        self.accept.set_sensitive(not s and self.plan is not None)

    def split_controls(self):
        self.info.set_text(
            tr(
                "Click or use arrow keys to split the text. Adjust the time with the slider."
            )
        )
        c = self.chosen[0]
        a, b = bounds(c)
        value = text(c)
        self.body = Gtk.TextView(
            editable=False,
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
            left_margin=8,
            top_margin=4,
        )
        scroll(self.tools, self.body, 56)
        put(self.body, value)
        buf = self.body.get_buffer()
        cursor = self.ed.body.get_buffer().props.cursor_position
        valid = [
            i
            for i in range(1, len(value))
            if value[:i].strip()
            and value[i:].strip()
            and buf.get_iter_at_offset(i).is_cursor_position()
        ]
        if cursor not in valid:
            cursor = min(
                valid,
                key=lambda i: (not value[i].isspace(), abs(i - len(value) / 2)),
                default=0,
            )
        buf.place_cursor(buf.get_iter_at_offset(cursor))
        self.win.set_focus(self.body)
        self.split_time = label(self.tools)
        self.slider = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, a, b, 1)
        self.slider.set_value(self.ed.at if a < self.ed.at < b else (a + b) // 2)
        self.tools.append(self.slider)
        self.watch(buf, "notify::cursor-position")
        self.watch(self.slider, "value-changed")

    def parameters(self):
        k = self.kind
        if k == "swap":
            for name in ("up", "down"):
                w = getattr(self, name)
                (w.add_css_class if name == self.direction else w.remove_css_class)(
                    "cue-active"
                )
            if not getattr(self, self.direction).get_sensitive():
                raise ValueError(tr("No adjacent cue to swap."))
            return self.direction, {}
        if k == "slot":
            return k, dict(l=self.dest)
        if k == "move":
            d = millis(self.offset)
            if not d:
                raise ValueError(
                    tr("Enter a shift, e.g. −0.300 to move 0.3 seconds earlier")
                )
            if any(
                bounds(c)[0] + d < 0 or bounds(c)[1] + d > self.ed.s.limit
                for c in self.chosen
            ):
                raise ValueError(
                    tr("The shift goes before zero or past the end of the video.")
                )
            self.accept.set_label(
                (tr("{time} later") if d > 0 else tr("{time} earlier")).format(
                    time=duration(abs(d))
                )
            )
            return k, dict(l=d)
        if k == "split":
            pos = self.body.get_buffer().props.cursor_position
            value = string(self.body)
            at = round(self.slider.get_value())
            a, b = bounds(self.chosen[0])
            self.split_time.set_text(
                tr("Split at {value} · Before {value2} / After {value3}").format(
                    value=stamp(at), value2=duration(at - a), value3=duration(b - at)
                )
            )
            if not (
                value[:pos].strip()
                and value[pos:].strip()
                and self.body.get_buffer().get_iter_at_offset(pos).is_cursor_position()
            ):
                raise ValueError(tr("Choose a split with text on both sides."))
            if not a < at < b:
                raise ValueError(tr("Move the slider between cue start and end."))
            return k, dict(l=at, cut=pos, value=value)
        if k == "delete":
            return k, {}
        value = string(self.body)
        if not all(line.strip() for line in value.split("\n")):
            raise ValueError(tr("Enter text without blank lines."))
        if k == "merge":
            return k, dict(value=value)
        l, r = millis(self.left), millis(self.right)
        if not 0 <= l < r <= self.ed.s.limit:
            raise ValueError(tr("Start before end, within the video."))
        return k, dict(
            value=value,
            l=l,
            r=r,
            dialogue=self.dialogue.get_active(),
            shared=self.ed.shared.get_active(),
        )

    def update(self, *_):
        if not self.win:
            return
        self.plan = None
        self.accept.set_label(self.verb)
        self.accept.set_sensitive(False)
        while child := self.result.get_first_child():
            self.result.remove(child)
        self.warning.set_text("")
        self.warning.set_visible(False)
        try:
            kind, kwargs = self.parameters()
            plan = self.ed.s.prepare_edit(self.track, kind, self.keys, **kwargs)
            if plan[0] == self.base:
                raise ValueError(tr("Edit text or display time."))
        except ValueError as exc:
            self.error.set_text(diagnostic(exc))
            self.error.set_visible(True)
            if self.kind != "add":
                card(self.result, tr("Current"), self.chosen)
            return
        self.error.set_visible(False)
        self.render(*plan)
        self.plan = plan
        self.accept.set_sensitive(not self.composing)

    def render(self, nxt, keys):
        rows = nxt["tracks"][self.track]["cues"]
        k = self.kind
        if k in ("swap", "slot"):
            end = (
                self.dest
                if k == "slot"
                else self.index + (-1 if self.direction == "up" else 1)
            )
            start, stop = sorted([self.index, end])
            before = self.rows[start : stop + 1]
            after = rows[start : stop + 1]
            if bounds(before[0])[0] == bounds(before[-1])[0]:
                self.info.set_text(
                    tr(
                        "Same start time. Only list order changes, end times stay unchanged."
                    )
                )
                card(self.result, tr("Current order"), before)
                card(self.result, tr("After"), after, True)
            else:
                self.info.set_text(
                    tr("Swap the display times of both lines.")
                    if k == "swap"
                    else tr("Reorder lines here without changing display times.")
                )
                card(self.result, "", before, replacement=after)
                lengths = {c["cue_id"]: length(c) for c in after}
                for c in before:
                    new = lengths[c["cue_id"]]
                    if new < length(c):
                        wrapped(
                            self.result,
                            tr("“{value}” shortens from {value2} to {value3}.").format(
                                value=short(c),
                                value2=duration(length(c)),
                                value3=duration(new),
                            ),
                        )
        else:
            before = self.chosen if k != "add" else []
            ids = set(keys)
            after = [c for c in rows if c["cue_id"] in ids]
            if k == "edit":
                prev = {c["cue_id"]: c for c in self.rows}
                after = [c for c in rows if c != prev[c["cue_id"]]]
                before = [prev[c["cue_id"]] for c in after]
            if before:
                card(
                    self.result,
                    tr("Cues to delete") if k == "delete" else tr("Current"),
                    before,
                )
            if after:
                card(
                    self.result,
                    {
                        "add": tr("After adding"),
                        "edit": tr("After editing"),
                        "move": tr("After shifting"),
                        "merge": tr("After merging"),
                        "split": tr("After splitting"),
                    }[k],
                    after,
                    True,
                )
        warnings = list(impacts(self.ed, before, after, nxt))
        if k in ("move", "edit"):
            old_positions = {c["cue_id"]: i for i, c in enumerate(self.rows, 1)}
            moves = [
                tr("Cue {value} → {i}").format(value=old_positions[c["cue_id"]], i=i)
                for i, c in enumerate(rows, 1)
                if c["cue_id"] in ids and old_positions[c["cue_id"]] != i
            ]
            if moves:
                suffix = (
                    tr(" and {value} more").format(value=len(moves) - 3)
                    if len(moves) > 3
                    else ""
                )
                warnings.insert(
                    0,
                    tr("Display order also changes. ") + ", ".join(moves[:3]) + suffix,
                )
        self.warning.set_text("\n".join(warnings))
        self.warning.set_tooltip_text(self.warning.get_text() or None)
        self.warning.set_visible(bool(warnings))

    def apply(self):
        if self.composing or self.plan is None:
            return
        if self.ed.s.state is not self.base or self.ed.track.get_active() != self.track:
            self.error.set_text(tr("Edits changed. Cancel and reopen."))
            self.error.set_visible(True)
            self.accept.set_sensitive(False)
            return
        self.ed.guard(lambda: self.ed.apply_cues(self.plan))
        self.win.close()


def describe_time(span):
    start, stop = span
    return tr("Overlap {value} ms · From {start} ms").format(
        value=stop - start, start=start
    )


def describe_change(item):
    if item.kind == "reduced":
        l, r = item.before
        return tr("Overlap reduced from {value} ms · Remaining {value2}").format(
            value=r - l, value2=describe_time(item.after)
        )
    return describe_time(item.after)

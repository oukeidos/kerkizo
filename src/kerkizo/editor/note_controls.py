"""Named line sizes and exact SRT insertion points in the presentation inspector."""

from gi.repository import Gtk

from .. import inline
from .. import presentation as pr
from ..formats import bounds, displayed, require
from ..i18n import tr
from .diagnostics import describe as diagnostic
from .widgets import combo, entry, label, row, scroll, stamp


def paragraph(box):
    w = Gtk.Label(xalign=0, wrap=True)
    box.append(w)
    return w


class SharedSizes:
    """Populate a draft. Only the inspector's Apply action commits it."""

    def __init__(self, inspector):
        self.owner = inspector
        self.key = inspector.k
        self.styles = inspector.p.get("line_styles", {})
        self.original = inspector.p["events"].get(self.key, {}).get("line_style")
        names = sorted(
            n for n, v in self.styles.items() if len(v) == len(inspector.line_sizes)
        )
        self.names = [None, "", *names]
        box = inspector.box
        options = row(box)
        self.select = combo(
            options,
            [
                tr("Individual sizes · Unlink"),
                tr("New shared format"),
                *(tr("Format · ") + n for n in names),
            ],
            self.names.index(self.original),
        )
        self.operation = combo(
            options, [tr("Link"), tr("Edit shared format"), tr("Delete shared format")]
        )
        self.name_row = row(box)
        label(self.name_row, tr("Shared format name"))
        self.name = entry(self.name_row, "", 26)
        self.name.set_placeholder_text(tr("Example · Note"))
        self.details = paragraph(box)
        self.scope = Gtk.TextView(editable=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.list = scroll(box, self.scope, 115)
        self.select.connect("changed", self.choose)
        self.operation.connect("changed", self.update)
        self.choose()

    def selected(self):
        return self.names[self.select.get_active()]

    def choose(self, *_):
        if self.operation.get_active():
            self.operation.set_active(0)
        else:
            self.update()

    def update(self, *_):
        name = self.selected()
        action = self.operation.get_active()
        owner = self.owner
        self.operation.set_visible(bool(name))
        self.name_row.set_visible(name == "" or action == 1)
        self.name.set_text(name or "")
        writable = not name or action == 1
        for i, field in enumerate(owner.line_sizes):
            if name:
                field.set_text(str(self.styles[name][i] or ""))
            field.set_sensitive(writable)
        owner.reset_sizes.set_sensitive(writable)
        if hasattr(owner, "presets"):
            owner.presets.set_sensitive(writable)
        self.list.set_visible(bool(name))
        if not name:
            self.details.set_text(
                tr("Name these sizes to share within this copy.")
                if name == ""
                else tr(
                    "Only this cue changes. Create a shared format or choose one with the same line count."
                )
            )
            return

        linked = set(pr.style_usage(owner.p)[name]["cue_ids"])
        n = len(linked)
        if action == 2:
            note = tr(
                "Unlink {n} cues and delete format. Each cue retains its sizes."
            ).format(n=n)
        else:
            linked.add(self.key)
            note = (
                tr("Name and size changes apply to the {count} cues below.").format(
                    count=len(linked)
                )
                if action == 1
                else tr(
                    "Linked now {n} · After applying {count}. Choose individual sizes to change this cue only."
                ).format(n=n, count=len(linked))
            )
        self.details.set_text(note)
        rows = []
        for track in owner.state["tracks"]:
            for c in track["cues"]:
                if c["cue_id"] in linked:
                    l, r = bounds(c)
                    active = tr("Current · ") if c["cue_id"] == self.key else ""
                    text = displayed(c).replace("\n", " / ")
                    rows.append(
                        (
                            l,
                            f"{active}{track['track_id']}   {stamp(l)}–{stamp(r)}   {text}",
                        )
                    )
        self.scope.get_buffer().set_text("\n".join(s for _, s in sorted(rows)))

    def apply(self, p, sizes):
        key, name = self.key, self.selected()
        action = self.operation.get_active()
        if name is None:
            if self.original:
                pr.change_styles(p, line_links={key: None})
            pr.set_sizes(p["events"], key, sizes if any(sizes) else None)
        elif action == 2:
            pr.change_styles(p, line_styles={name: None})
        elif name and action == 0:
            pr.change_styles(p, line_links={key: name})
        else:
            new = self.name.get_text().strip()
            require(
                new and (new == name or new not in self.styles),
                tr("Check the new format name"),
            )
            require(any(sizes), tr("Specify at least one line size for shared formats"))
            pr.change_styles(
                p,
                rename_styles={name: new} if name and name != new else None,
                line_styles={new: sizes},
                line_links={key: new},
            )


class InlineChoice:
    """Keep storage offsets separate from the speaker-formatted preview."""

    def __init__(self, box, sign, rule):
        self.sign = sign
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.append(self.box)
        query = row(self.box)
        label(query, tr("Text to find"))
        self.quote = entry(query, rule.get("anchor", {}).get("quote", ""), 26)
        self.quote.set_placeholder_text(tr("Enter verbatim from dialogue"))
        self.match = combo(row(self.box), [tr("Choose insertion point")])
        field = row(self.box)
        label(field, tr("Text to insert"))
        self.text = entry(field, rule.get("short_text", ""), 26)
        self.text.set_placeholder_text(tr("Include parentheses, e.g. (lighthouse)"))
        self.preview = paragraph(self.box)
        self.body = None
        self.positions = [None]
        self.quote.connect("changed", self.search)
        self.match.connect("changed", self.show)
        self.text.connect("changed", self.show)

    def select(self, body, rule=None):
        self.body = body
        self.search()
        if rule and rule.get("mode") == "inline":
            try:
                require(body, tr("Select dialogue"))
                inline.insert(body, self.sign, rule)
                anchor = rule["anchor"]
                index = self.positions.index((anchor["line"], anchor["start"]))
                self.match.set_active(index)
            except ValueError:
                # Never re-anchor to an identical word after either cue changed.
                self.preview.set_text(
                    tr(
                        "Dialogue or screen text changed. Check the dialogue and insertion point."
                    )
                )

    def search(self, *_):
        self.match.remove_all()
        self.match.append_text(tr("Choose insertion point"))
        self.positions = [None]
        quote = self.quote.get_text()
        if self.body and quote.strip():
            for i, line in enumerate(self.body["lines"]):
                text = line["text"]
                start = text.find(quote)
                while start != -1:
                    end = start + len(quote)
                    shown = quote if len(quote) < 18 else quote[:8] + "…" + quote[-8:]
                    context = (
                        text[max(0, start - 10) : start]
                        + "【"
                        + shown
                        + "】"
                        + text[end : end + 10]
                    )
                    self.match.append_text(
                        tr("Line {value}, character {value2} · {context}").format(
                            value=i + 1, value2=start + 1, context=context
                        )
                    )
                    self.positions.append((i, start))
                    start = text.find(quote, start + 1)
        self.match.set_active(0)

    def fields(self):
        return self.quote.get_text(), self.match.get_active(), self.text.get_text()

    def rule(self, reason):
        require(self.body, tr("Select dialogue within the screen interval"))
        require(self.match.get_active() > 0, tr("Select an insertion point"))
        line, start = self.positions[self.match.get_active()]
        return inline.make_rule(
            self.body,
            self.sign,
            line,
            start,
            self.quote.get_text(),
            self.text.get_text(),
            reason,
        )

    def show(self, *_):
        if not self.body:
            hint = tr("Choose dialogue contained in the on-screen interval.")
        elif not self.quote.get_text().strip():
            hint = displayed(self.body)
        elif len(self.positions) == 1:
            hint = tr("No matches.  ") + displayed(self.body)
        elif self.match.get_active() <= 0:
            hint = tr("Found {value} matches. Choose where to insert.").format(
                value=len(self.positions) - 1
            )
        else:
            try:
                value = inline.insert(self.body, self.sign, self.rule(tr("Preview")))
                hint = "SRT  " + displayed(value)
            except ValueError as exc:
                hint = diagnostic(exc)
        self.preview.set_text(hint)

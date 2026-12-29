"""Presentation inspector. All edits go through the ordinary session undo stack."""

from copy import deepcopy

from gi.repository import GLib, Gtk

from .. import presentation as pr
from .. import profile_io, projection, protection
from ..formats import bounds, displayed, require, tracks
from ..i18n import tr
from .diagnostics import describe as diagnostic
from .note_controls import InlineChoice, SharedSizes
from .widgets import button, combo, entry, label, row, stamp


def comparison(e):
    s = e.s.state
    p, b, t = projection.sources(s)
    ts = tracks(s)
    source = ts.get(b.get("source_track_id") or e.ui.get("compare_track"))
    screen_ids = pr.screens(p)
    if (
        not source
        or source.get("archived")
        or source is b
        or source["track_id"] in screen_ids
    ):
        available = [
            v
            for v in s["tracks"]
            if v is not b and v["track_id"] not in screen_ids and not v.get("archived")
        ]
        source = next((v for v in available if v["role"] == "transcript"), None)
        if source is None and not e.s.unit:
            source = next(
                (v for v in available if v["language"] != b["language"]), None
            )
    return source, b, t


def japanese_overlay(e, value=""):
    # Keep this out of the player track, its cache and both delivery formats.
    if not hasattr(e, "japanese"):
        return
    if e.japanese.get_text() != value:
        e.japanese.set_markup(
            '<span foreground="white" background="#171923" size="large">'
            + GLib.markup_escape_text(value)
            + "</span>"
        )
    e.japanese.set_visible(bool(value))


def context(e):
    if e.blind or e.sub_mode < 3 or "presentation" not in e.s.state:
        japanese_overlay(e)
        e.compare_label.set_text("")
        e.compare_label.set_tooltip_text(None)
        e.compare_scroll.set_visible(False)
        return
    s = e.s.state
    source, b, t = comparison(e)

    def active(tr):
        cs = tr["cues"]
        return [cs[i] for i in e.s.cue_index(cs).intersect(e.at, e.at + 1)]

    overlay = ""
    if (
        source
        and source["language"].lower().split("-")[0] == "ja"
        and hasattr(e, "show_japanese")
        and e.show_japanese.get_active()
    ):
        overlay = "\n".join(displayed(c) for c in active(source))
    japanese_overlay(e, overlay)
    lines = []
    now = active(b)
    if source:
        linked = {
            key
            for c in now
            for link in e.s.relations(s["links"]).get(c["cue_id"], [])
            for key in link["source_ids"]
        }
        index = e.s.cue_index(source["cues"])
        cues = index.selected(linked) if linked else []
        linked = bool(cues)
        if not cues:
            cues = active(source)
        lines.append(
            (tr("Source links") if linked else tr("Concurrent source"))
            + "  "
            + " / ".join(displayed(c) for c in cues)
        )
    ids = pr.screens(s["presentation"])
    ts = tracks(s)
    for title, cs in [
        (tr("Text"), now),
        *((tr("Screen ") + k, active(ts[k])) for k in ids),
    ]:
        if cs:
            lines.append(title + "  " + " / ".join(displayed(c) for c in cs))
    value = "\n".join(lines)
    if e.compare_label.get_text() != value:
        e.compare_label.set_text(value)
        e.compare_label.set_tooltip_text(value)
        e.compare_scroll.get_vadjustment().set_value(0)
    e.compare_scroll.set_visible(True)


def apply(e, state):
    require(
        not (e.pending or e.blind or e.committing or e.preedit),
        tr("Apply text or save, then retry"),
    )
    pr.validate(state)
    protection.check_fields(e.s.state, state, e.s.active_locks())
    e.s.apply_edit(state, e.selection, persist=False)
    e.refresh()
    e.changed = True
    e.flush()


def place(p, key, attrs):
    """The rendered event carries resolved sizes. Preserve the stored link."""
    if name := p["events"].get(key, {}).get("line_style"):
        attrs.pop("line_sizes", None)
        attrs["line_style"] = name
    p["events"][key] = attrs


def setup(e):
    from .actions import form

    s = e.s.state
    old = s.get("presentation")
    options = [v for v in s["tracks"] if not v.get("archived")]
    main = next((v for v in options if v["role"] == "translation"), e.current())
    sign = next(
        (v for v in options if v.get("content") == "signs" and v["role"] == "other"),
        None,
    )
    p = old or pr.new(main["track_id"], sign["track_id"] if sign else None)

    def accept(body, screen, width, height, compare):
        members = [k.strip() for k in screen.split(",") if k.strip()]
        require(
            not compare
            or compare in {v["track_id"] for v in options} - {body, *members},
            tr("Check the comparison track ID"),
        )
        require(e.s.state is s, tr("Check output settings again"))
        updated = deepcopy(p)
        updated.update(body=body, screen=members[0] if members else None)
        updated.pop("extra_screens", None)
        if len(members) > 1:
            updated["extra_screens"] = members[1:]
        updated["info"].update(PlayResX=width, PlayResY=height)
        target = dict(s, presentation=updated)
        if screen and not e.s.unit:
            target["tracks"] = [
                dict(v, content="signs") if v["track_id"] in members else v
                for v in s["tracks"]
            ]
        apply(e, target)
        e.ui["compare_track"] = compare
        e.changed = True
        e.choose_subtitles(3)

    return form(
        e.win,
        tr("Output settings · ") + ", ".join(v["track_id"] for v in options),
        [
            (tr("Body track ID"), p["body"]),
            (tr("Screen track IDs (comma-separated)"), ", ".join(pr.screens(p))),
            (tr("Reference width"), p["info"]["PlayResX"]),
            (tr("Reference height"), p["info"]["PlayResY"]),
            (
                tr("Comparison track ID (linked source first)"),
                e.ui.get("compare_track", ""),
            ),
        ],
        tr("Apply"),
        accept,
    )


class Inspector:
    def __init__(self, e):
        require(
            not e.blind and not e.pending and not e.preedit,
            tr("Reveal candidates and apply text first"),
        )
        self.e = e
        self.state = s = e.s.state
        require(
            "presentation" in s, tr("Choose SRT and ASS output settings in File first")
        )
        p, b, t = projection.sources(s)
        self.p = p
        self.screen = e.current()["track_id"] in pr.screens(p)
        require(e.current() is b or self.screen, tr("Select a body or screen track"))
        require(len(e.selected()) == 1, tr("Select one cue to edit"))
        self.c = c = e.selected()[0]
        self.k = k = c["cue_id"]
        a = pr.event(p, k, self.screen)
        self.win = w = Gtk.Window(
            title=tr("Layout and SRT display"),
            transient_for=e.win,
            modal=True,
            default_width=610,
            default_height=640,
        )
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        w.set_child(panel)
        tabs = self.tabs = Gtk.Notebook(vexpand=True)
        panel.append(tabs)

        def page(title):
            scroll = Gtk.ScrolledWindow()
            tabs.append_page(scroll, Gtk.Label(label=title))
            box = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=10,
                margin_start=18,
                margin_end=18,
                margin_top=18,
                margin_bottom=18,
            )
            scroll.set_child(box)
            return box

        self.box = page(tr("Font size per line"))
        label(
            self.box,
            f"{stamp(bounds(c)[0])} – {stamp(bounds(c)[1])}   ·   "
            f"ASS {p['info']['PlayResX']} × {p['info']['PlayResY']}",
        )
        self.line_controls(a)
        self.shared = SharedSizes(self)
        box = page(tr("ASS layout and style"))
        label(box, displayed(c))
        self.keys = list(p["styles"])
        self.style = combo(
            row(box),
            [x["Name"] for x in p["styles"].values()],
            self.keys.index(a["style"]),
        )
        self.details = label(box)

        def field(title, value):
            line = row(box)
            label(line, title)
            return entry(line, value, 26)

        self.layer = field(tr("Layer"), a["layer"])
        self.margins = field(
            tr("Margins · left,right,vertical"), ",".join(map(str, a["margins"]))
        )
        self.pos = field(
            tr("Fixed position x,y · Blank for auto"),
            ",".join(map(str, a.get("pos", []))),
        )
        self.an = field(tr("Alignment 1–9 · Blank for style"), a.get("an", ""))
        self.fields = {
            k: field(title, "")
            for k, title in [
                ("Fontname", tr("Font")),
                ("Fontsize", tr("Default style size")),
                ("PrimaryColour", tr("Color &HAABBGGRR")),
                ("Alignment", tr("Style alignment")),
                ("MarginL", tr("Left margin")),
                ("MarginR", tr("Right margin")),
                ("Bold", tr("Bold (-1 or 0)")),
                ("Italic", tr("Italic (-1 or 0)")),
                ("MarginV", tr("Vertical margin")),
                ("Outline", tr("Outline")),
                ("Shadow", tr("Shadow")),
            ]
        }
        self.fields["Fontsize"].connect("changed", self.line_defaults)
        self.clone = field(tr("Name for duplicated style"), "")
        self.style.connect("changed", self.load)
        self.load()
        if self.screen:
            box = page(tr("SRT display"))
            label(box, displayed(c)).set_tooltip_text(displayed(c))
            self.proof = field(
                tr("Screen evidence ID or observed/description"),
                p["evidence"].get(k, ""),
            )
            r = p["rules"].get(k, {})
            self.modes = ["", "solo", "join", "omit", "inline"]
            self.mode = combo(
                row(box),
                [
                    tr("Awaiting review"),
                    tr("Show separately"),
                    tr("Show with dialogue"),
                    tr("Omit"),
                    tr("Insert in dialogue"),
                ],
                self.modes.index(r.get("mode", "")),
            )
            l, z = bounds(c)
            self.hits = {
                d["cue_id"]: d
                for d in b["cues"]
                if bounds(d)[0] < z and bounds(d)[1] > l
            }
            self.target = combo(row(box), [])
            self.inline = InlineChoice(box, c, r if r.get("mode") == "inline" else {})
            candidates = projection.candidates(s, k)
            self.contained = candidates["inline"]
            self.holes = (
                label(
                    box,
                    tr("Gap (ms)  ")
                    + "  ".join(f"{a}–{b}" for a, b in candidates["solo"]),
                )
                if candidates["solo"]
                else None
            )
            self.window = field(
                tr("Start,end (ms) · Blank for default timing"),
                ",".join(map(str, r.get("window_ms", []))),
            )
            self.short = field(
                tr("Short text · Blank for full text"),
                r.get("short_text", "").replace("\n", r"\N")
                if r.get("mode") != "inline"
                else "",
            )
            self.reason = field(tr("Reason for display choice"), r.get("reason", ""))
            self.change_mode(r)
            self.mode.connect("changed", lambda *_: self.change_mode())
            self.target.connect(
                "changed", lambda *_: self.inline.select(self.selected_body())
            )
            self.initial_srt = self.srt_fields()
        self.error = Gtk.Label(wrap=True, xalign=0, margin_start=18, margin_end=18)
        result = Gtk.ScrolledWindow(
            max_content_height=144, propagate_natural_height=True
        )
        result.set_child(self.error)
        panel.append(result)
        actions = row(panel)
        actions.set_halign(Gtk.Align.END)
        actions.set_margin_end(18)
        actions.set_margin_bottom(12)
        button(actions, tr("Check"), lambda: self.submit(False))
        button(actions, tr("Apply"), lambda: self.submit(True)).add_css_class(
            "suggested-action"
        )
        button(actions, tr("Cancel"), w.destroy, tip="cancel")
        w.present()

    def line_controls(self, a):
        header = row(self.box)
        label(header, tr("Font size per line")).add_css_class("heading")
        lines = displayed(self.c).split("\n")
        empty = [None] * len(lines)
        sizes = a.get("line_sizes", empty)
        self.line_sizes = []
        label(self.box, tr("Integer 1–999 · Blank for style default"))
        for i, (text, size) in enumerate(zip(lines, sizes, strict=True), 1):
            line = row(self.box)
            label(
                line, tr("Line {i} · {text}").format(i=i, text=text)
            ).set_tooltip_text(text)
            field = entry(line, size or "", 8)
            field.set_input_purpose(Gtk.InputPurpose.DIGITS)
            field.set_tooltip_text(
                tr("Size for line {i} · Blank for style default").format(i=i)
            )
            self.line_sizes.append(field)

        def fill(values):
            for field, value in zip(self.line_sizes, values, strict=True):
                field.set_text(str(value or ""))

        # Derive reusable combinations from this working copy, including after reopen.
        presets = sorted(
            {
                tuple(n or 0 for n in v)
                for v in [
                    *self.p.get("line_styles", {}).values(),
                    *(event.get("line_sizes") for event in self.p["events"].values()),
                ]
                if v and len(v) == len(lines)
            }
        )
        if presets:
            self.presets = combo(
                header,
                [tr("Load sizes")]
                + [" / ".join(str(n or tr("Default")) for n in v) for v in presets],
            )
            self.presets.set_tooltip_text(
                tr("Copy only sizes from a cue with the same line count")
            )

            def choose(w):
                if w.get_active() > 0:
                    fill(presets[w.get_active() - 1])
                    w.set_active(0)

            self.presets.connect("changed", choose)
        self.reset_sizes = button(header, tr("Reset all"), lambda: fill(empty))

    def line_defaults(self, widget):
        for field in self.line_sizes:
            field.set_placeholder_text(widget.get_text())

    def read_sizes(self):
        values = []
        for i, field in enumerate(self.line_sizes, 1):
            value = field.get_text().strip()
            if value and not (
                value.isascii() and value.isdigit() and len(value) <= 3 and int(value)
            ):
                self.tabs.set_current_page(0)
                field.grab_focus()
                raise ValueError(
                    tr(
                        "Line {i} size must be blank or an integer from 1 to 999"
                    ).format(i=i)
                )
            values.append(int(value) if value else None)
        return values

    def selected_body(self):
        i = self.target.get_active()
        return self.hits.get(self.targets[i]) if i > 0 else None

    def change_mode(self, original=None):
        mode = self.modes[self.mode.get_active()]
        inside = mode == "inline"
        chosen = (
            original.get("body_cue_id")
            if original is not None
            else (self.selected_body() or {}).get("cue_id")
        )
        self.target.remove_all()
        self.targets = [None, *(self.contained if inside else self.hits)]
        self.target.append_text(tr("Select dialogue"))
        for key in self.targets[1:]:
            c = self.hits[key]
            self.target.append_text(
                stamp(bounds(c)[0]) + "   " + displayed(c).replace("\n", " ")[:30]
            )
        self.target.set_active(
            self.targets.index(chosen) if chosen in self.targets else 0
        )
        self.target.get_parent().set_visible(mode in ("inline", "join"))
        self.inline.box.set_visible(inside)
        if inside:
            self.inline.select(self.selected_body(), original)
        if self.holes:
            self.holes.set_visible(mode == "solo")
        for field in (self.window, self.short):
            field.get_parent().set_visible(mode in ("join", "solo"))

    def srt_fields(self):
        # An ASS-only edit must not normalize an existing SRT rule or its evidence.
        return (
            self.proof.get_text(),
            self.mode.get_active(),
            self.target.get_active(),
            self.window.get_text(),
            self.short.get_text(),
            self.reason.get_text(),
            self.inline.fields(),
        )

    def load(self, *_):
        key = self.keys[self.style.get_active()]
        for k, v in self.fields.items():
            v.set_text(self.p["styles"][key][k])
        p, b, t = projection.sources(self.state)
        count = sum(
            pr.event(p, c["cue_id"], tr is t)["style"] == key
            for tr in (b, t)
            for c in tr["cues"]
        )
        self.details.set_text(
            tr("Shared style · Used by {count} cues").format(count=count)
        )

    def submit(self, save):
        try:
            e = self.e
            require(e.s.state is self.state, tr("Check your selection"))
            p = deepcopy(self.p)
            key = self.keys[self.style.get_active()]
            style = dict(
                p["styles"][key], **{k: v.get_text() for k, v in self.fields.items()}
            )
            if name := self.clone.get_text().strip():
                from ..formats import uid

                key = uid()
                style["Name"] = name
            p["styles"][key] = style
            a = pr.event(p, self.k, self.screen)
            a.update(style=key, layer=int(self.layer.get_text()))
            sizes = self.read_sizes()
            a["margins"] = list(map(int, self.margins.get_text().split(",")))
            for k, w in [("an", self.an), ("pos", self.pos)]:
                a.pop(k, None)
                if v := w.get_text().strip():
                    a[k] = int(v) if k == "an" else list(map(int, v.split(",")))
            if style != self.p["styles"].get(key) or a != pr.event(
                self.p, self.k, self.screen
            ):
                place(p, self.k, a)
            self.shared.apply(p, sizes)
            if self.screen and self.srt_fields() != self.initial_srt:
                if proof := self.proof.get_text().strip():
                    p["evidence"][self.k] = proof
                else:
                    p["evidence"].pop(self.k, None)
                mode = self.modes[self.mode.get_active()]
                p["rules"].pop(self.k, None)
                if mode == "inline":
                    p["rules"][self.k] = self.inline.rule(self.reason.get_text())
                elif mode:
                    r = dict(mode=mode, reason=self.reason.get_text())
                    if mode == "join":
                        r["body_cue_id"] = self.targets[self.target.get_active()]
                    if mode != "omit":
                        if text := self.short.get_text():
                            r["short_text"] = text.replace(r"\N", "\n")
                        if text := self.window.get_text():
                            r["window_ms"] = list(map(int, text.split(",")))
                    p["rules"][self.k] = r
            target = dict(self.state, presentation=p)
            pr.validate(target)
            if save:
                apply(e, target)
                self.win.destroy()
            else:
                from subprocess import check_output

                font = style["Fontname"]
                actual = check_output(
                    ["fc-match", "-f", "%{family}", font], text=True, timeout=3
                )
                lines = [tr("Font {font} → {actual}").format(font=font, actual=actual)]
                sizes = pr.resolved(p, self.k).get(
                    "line_sizes", [None] * len(self.c["lines"])
                )
                lines.append(
                    tr("ASS font size  ")
                    + " / ".join(str(n or style["Fontsize"]) for n in sizes)
                )
                if not e.player:
                    lines.append(tr("No video · Visual check skipped"))
                if self.screen:
                    r = p["rules"].get(self.k, {})
                    if not r or r["mode"] == "omit":
                        lines.append("SRT  " + (tr("Omit") if r else tr("On hold")))
                policy = profile_io.policy_for(target, e.s.unit)
                for fmt in ["ass", "srt"]:
                    try:
                        _, meta = projection.project(target, fmt, policy)
                        if fmt == "srt":
                            _, body, signs = projection.sources(target)
                            cues, rows = projection.flatten(
                                p, body["cues"], signs["cues"], []
                            )
                            for c, mapping, measure in zip(
                                cues, rows, meta["metrics"], strict=True
                            ):
                                if self.k in mapping["ids"]:
                                    lines.append(
                                        tr(
                                            "SRT {value} · Lines {lines} · {cps} cps"
                                        ).format(
                                            value=displayed(c),
                                            lines=measure["lines"],
                                            cps=f"{measure['cps']:g}",
                                        )
                                    )
                                    break
                        lines.append(
                            tr("{value} · {count} · Total warnings {count3}").format(
                                value=fmt.upper(),
                                count=len(meta["rows"]),
                                count3=len(meta["warnings"]),
                            )
                        )
                        for issue in meta["warnings"]:
                            if self.k == issue.get("cue_id") or self.k in issue.get(
                                "ids", []
                            ):
                                rule = issue["rule"]
                                if rule == "max_line_chars" and rule in policy:
                                    lines.append(
                                        tr(
                                            "Selection · {detail} characters per line (limit {value})"
                                        ).format(
                                            detail=issue["detail"], value=policy[rule]
                                        )
                                    )
                                elif rule == "speed_cps" and rule in policy:
                                    lines.append(
                                        tr(
                                            "Selection · {detail} cps (limit {value} cps)"
                                        ).format(
                                            detail=f"{issue['detail']:.1f}",
                                            value=policy[rule],
                                        )
                                    )
                                else:
                                    lines.append(
                                        f"{rule}  {issue.get('detail', '')}  {issue.get('span', '')}"
                                    )
                    except ValueError as exc:
                        lines.append(f"{fmt.upper()} · {diagnostic(exc)}")
                self.error.set_text("\n".join(lines))
        except (ValueError, TypeError, OSError, KeyError) as exc:
            self.error.set_text(diagnostic(exc))


def export(e, fmt):
    from .desktop import choose

    require(not (e.blind or e.pending), tr("Check the text"))
    require(
        "presentation" in e.s.state,
        tr("Choose SRT and ASS output settings in File first"),
    )
    p = e.s.state["presentation"]
    state = e.s.state

    def save(path):
        require(state is e.s.state, tr("Check the working copy"))
        meta = profile_io.export(
            state, p["profile_id"], fmt, path, e.s.turn, unit=e.s.unit
        )
        e.status.set_text(
            tr("Working copy {name} · Cues {count} · Warnings {count3}").format(
                name=path.name, count=len(meta["rows"]), count3=len(meta["warnings"])
            )
        )

    choose(
        e.win,
        tr("Export review copy"),
        lambda path: e.guard(lambda: save(path)),
        name=p["profile_id"] + "." + fmt,
    )


def attach(e, path):
    import json

    from .. import ass, turns
    from .actions import form
    from .desktop import choose

    with path.open("rb") as f:
        raw = f.read(pr.LIMIT + 1)
    require(len(raw) <= pr.LIMIT, tr("ASS exceeds the 4 MiB limit"))
    report = ass.inspect(raw)
    s = e.s.state
    if report["status"] != "editable":

        def copy(dest):
            with turns.new_file(dest, e.s.turn) as f:
                f.write(raw)

        return form(
            e.win,
            report["status"] + " · " + str(report["issues"][:2]),
            [],
            tr("Copy original unchanged…"),
            lambda: choose(
                e.win,
                tr("Original copy"),
                lambda dest: e.guard(lambda: copy(dest)),
                name=path.name,
            ),
        )

    def accept(body, screen, labels, matches):
        require(s is e.s.state, tr("Check the working copy"))
        names = [v.strip() for v in labels.split(",") if v.strip()]
        require(
            set(names) <= set(report["styles"]) and bool(screen) == bool(names),
            tr("Specify both screen track and style"),
        )
        if screen and not e.s.unit:
            base = dict(
                s,
                tracks=[
                    dict(t, content="signs") if t["track_id"] == screen else t
                    for t in s["tracks"]
                ],
            )
        else:
            base = s
        mapping = json.loads(matches)
        issues = ass.mapping_issues(base, report, body, screen or None, names, mapping)

        def finish(tokens):
            require(s is e.s.state, tr("Check the working copy"))
            target = ass.attach(
                base, raw, body, screen or None, names, mapping, confirmations=tokens
            )
            require(
                all(
                    bounds(c)[1] <= e.s.limit
                    for t in target["tracks"]
                    for c in t["cues"]
                ),
                tr("Cue outside video"),
            )
            apply(e, target)
            e.choose_subtitles(3)

        if issues:
            return review_mapping(e, issues, finish)
        finish({})

    w = form(
        e.win,
        tr("Replace ASS settings · ") + ", ".join(report["styles"]),
        [
            (tr("Body track ID"), e.current()["track_id"]),
            (tr("Screen track ID"), ""),
            (tr("Screen styles (comma-separated)"), ""),
            (tr("Existing cue mapping JSON (line → ID)"), "{}"),
        ],
        tr("Import"),
        accept,
    )
    current = e.current()["track_id"]
    rows = ass.compare(report, s, current)
    lines = [current + tr(" comparison · No automatic changes"), report["sha256"]]
    for item, event in zip(rows, report["events"], strict=True):
        lines.append(
            tr("Line {line} · {style} · {text}").format(
                line=item["line"], style=event["style"], text=event["text"]
            )
        )
        for c in item["candidates"]:
            lines.append(f"   {c['cue_id']}  ·  {c['overlap_ms']}ms   {c['text']}")
    view = Gtk.TextView(editable=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
    view.get_buffer().set_text("\n".join(lines))
    scroll = Gtk.ScrolledWindow(min_content_width=500, min_content_height=200)
    scroll.set_child(view)
    w.get_child().prepend(scroll)
    return w


def review_mapping(e, issues, finish):
    win = Gtk.Window(
        title=tr("Compare ASS lines"),
        modal=True,
        transient_for=e.win,
        default_width=640,
        default_height=500,
    )
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    win.set_child(box)
    scroll = Gtk.ScrolledWindow(vexpand=True)
    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    scroll.set_child(body)
    box.append(scroll)
    reasons = {
        "time": tr("No overlap"),
        "text": tr("Text differs"),
        "order": tr("Reversed order"),
        "ambiguous": tr("Multiple candidates"),
    }
    checks = {}
    for line, item in issues.items():
        check = Gtk.CheckButton(
            label=tr("Line {line} · ").format(line=line)
            + ", ".join(reasons[k] for k in item["warnings"])
        )
        checks[line] = check
        body.append(check)
        for kind in ["source", "target"]:
            a, b = item[kind + "_ms"]
            l = label(body, f"{stamp(a)}–{stamp(b)}   {item[kind]}")
            l.set_ellipsize(0)
            l.set_wrap(True)

    def submit():
        require(
            all(w.get_active() for w in checks.values()),
            tr("Check differences for each line"),
        )
        finish({k: r["token"] for k, r in issues.items()})
        win.destroy()

    button(box, tr("Apply verified mapping"), lambda: e.guard(submit))
    button(box, tr("Cancel"), win.destroy, tip="cancel")
    win.present()
    return win


def convert_pair(e):
    from .. import ass, migration
    from .actions import form
    from .desktop import choose

    state = e.s.state
    require(
        not e.s.unit and len(state["tracks"]) == 2 and "presentation" not in state,
        tr("Open a standalone copy with separate body and screen tracks"),
    )
    b, t = state["tracks"]

    cues = {c["cue_id"]: c for tr in (b, t) for c in tr["cues"]}

    def caption(k):
        if k == "solo":
            return tr("Separate")
        c = cues[k]
        a, z = bounds(c)
        return f"{stamp(a)}–{stamp(z)}  {displayed(c).replace(chr(10), ' / ')}"

    def run(merged, raw, choices, tokens=None):
        require(state is e.s.state, tr("Working copy changed"))
        try:
            target, report = migration.convert(
                state,
                state,
                merged,
                raw,
                body=b["track_id"],
                screen=t["track_id"],
                choices=choices,
                confirmations=tokens,
            )
        except ass.MappingConfirmation as problem:
            return review_mapping(
                e, problem.issues, lambda answers: run(merged, raw, choices, answers)
            )
        except migration.Choice as problem:
            field = problem.field

            def retry(value):
                run(merged, raw, {**choices, field: value})

            if field.startswith("omit/"):
                return form(
                    e.win,
                    caption(field[5:]),
                    [(tr("Reason for SRT omission"), "")],
                    tr("Check again"),
                    retry,
                )
            options = problem.options
            kind, number = field.split("/", 1)
            if kind == "ass":
                item = next(
                    r for r in ass.inspect(raw)["events"] if r["line"] == int(number)
                )
                title = item["text"]
            else:
                from ..formats import import_srt

                title = displayed(
                    import_srt(merged, "flat", b["language"], "other")["cues"][
                        int(number) - 1
                    ]
                )

            def select():
                require(select_box.get_active() >= 0, tr("Choose a candidate"))
                retry(options[select_box.get_active()])

            win = form(e.win, field + " · " + title, [], tr("Check again"), select)
            select_box = combo(
                win.get_child(),
                [
                    " + ".join(caption(k) for k in option.split("/"))
                    for option in options
                ],
                -1,
            )
            win.get_child().reorder_child_after(select_box, None)
            return win

        def accept():
            require(state is e.s.state, tr("Working copy changed"))
            apply(e, target)
            e.choose_subtitles(3)

        win = form(
            e.win,
            tr("Body {body} · Screen {screen} · SRT matches {merged}").format(
                body=report["body"], screen=report["screen"], merged=report["merged"]
            ),
            [],
            tr("Apply settings"),
            accept,
        )

        lines = []
        for k, r in report["rules"].items():
            target_key = r.get("body_cue_id")
            result = {
                "solo": tr("Separate"),
                "omit": tr("Omit"),
                "join": tr("Combined"),
            }[r["mode"]]
            if target_key:
                result += " · " + caption(target_key)
            if "short_text" in r:
                result += tr(" · Shortened ") + r["short_text"]
            if r["mode"] == "omit":
                result += " · " + r["reason"]
            if "window_ms" in r:
                result += " · " + "–".join(map(stamp, r["window_ms"]))
            lines.extend([caption(k), " → " + result, ""])
        view = Gtk.TextView(editable=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        view.get_buffer().set_text("\n".join(lines))
        scroll = Gtk.ScrolledWindow(min_content_width=540, min_content_height=240)
        scroll.set_child(view)
        win.get_child().prepend(scroll)
        return win

    def first(path):
        choose(
            e.win,
            tr("Select ASS from the same edition"),
            lambda src: e.guard(lambda: run(path.read_bytes(), src.read_bytes(), {})),
        )

    choose(e.win, tr("Select combined SRT"), first)

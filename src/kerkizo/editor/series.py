"""Browse a series manifest or the independent file beside its saved versions."""

from concurrent.futures import ThreadPoolExecutor

from gi.repository import GLib, Gtk

from ..api import core
from ..formats import digest, require
from ..i18n import tr
from ..turns import destination
from .desktop import choose
from .diagnostics import describe as diagnostic
from .journal import describe
from .style import style
from .widgets import button, combo, entry, label, put, row, scroll

_workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix="kerkizo-series")


class Browser:
    def __init__(self, ed):
        self.ed = ed
        self.file = ed.s.path if not ed.s.unit else None
        require(
            not ed.blind and (ed.s.unit or self.file),
            tr("Open a saved .subwork file or a registered episode first"),
        )
        self.unit = ed.s.unit.resolve() if ed.s.unit else destination(self.file)[1]
        self.root = self.unit.parents[1] if self.unit else self.file
        self.name = self.unit.name if self.unit else "document"
        self.members = {}
        self.files = {}
        self.plan = None
        self.busy = False
        self.window = w = Gtk.Window(
            title=tr("Project commit") if self.unit else tr("Work file commit"),
            default_width=790,
            default_height=570,
            modal=True,
            transient_for=ed.win,
            destroy_with_parent=True,
        )
        style(w)
        self.box = box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=8,
            margin_start=16,
            margin_end=16,
            margin_top=16,
            margin_bottom=16,
        )
        w.set_child(box)
        w.connect("close-request", lambda *_: self.busy)
        label(box, tr("Name a saved version ·  ") + self.root.name).add_css_class(
            "heading"
        )
        if self.unit:
            items = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            scroll(box, items, 114)
            for path in sorted((self.root / "units").glob("*/state/current.txt")):
                u = path.parents[1]
                bar = row(items)
                check = Gtk.CheckButton(
                    label=u.name + tr("  · Registered"),
                    active=u == self.unit and not self.file,
                )
                bar.append(check)
                self.members[u.name] = check
                caption = label(bar)

                def select(p, u=u, caption=caption):
                    if p is None:
                        self.files.pop(u.name, None)
                        caption.set_text("")
                    elif p.suffix.lower() == ".subwork" and p.is_relative_to(u):
                        self.files[u.name] = str(p.relative_to(u))
                        caption.set_text(p.name)
                    else:
                        self.status.set_text(
                            tr("Choose a .subwork file inside this episode")
                        )

                if u == self.unit and self.file:
                    select(self.file.resolve())
                button(
                    bar,
                    tr("Link working copy"),
                    lambda cb=select: choose(w, tr("Standalone work in episode"), cb),
                )
                button(bar, tr("Unlink"), lambda cb=select: cb(None))
        bar = row(box)
        self.title = entry(bar, "", 26)
        self.title.set_hexpand(True)
        self.title.set_placeholder_text(tr("Work name"))
        button(bar, tr("Check targets"), lambda: self.submit(False))
        self.accept = button(bar, tr("Commit"), lambda: self.submit(True))
        self.accept.set_sensitive(False)
        self.accept.add_css_class("suggested-action")
        self.status = label(box)
        self.status.set_ellipsize(0)
        self.status.set_wrap(True)
        self.status.set_vexpand(False)
        bar = row(box)
        self.left = combo(bar, [])
        self.right = combo(bar, [])
        button(bar, tr("Diff summary"), lambda: self.compare(False))
        button(bar, tr("Episode details"), lambda: self.compare(True))
        button(
            bar, tr("Play changes"), lambda: self.compare(True, play=True)
        ).set_tooltip_text(tr("Play the open video and subtitles."))
        self.view = Gtk.TextView(
            editable=False,
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
            left_margin=12,
            right_margin=12,
            top_margin=12,
            pixels_below_lines=4,
        )
        scroll(box, self.view, 180).set_vexpand(True)
        bar = row(box)
        label(bar, tr("Standalone copy from selected result"))
        button(
            bar,
            tr("Copy to new file"),
            lambda: choose(w, tr("New work file"), self.copy, "copy.subwork"),
        )
        self.refresh()
        w.present()

    def refresh(self):
        self.rows = core("project-log", self.root)
        for widget, idx in ((self.left, 1), (self.right, 0)):
            widget.remove_all()
            for r in self.rows:
                widget.append_text(r["title"][:24] + " · " + r["id"][:8])
            widget.set_active(min(len(self.rows) - 1, idx))
        put(
            self.view,
            "\n".join(
                tr(
                    "{title} · Episodes {count} · Standalone files {count3} · {value}"
                ).format(
                    title=r["title"],
                    count=len(r["units"]),
                    count3=len(r["documents"]),
                    value=r["created_at"][:10],
                )
                for r in self.rows
            )
            or tr("Save, then check targets and name."),
        )

    def run(self, work, done):
        if self.busy:
            return
        self.busy = True
        self.window.set_focus(None)
        self.box.set_sensitive(False)
        self.status.set_text(tr("Checking versions and fingerprints…"))

        def finish(future):
            self.busy = False
            self.box.set_sensitive(True)
            if self.ed.closed:
                return False
            try:
                self.status.set_text("")
                done(future.result())
            except Exception as exc:
                self.status.set_text(diagnostic(exc))
            return False

        _workers.submit(work).add_done_callback(lambda f: GLib.idle_add(finish, f))

    def submit(self, write):
        spec = dict(title=self.title.get_text().strip())
        if self.unit:
            spec.update(
                units={
                    name: "HEAD" for name, c in self.members.items() if c.get_active()
                },
                documents=self.files.copy(),
            )
        if self.ed.committing or self.ed.s.dirty():
            self.status.set_text(tr("Save first with Ctrl+S"))
            return
        if write and (not self.plan or self.plan[0] != spec):
            self.status.set_text(tr("Recheck targets"))
            return

        def done(result):
            self.accept.set_sensitive(not write)
            if write:
                self.plan = None
                self.refresh()
                self.status.set_text(tr("Save complete · ") + result["id"][:8])
            else:
                self.plan = spec, result["approval"]
                lines = [
                    tr("{k} · Registered {revision_id}").format(
                        k=k, revision_id=v["point"]["base"]["revision_id"]
                    )
                    for k, v in result["units"].items()
                ]
                lines.extend(
                    f"{k}   {v['path']}  ·  {v['sha256'][:12]}"
                    for k, v in result["documents"].items()
                )
                put(self.view, "\n".join(lines))
                self.status.set_text(
                    tr(
                        "Check the list before committing. Current episode versions are kept."
                    )
                )

        approval = self.plan[1] if write else None
        if self.file and digest(self.file) != self.ed.s.expected:
            self.status.set_text(tr("Working copy changed externally. Reopen it."))
            return
        self.run(
            lambda: (
                core("project-commit", self.root, spec, "--approve", approval)
                if write
                else core("project-plan", self.root, spec)
            ),
            done,
        )

    def compare(self, detail, play=False):
        if not self.rows:
            return
        a, b = [self.rows[c.get_active()]["id"] for c in (self.left, self.right)]

        def done(result):
            if play:
                d = result["documents" if self.file else "units"].get(self.name, {})
                require(
                    not self.ed.s.dirty() and d.get("blocks"),
                    tr("Select changed ranges between two saved versions"),
                )
                if self.file:
                    require(
                        d["media_sha256"]
                        and d["media_sha256"] == self.ed.s.base["media_sha256"],
                        tr("Playback requires the same video"),
                    )
                self.ed.play_changes(
                    [
                        [l, min(r, self.ed.s.limit)]
                        for l, r in d["blocks"]
                        if l < self.ed.s.limit
                    ]
                )
                self.window.destroy()
                return
            lines = []
            for lane, heading in (
                ("units", tr("Registered")),
                ("documents", tr("Standalone")),
            ):
                for name, d in result[lane].items():
                    lines.append(heading + " · " + name)
                    if "status" in d:
                        lines.append(
                            {
                                "same": tr("Same"),
                                "added": tr("Add"),
                                "removed": tr("Excluded"),
                                "changed": tr("Change"),
                            }[d["status"]]
                            + tr("   Cues {value} · Responses {value2}").format(
                                value=d.get("events", 0), value2=d.get("responses", 0)
                            )
                        )
                    else:
                        lines.append(
                            tr("Changes {count} · Ranges {count2}").format(
                                count=len(d["events"]), count2=len(d["blocks"])
                            )
                            + (tr(" · Notes changed") if d.get("notes_changed") else "")
                        )
                        lines.extend(
                            e["track_id"]
                            + "  "
                            + describe(e["before"])
                            + "  →  "
                            + describe(e["after"])
                            for e in d["events"]
                        )
            put(self.view, "\n".join(lines))

        self.run(
            lambda: core(
                "project-diff", self.root, a, b, *([self.name] if detail else [])
            ),
            done,
        )

    def copy(self, path):
        if not self.rows:
            return
        r = self.rows[self.right.get_active()]
        if self.name not in r["documents"]:
            self.status.set_text(tr("No standalone copy stored for this episode"))
            return
        self.run(
            lambda: core("project-copy", self.root, r["id"], self.name, path),
            lambda _: self.status.set_text(tr("New file saved · ") + path.name),
        )

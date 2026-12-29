"""Manual integrity and QA refresh. Never merge a changed project into the draft."""

from threading import Thread

from gi.repository import GLib

from ..api import core
from ..i18n import tr


class Updates:
    def check_updates(self, manual=False):
        if (
            self.closed
            or not self.s.unit
            or self.committing
            or self.refreshing
            or self.preedit
            or self.s.saving
        ):
            return False
        self.refreshing = True
        base = self.s.base

        def finish(data=None, error=None):
            self.refreshing = False
            if (
                self.closed
                or self.committing
                or self.preedit
                or self.s.saving
                or self.s.base is not base
            ):
                return False
            if (
                error
                or self.s.outdated()
                or data["snapshot"] != base
                or data["reviews"] != self.s.reviews
            ):
                self.external_change = True
                self.conflict_button.set_visible(True)
                self.conflict_button.set_label(tr("Keep a copy and open latest"))
                self.guard(self.protect_changes)
                self.status.set_text(
                    tr(
                        "External change or check failed · Stop saving and check the copy. "
                    )
                    + str(error or "")
                )
            else:
                self.s.qa_policy = data["qa_policy"]
                selected = self.selected()
                if len(selected) == 1:
                    self.selection_details(selected[0])
                if self.cue_dialog:
                    self.cue_dialog.update()
                self.status.set_text(
                    tr("Saved version and project review criteria checked.")
                )
            return False

        def work():
            try:
                GLib.idle_add(finish, core("open", self.s.unit))
            except Exception as exc:
                GLib.idle_add(finish, None, exc)

        Thread(target=work, daemon=True).start()
        return False

    def protect_changes(self):
        if self.preedit or self.committing:
            raise ValueError(tr("Finish input and saving, then try again."))
        self.capture_ui()
        if self.s.dirty() or self.s.unfinished():
            self.s.preserve()
        if not getattr(self.s, "save_blocked", False):
            self.s.save()
            self.changed = False

    def reopen(self, *, compare=False):
        from .app import options

        if self.s.saving:
            raise ValueError(tr("Check the interrupted save first."))
        self.return_home = False
        self.discarding = True
        self.win.close()
        if self.closed:
            self.desktop.launch(
                options(["--unit", str(self.s.unit)]),
                after=(
                    lambda ed: (
                        ed.guard(ed.conflicts)
                        if ed.s.conflict or any(ed.s.cache.glob("conflict-*.json"))
                        else None
                    )
                )
                if compare
                else None,
            )

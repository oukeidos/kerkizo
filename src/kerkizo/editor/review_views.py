"""Per-editor visibility preferences. None of these fields changes a verdict."""

from ..i18n import tr
from .widgets import combo, row

VIEW_LABELS = {
    "active": tr("Active"),
    "new": tr("New"),
    "done": tr("Done"),
    "archived": tr("Archive folder"),
    "all": tr("All records"),
    "pinned": tr("Pinned"),
}
VIEWS = tuple(VIEW_LABELS)


def note_key(n):
    return "note/" + n.get("request_id", "local") + "/" + n["note_id"]


def mail_key(review, item):
    return (
        ("review/" + review["request"]["request_id"] + "/" + item["item_id"])
        if review
        else "notice/" + item["notice_id"]
    )


def result_id(data):
    return data.get("affected_by") or data.get("closed_by") or data.get("patch_id")


class ReviewViews:
    def view_state(self, key, data, done=False, news=False):
        token = result_id(data)
        fresh = news or bool(
            token and self.ui.get("seen_results", {}).get(key) != token
        )
        archived = key in self.ui.get("archived", [])
        pinned = key in self.ui.get("pinned", [])
        return dict(
            key=key,
            token=token,
            new=fresh,
            done=done,
            archived=archived,
            pinned=pinned,
            active=fresh or pinned or not (done or archived),
        )

    def note_state(self, n):
        return self.view_state(
            note_key(n), n, n.get("decision") in ("keep", "change", "resolved")
        )

    def mail_state(self, review, item):
        state = self.item_status(review, item)
        decision = {}
        if review:
            ans = self.group_for(review).get(item["item_id"], {})
            decision = review.get("decisions", {}).get(ans.get("answer_id"), {})
            if state == "withdrawn":
                decision = dict(patch_id="withdrawn")
        return self.view_state(
            mail_key(review, item),
            decision,
            state in ("done", "read", "withdrawn"),
            state == "new",
        )

    def visible_in_view(self, state, view):
        return {
            "active": state["active"],
            "new": state["new"],
            "done": state["done"],
            "archived": state["archived"],
            "pinned": state["pinned"],
            "all": True,
        }[view]

    def view_actions(self, bar, state, mail):
        key = state["key"]

        def change(name):
            if name == "seen":
                self.ui.setdefault("seen_results", {})[key] = state["token"]
            else:
                items = self.ui.setdefault(name, [])
                if key in items:
                    items.remove(key)
                else:
                    items.append(key)
                    other = self.ui.get(
                        "pinned" if name == "archived" else "archived", []
                    )
                    if key in other:
                        other.remove(key)
            self.changed = True
            self.flush()
            if mail:
                self.inbox_list()
            else:
                self.render_notes()

        if mail and state["new"] and state["token"]:
            self.btn(bar, tr("Check result"), lambda: change("seen"), tip="confirm")
        self.btn(
            bar,
            tr("Unpin") if state["pinned"] else tr("Pin"),
            lambda: change("pinned"),
            tip="unpin" if state["pinned"] else "pin",
        )
        self.btn(
            bar,
            tr("Restore") if state["archived"] else tr("Archive"),
            lambda: change("archived"),
            tip="restore" if state["archived"] else "archive",
        )

    def mail_filters(self, box):
        from gi.repository import Gtk

        self.mail_controls = row(box)
        self.mail_filter = combo(
            self.mail_controls, VIEW_LABELS.values(), self.ui.get("mail_filter", 0)
        )
        self.mail_search = Gtk.SearchEntry(
            placeholder_text=tr("Find requests and notices"), hexpand=True
        )
        self.mail_controls.append(self.mail_search)

        def changed(*_):
            self.ui["mail_filter"] = self.mail_filter.get_active()
            self.changed = True
            if not self.active_mail and self.pages.get_visible_child_name() == "agent":
                self.inbox_list()

        self.mail_filter.connect("changed", changed)
        self.mail_search.connect("search-changed", changed)

    def matching_mail(self):
        from .inbox import masked

        view = VIEWS[self.mail_filter.get_active()]
        query = self.mail_search.get_text().strip().casefold()
        matches = []
        for pair in self.entries:
            if not self.visible_in_view(self.mail_state(*pair), view):
                continue
            review, item = pair
            if review:
                title = tr("Blind listening") if masked(item) else item["prompt"]
            else:
                title = item["message"]["title"] + " " + item["message"]["body"]
            if query in title.casefold():
                matches.append(pair)
        return matches

    def marker_settings(self):
        from gi.repository import Gtk

        from .widgets import label, popover

        menu, box = popover(self.tools, tr("Display"))
        menu.set_tooltip_text(tr("Comment and review markers on spectrum and timeline"))
        label(box, tr("Show on timeline"))
        self.marker_switches = {}
        prefs = self.ui.setdefault("marker_visibility", {})

        def toggle(w, key):
            prefs[key] = w.get_active()
            self.changed = True
            self.render_notes()
            self.update_mail()

        for key, title in [
            ("notes", tr("Active comments")),
            ("questions", tr("Review requests")),
            ("notices", tr("New notices")),
            ("results", tr("New decisions")),
            ("holds", tr("On hold")),
            ("done", tr("Checked decisions")),
            ("read", tr("Read notices")),
        ]:
            check = Gtk.CheckButton(
                label=title, active=prefs.get(key, key not in ("done", "read"))
            )
            box.append(check)
            check.connect("toggled", toggle, key)
            self.marker_switches[key] = check
        label(box, tr("Pinned items are always shown."))

    def marker_visible(self, state, kind, hold=False):
        if state["pinned"]:
            return True
        if state["archived"] and not state["new"]:
            return False
        if state["new"] and state["token"]:
            kind = "results"
        elif hold:
            kind = "holds"
        elif state["done"]:
            kind = "read" if kind == "notices" else "done"
        return self.ui.get("marker_visibility", {}).get(
            kind, kind not in ("done", "read")
        )

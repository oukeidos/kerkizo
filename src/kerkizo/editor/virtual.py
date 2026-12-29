"""Bounded GTK row widgets for long tracks, with stable selection by cue ID."""

from gi.repository import Gdk, GLib, Gtk

from ..formats import bounds, text
from ..i18n import tr
from .widgets import label, stamp


def play_marker():
    marker = Gtk.Image.new_from_icon_name("media-playback-start-symbolic")
    marker.add_css_class("play-marker")
    marker.set_can_target(False)
    return marker


class Row:
    def __init__(self, view, i):
        self.view = view
        self.i = i

    def get_index(self):
        return self.i

    def get_child(self):
        return self.view.bound.get(self.i)

    def grab_focus(self):
        view = self.view
        view.grab_focus()
        if hasattr(view, "scroll_to"):
            view.scroll_to(self.i, Gtk.ListScrollFlags.FOCUS, None)
        else:
            view.activate_action("list.scroll-to-item", GLib.Variant("u", self.i))


class VirtualCues(Gtk.ListView):
    def __init__(self, editor):
        self.strings = Gtk.StringList.new([])
        self.multi = Gtk.MultiSelection.new(self.strings)
        factory = Gtk.SignalListItemFactory()
        super().__init__(model=self.multi, factory=factory)
        self.editor = editor
        self.bound = {}
        self.numbers = []
        factory.connect("setup", self.setup_row)
        factory.connect("bind", self.bind_row)
        factory.connect("unbind", self.unbind_row)
        self.multi.connect("selection-changed", lambda *_: editor.guard(editor.select))
        self.add_css_class("long-cues")

    def reveal(self, index):
        # A bound item can be prefetched, unallocated or recycled during the
        # scroll. Ask GTK to realize it, then locate the current box each frame.
        request = self.requested = object()
        frames = 0

        def locate(view, *_):
            nonlocal frames
            if self.requested is not request or index >= self.strings.get_n_items():
                return False
            frames += 1
            if frames == 1:
                if hasattr(view, "scroll_to"):
                    view.scroll_to(index, Gtk.ListScrollFlags.NONE, None)
                else:
                    view.activate_action(
                        "list.scroll-to-item", GLib.Variant("u", index)
                    )
                return True
            box = self.bound.get(index)
            scroller = self.editor.cue_scroll
            if box and box.get_mapped() and box.get_height():
                ok, rect = box.compute_bounds(scroller)
                if ok:
                    adj = scroller.get_vadjustment()
                    offset = (
                        rect.get_y() - (adj.get_page_size() - rect.get_height()) / 2
                    )
                    previous = adj.get_value()
                    adj.set_value(previous + offset)
                    if abs(offset) < 1 or adj.get_value() == previous:
                        return False
            return frames < 10

        self.add_tick_callback(locate)

    def setup_row(self, factory, item):
        box = Gtk.Box(spacing=8)
        check = Gtk.CheckButton()
        box.append(check)
        box.append(play_marker())
        box.times = times = Gtk.Label()
        times.add_css_class("cue-time")
        box.append(times)
        label(box)
        item.set_child(box)

        def toggle(w):
            if self.editor.busy or item.get_item() is None:
                return
            i = item.get_position()
            if w.get_active() != self.multi.is_selected(i):
                if w.get_active():
                    self.multi.select_item(i, False)
                else:
                    self.multi.unselect_item(i)

        check.connect("toggled", toggle)
        source = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
        source.connect(
            "prepare",
            lambda *_: Gdk.ContentProvider.new_for_value(item.get_item().get_string()),
        )
        box.add_controller(source)
        drop = Gtk.DropTarget.new(str, Gdk.DragAction.MOVE)
        drop.connect(
            "drop",
            lambda _, key, x, y: self.editor.slot_id(key, item.get_item().get_string()),
        )
        box.add_controller(drop)

    def unbind_row(self, factory, item):
        box = item.get_child()
        i = box.row_index
        if self.bound.get(i) is box:
            del self.bound[i]

    def bind_row(self, factory, item):
        i = item.get_position()
        box = item.get_child()
        box.row_index = i
        self.bound[i] = box
        self.display(i, box)

    def display(self, i, box):
        e = self.editor
        c = e.visible[i]
        (box.add_css_class if c["cue_id"] == e.highlight_id else box.remove_css_class)(
            "located"
        )
        left, right = bounds(c)
        n = self.numbers[i]
        check = box.get_first_child()
        check.set_tooltip_text(tr("Select cue {n}").format(n=n))
        box.times.set_label(f"{n:02}   {stamp(left)} – {stamp(right)}")
        box.get_last_child().set_label(text(c).replace("\n", "  /  "))
        was = e.busy
        e.busy = True
        try:
            check.set_active(self.multi.is_selected(i))
        finally:
            e.busy = was
        self.play(i, i in e.live_rows)

    def play(self, i, on):
        box = self.bound.get(i)
        if box:
            (box.add_css_class if on else box.remove_css_class)("playing")

    def sync(self):
        for i, box in list(self.bound.items()):
            box.get_first_child().set_active(self.multi.is_selected(i))

    def reload(self):
        e = self.editor
        was = e.busy
        e.busy = True
        try:
            previous = getattr(e, "visible", [])
            cues = e.current()["cues"]
            e.cue_tab.set_label(tr("Cues · {count}").format(count=len(cues)))
            query = e.find.get_text().casefold()
            pairs = (
                []
                if e.blind
                else [
                    (n, c)
                    for n, c in enumerate(cues, 1)
                    if not query or query in text(c).casefold()
                ]
            )
            self.numbers = [n for n, c in pairs]
            e.visible = [c for n, c in pairs]
            e.live_at = None
            e.live_rows = set()
            same = len(previous) == len(e.visible) and all(
                a["cue_id"] == b["cue_id"] for a, b in zip(previous, e.visible)
            )
            if not same:
                self.requested = None
                self.strings.splice(
                    0, self.strings.get_n_items(), [c["cue_id"] for c in e.visible]
                )
            else:
                for i, box in list(self.bound.items()):
                    if previous[i] != e.visible[i]:
                        self.display(i, box)
                    self.play(i, False)
            wanted = set(e.selection)
            self.multi.unselect_all()
            for i, c in enumerate(e.visible):
                if c["cue_id"] in wanted:
                    self.multi.select_item(i, False)
            self.sync()
        finally:
            e.busy = was

    def get_selected_rows(self):
        keys = self.multi.get_selection()
        return [Row(self, keys.get_nth(i)) for i in range(keys.get_size())]

    def unselect_all(self):
        self.multi.unselect_all()

    def select_row(self, row):
        self.multi.select_item(row.i, False)

    def get_row_at_index(self, i):
        return Row(self, i)

from gi.repository import Gtk, Pango


def row(parent):
    b = Gtk.Box(spacing=5)
    parent.append(b)
    return b


def label(b, s=""):
    w = Gtk.Label(label=s, xalign=0, ellipsize=Pango.EllipsizeMode.END, hexpand=True)
    b.append(w)
    return w


def combo(b, choices, i=0):
    w = Gtk.ComboBoxText()
    for s in choices:
        w.append_text(s)
    w.set_active(i)
    b.append(w)
    return w


def entry(b, value="", size=8):
    w = Gtk.Entry(text=str(value), width_chars=size, max_width_chars=size)
    b.append(w)
    return w


def string(v):
    b = v.get_buffer()
    return b.get_text(*b.get_bounds(), True)


def put(v, s):
    v.get_buffer().set_text(s)


def scroll(b, w, h):
    sw = Gtk.ScrolledWindow(min_content_height=h)
    sw.set_child(w)
    b.append(sw)
    return sw


def button(b, s, f, *, tip=None):
    from .hints import TIPS

    w = Gtk.Button(label=s)
    if tip:
        w.set_tooltip_text(TIPS[tip])
    w.connect("clicked", lambda *_: f())
    b.append(w)
    return w


def stamp(ms):
    minutes, rest = divmod(round(ms), 60000)
    return f"{minutes:02}:{rest // 1000:02}.{rest % 1000:03}"


def popover(parent, title=None, icon=None):
    menu = Gtk.MenuButton()
    if icon:
        menu.set_icon_name(icon)
    else:
        menu.set_label(title)
    parent.append(menu)
    pop = Gtk.Popover()
    box = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL,
        spacing=7,
        margin_start=7,
        margin_end=7,
        margin_top=7,
        margin_bottom=7,
    )
    pop.set_child(box)
    menu.set_popover(pop)
    return menu, box


def icon_button(parent, icon, hint, action):
    w = button(parent, "", action)
    w.set_icon_name(icon + "-symbolic")
    w.set_tooltip_text(hint)
    return w


def incremental(box, values, render, active):
    """Build long card lists in small batches. Superseded renders stop at idle."""
    from gi.repository import GLib

    items = iter(values)

    def batch():
        if not active():
            return False
        for _ in range(16):
            try:
                value = next(items)
            except StopIteration:
                return False
            render(box, value)
        return True

    if batch():
        GLib.idle_add(batch)


def center_on(scroller, widget):
    """Wait for GTK layout without moving keyboard focus or changing selection."""

    def center(*_):
        if not widget.is_ancestor(scroller):
            return False
        if not widget.get_height():
            return True
        ok, rect = widget.compute_bounds(scroller)
        if ok:
            adj = scroller.get_vadjustment()
            adj.set_value(
                adj.get_value()
                + rect.get_y()
                - max(0, (adj.get_page_size() - rect.get_height()) / 2)
            )
        return False

    widget.add_tick_callback(center)

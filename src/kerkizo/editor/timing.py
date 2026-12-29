"""Display timestamps while preserving millisecond values in existing drafts."""

from gi.repository import Gdk, Gtk

from ..i18n import tr
from .targets import parse_time
from .widgets import entry, icon_button, stamp


def timestamp(value):
    s = str(value)
    return stamp(int(s)) if s.isdigit() and len(s) < 17 else s


def raw_time(field):
    s = field.get_text().strip()
    try:
        return str(parse_time(s))
    except ValueError:
        return s


def time_entry(editor, line, caption):
    line.append(Gtk.Label(label=caption))
    field = entry(line, "00:00.000", 10)
    field.add_css_class("cue-time")
    field.set_tooltip_text(
        tr(
            "Ctrl+Enter Apply · Ctrl+S Save · mm:ss.mmm · ↑↓ 10ms · Shift 100ms · Ctrl 1ms · Alt 1 frame"
        )
    )

    def nudge(widget, direction, mods):
        ms = int(raw_time(widget))
        if mods & Gdk.ModifierType.ALT_MASK:
            fps = (
                float(editor.player.prop("container-fps") or 0) if editor.player else 0
            )
            if not fps:
                raise ValueError(tr("Cannot determine frame rate."))
            step = round(1000 / fps)
        else:
            step = (
                1
                if mods & Gdk.ModifierType.CONTROL_MASK
                else 100
                if mods & Gdk.ModifierType.SHIFT_MASK
                else 10
            )
        widget.set_text(stamp(min(editor.s.limit, max(0, ms + direction * step))))

    def key(c, k, _, mods):
        if (
            k in (Gdk.KEY_Return, Gdk.KEY_KP_Enter)
            and mods & Gdk.ModifierType.CONTROL_MASK
        ):
            editor.guard(lambda: editor.action("edit"))
            return True
        if k not in (Gdk.KEY_Up, Gdk.KEY_Down):
            return False
        editor.guard(lambda: nudge(c.get_widget(), 1 if k == Gdk.KEY_Up else -1, mods))
        return True

    keys = Gtk.EventControllerKey()
    keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    keys.connect("key-pressed", key)
    field.add_controller(keys)

    def wheel(c, dx, dy):
        w = c.get_widget()
        if not dy or not w.get_state_flags() & Gtk.StateFlags.FOCUS_WITHIN:
            return False
        editor.guard(lambda: nudge(w, -1 if dy > 0 else 1, c.get_current_event_state()))
        return True

    scroll = Gtk.EventControllerScroll.new(
        Gtk.EventControllerScrollFlags.VERTICAL
        | Gtk.EventControllerScrollFlags.DISCRETE
    )
    scroll.connect("scroll", wheel)
    field.add_controller(scroll)
    icon_button(
        line,
        "mark-location",
        tr("Use playhead as {caption} time").format(caption=caption),
        lambda: editor.guard(lambda: field.set_text(stamp(editor.at))),
    )
    return field

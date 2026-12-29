"""Scalable timeline glyphs, drawn in logical pixels at each zoom."""

from math import pi

import cairo


def groups(items, distance):
    result = []
    for x, item in sorted(items, key=lambda t: t[0]):
        if result and x - result[-1][0] < distance:
            result[-1][1].append(item)
        else:
            result.append((x, [item]))
    return result


def glyph(cr, x, y, kind, color, count=1):
    cr.save()
    cr.translate(x, y)
    cr.set_line_width(1.6)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.arc(0, 0, 11, 0, 2 * pi)
    cr.set_source_rgb(0.08, 0.11, 0.17)
    cr.fill()
    cr.set_source_rgb(*color)
    if kind == "comment":
        cr.move_to(-6, -5)
        for pt in [(6, -5), (6, 3), (-1, 3), (-4, 6), (-4, 3), (-6, 3)]:
            cr.line_to(*pt)
        cr.close_path()
        cr.move_to(-3, -1)
        cr.line_to(3, -1)
    elif kind == "notice":
        cr.rectangle(-6, -4.5, 12, 9)
        cr.move_to(-6, -4)
        cr.line_to(0, 1)
        cr.line_to(6, -4)
    elif kind == "held":
        cr.arc(0, 0, 6, 0, 2 * pi)
        cr.move_to(0, -3.5)
        cr.line_to(0, 0.5)
        cr.line_to(3, 2)
    else:
        if kind not in ("read", "done", "withdrawn"):
            cr.rectangle(-5, -6, 10, 12)
        cr.move_to(-2.7, 0)
        cr.line_to(-0.5, 2)
        cr.line_to(3, -2)
    cr.stroke()
    if count > 1:
        cr.arc(9, -4, 6.5, 0, 2 * pi)
        cr.fill()
        cr.set_source_rgb(0.06, 0.09, 0.13)
        cr.set_font_size(9)
        cr.move_to(6, -1)
        cr.show_text(str(count) if count < 10 else "+")
    cr.restore()

"""Measure visible static ASS ink using libass bitmaps, including outlines."""

import ctypes as C
from itertools import combinations

import numpy as np

from . import ass
from .formats import bounds, require
from .presentation import event
from .projection import sources

I, P, S = C.c_int, C.c_void_p, C.c_char_p


class Image(C.Structure):
    pass


Ptr = C.POINTER(Image)
Image._fields_ = [
    ("w", I),
    ("h", I),
    ("stride", I),
    ("bitmap", C.POINTER(C.c_ubyte)),
    ("color", C.c_uint32),
    ("x", I),
    ("y", I),
    ("next", Ptr),
    ("kind", I),
]
lib = C.CDLL("libass.so.9")


def bind(name, restype, *args):
    f = getattr(lib, "ass_" + name)
    f.argtypes = args
    f.restype = restype
    return f


init = bind("library_init", P)
done = bind("library_done", None, P)
renderer = bind("renderer_init", P, P)
close = bind("renderer_done", None, P)
fonts = bind("set_fonts", None, P, S, S, I, S, I)
frame = bind("set_frame_size", None, P, I, I)
storage = bind("set_storage_size", None, P, I, I)
margins = bind("set_margins", None, P, I, I, I, I)
read = bind("read_memory", P, P, S, C.c_size_t, S)
free = bind("free_track", None, P)
draw = bind("render_frame", Ptr, P, P, C.c_longlong, P)
log = bind("set_message_cb", None, P, P, P)


@C.CFUNCTYPE(None, I, S, P, P)
def quiet(*args):
    pass


def active(s, at):
    p, b, t = sources(s)
    rows = []
    rank = {k: i for i, k in enumerate(p["order"])}
    for sign, track in [(False, b), (True, t)]:
        for c in track["cues"]:
            a, z = bounds(c)
            if a // 10 <= at // 10 < z // 10:
                rows.append((c, event(p, c["cue_id"], sign)))
    rows.sort(
        key=lambda pair: (rank.get(pair[0]["cue_id"], len(rank)), bounds(pair[0])[0])
    )
    return rows


def measure(p, rows, at, w, h):
    require(0 < w <= 8192 and 0 < h <= 8192 and len(rows) <= 256, "render limits")
    if not rows:
        return {}
    # Tag each cloned style with an RGB index, retaining its transparency.
    tagged = []
    styles = {}
    for i, (c, a) in enumerate(rows, 1):
        style = dict(p["styles"][a["style"]], Name=f"Measure{i}")
        for k in style:
            if k.endswith("Colour"):
                style[k] = style[k][:4] + i.to_bytes(3, "little").hex()
        styles[str(i)] = style
        tagged.append((c, dict(a, style=str(i))))
    raw = ass.write(dict(p, styles=styles, comments=[]), tagged)
    library = init()
    require(library, "libass")
    r = track = None
    pad = max(w, h) // 4
    stride = w + 2 * pad
    pixels = {c["cue_id"]: [] for c, _ in rows}
    try:
        log(library, quiet, None)
        r = renderer(library)
        require(r, "renderer")
        storage(r, w, h)
        frame(r, stride, h + 2 * pad)
        margins(r, pad, pad, pad, pad)
        fonts(r, None, b"sans-serif", 1, None, 1)
        track = read(library, raw, len(raw), b"UTF-8")
        require(track, "ASS render")
        node = draw(r, track, int(at), None)
        while node:
            item = node.contents
            node = item.next
            if not item.w or not item.h or item.color & 255 == 255:
                continue
            i = item.color >> 8
            require(1 <= i <= len(rows), "render index")
            key = rows[i - 1][0]["cue_id"]
            size = (item.h - 1) * item.stride + item.w
            data = np.ctypeslib.as_array(item.bitmap, shape=(size,))
            mask = np.ndarray(
                (item.h, item.w), dtype=np.uint8, buffer=data, strides=(item.stride, 1)
            )
            y, x = np.nonzero(mask)
            if len(y):
                pixels[key].append((item.y + y) * stride + item.x + x)
    finally:
        if track:
            free(track)
        if r:
            close(r)
        done(library)
    result = {}
    for k, parts in pixels.items():
        box = None
        if parts:
            pixels[k] = np.unique(np.concatenate(parts))
            y, x = np.divmod(pixels[k], stride)
            box = [int(v) - pad for v in (x.min(), y.min(), x.max() + 1, y.max() + 1)]
        result[k] = dict(
            box=box,
            collision=[],
            outside=not box or box[0] <= 0 or box[1] <= 0 or box[2] >= w or box[3] >= h,
        )
    for i, j in combinations(pixels, 2):
        if (
            result[i]["box"]
            and result[j]["box"]
            and np.intersect1d(pixels[i], pixels[j], assume_unique=True).size
        ):
            result[i]["collision"].append(j)
            result[j]["collision"].append(i)
    return result

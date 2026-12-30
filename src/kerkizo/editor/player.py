"""libmpv software rendering with a single consumer of each render context."""

import ctypes as C
import locale
import math
import subprocess as sp
from collections import deque
from threading import Event, Thread

import numpy as np

from ..raw_media import channel_filter

P = C.c_void_p
S = C.c_char_p


class Param(C.Structure):
    _fields_ = [("kind", C.c_int), ("data", P)]


lib = C.CDLL("libmpv.so.2")


def bind(name, result, *args):
    fn = getattr(lib, "mpv_" + name)
    fn.restype = result
    fn.argtypes = args
    return fn


client_api_version = bind("client_api_version", C.c_ulong)
create = bind("create", P)
option = bind("set_option_string", C.c_int, P, S, S)
init = bind("initialize", C.c_int, P)
command = bind("command", C.c_int, P, C.POINTER(S))
get = bind("get_property_string", P, P, S)
free = bind("free", None, P)
context = bind("render_context_create", C.c_int, C.POINTER(P), P, C.POINTER(Param))
render = bind("render_context_render", C.c_int, P, C.POINTER(Param))
update = bind("render_context_update", C.c_uint64, P)
release = bind("render_context_free", None, P)
destroy = bind("terminate_destroy", None, P)


def check(code):
    if code < 0:
        raise RuntimeError("mpv error " + str(code))


# mpv 0.37 (client API 2.2) first honors the refill threshold for cache-secs.
MIN_CACHE_API = (2 << 16) | 2
NORMAL_BUFFER = (60, 10)  # Seconds ahead, seconds remaining before refill.


def change_buffer(spans, previous_end):
    """Keep nearby changes in one read, including the last range of a group."""
    start, end = spans[0]
    gap = NORMAL_BUFFER[1] * 1000
    if previous_end is not None and start - previous_end <= gap:
        return NORMAL_BUFFER
    if len(spans) > 1 and spans[1][0] - end <= gap:
        return NORMAL_BUFFER
    if previous_end is None and len(spans) == 1:
        return NORMAL_BUFFER
    # Leave a second beyond the refill threshold for rounding and decoder lead.
    ahead = max(8, math.ceil((end - start) / 1000) + 3)
    return (ahead, 2) if ahead < NORMAL_BUFFER[0] else NORMAL_BUFFER


def _cache_options():
    if client_api_version() < MIN_CACHE_API:
        return {}
    return {
        "cache": "yes",
        "cache-secs": str(NORMAL_BUFFER[0]),
        "demuxer-hysteresis-secs": str(NORMAL_BUFFER[1]),
        "demuxer-max-bytes": "1GiB",
        "demuxer-max-back-bytes": "512MiB",
    }


class Player:
    def __init__(self, path, silent=False):
        locale.setlocale(locale.LC_NUMERIC, "C")
        self.stream_thread = None
        self.buffer = None
        self._read_ahead = NORMAL_BUFFER
        self.h = create()
        for k, v in dict(
            vo="libmpv",
            pause="yes",
            **{
                "keep-open": "yes",
                "sub-auto": "no",
                "sid": "no",
                "audio-file-auto": "no",
                "osc": "no",
                "osd-level": "0",
            },
            **_cache_options(),
            **({"ao": "null"} if silent else {}),
        ).items():
            check(option(self.h, k.encode(), v.encode()))
        check(init(self.h))
        self.ctx = P()
        api = S(b"sw")
        check(context(C.byref(self.ctx), self.h, (Param * 2)((1, C.cast(api, P)), ())))
        self.cmd("loadfile", path)

    def cmd(self, *args):
        check(command(self.h, (S * (len(args) + 1))(*(str(a).encode() for a in args))))

    def set_read_ahead(self, profile):
        if profile == self._read_ahead or client_api_version() < MIN_CACHE_API:
            return
        ahead, refill = profile
        # Keep the threshold below the target throughout the transition.
        if ahead > self._read_ahead[0]:
            self.cmd("set", "cache-secs", ahead)
        if refill != self._read_ahead[1]:
            self.cmd("set", "demuxer-hysteresis-secs", refill)
        if ahead < self._read_ahead[0]:
            self.cmd("set", "cache-secs", ahead)
        self._read_ahead = profile

    def prop(self, name):
        p = get(self.h, name.encode())
        if not p:
            return ""
        try:
            return C.string_at(p).decode()
        finally:
            free(p)

    def needs_frame(self, w, h):
        flags = update(self.ctx)
        return bool(flags & 1 or getattr(self, "size", None) != (w, h))

    def frame(self, w, h, *, opaque=False):
        self.size = (w, h)
        # libmpv writes the entire target. Keep one allocation per renderer.
        # The returned .raw is an independent immutable copy for GTK.
        if self.buffer is None or len(self.buffer) != w * h * 4:
            self.buffer = C.create_string_buffer(w * h * 4)
        buf = self.buffer
        size = (C.c_int * 2)(w, h)
        fmt = S(b"bgr0")
        stride = C.c_size_t(w * 4)
        block = C.c_int(0)
        check(
            render(
                self.ctx,
                (Param * 6)(
                    (17, C.cast(size, P)),
                    (18, C.cast(fmt, P)),
                    (19, C.addressof(stride)),
                    (20, C.addressof(buf)),
                    (12, C.addressof(block)),
                    (),
                ),
            )
        )
        if opaque:
            # libmpv writes BGR0. Fill the alpha byte before the one GTK copy.
            np.frombuffer(buf, np.uint8)[3::4] = 255
        return buf.raw

    def stream(self, w, h):
        """Drain render requests even when mpv blocks a synchronous property read.
        Only the render thread uses the context. GTK gets the latest owned bytes.
        """
        self.requested = (w, h)
        if self.stream_thread is None:
            self.pictures = deque(maxlen=1)
            self.stop_render = Event()
            self.render_error = None
            self.stream_thread = Thread(
                target=self._drain, name="kerkizo-render", daemon=True
            )
            self.stream_thread.start()
        if self.render_error:
            raise self.render_error
        if self.pictures:
            size, frame = self.pictures.popleft()
            if size == (w, h):
                return frame
        return None

    def _drain(self):
        try:
            while not self.stop_render.is_set():
                size = self.requested
                if self.needs_frame(*size):
                    self.pictures.append((size, self.frame(*size, opaque=True)))
                self.stop_render.wait(0.004)
        except Exception as exc:
            self.render_error = exc

    def close(self):
        if self.stream_thread is not None:
            self.stop_render.set()
            self.stream_thread.join()
            self.pictures.clear()
        release(self.ctx)
        destroy(self.h)
        self.buffer = None


def _samples(path, index, start, length, channel):
    """Decode mono PCM on the container clock, correcting gaps at 5 ms resolution."""
    pan = channel_filter(channel)

    def decode(seek, guard=""):
        return sp.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                *(["-ss", str(seek)] if seek else []),
                "-i",
                str(path),
                "-map",
                f"0:a:{index}",
                "-af",
                guard + pan + "aresample=24000:async=1:first_pts=0:min_hard_comp=0.005",
                "-ss",
                str(start - seek),
                "-t",
                str(length),
                "-ac",
                "1",
                "-f",
                "f32le",
                "-",
            ]
        )

    # Seek near the tile, retaining a second of decoder warm-up even if the
    # first packet arrives late. A long GOP can land *after* the requested
    # audio. Reject that seek before aresample can fill the omission with
    # silence. Move rejected frames past the trim bound to stop immediately.
    if start > 5:
        cut = math.ceil(2 + length) + 1
        guard = f"asetpts='if(lte(STARTPTS*TB,1),PTS,{cut + 1}/TB)',atrim=end={cut},"
        try:
            data = decode(start - 2, guard)
        except sp.CalledProcessError:
            # Some demuxers fail outright when seeking near the end.
            data = b""
        if data:
            return data
    # Use the original long lead-in for uncertain seeks and near the origin.
    return decode(max(0, start - 120))


def spectrum(path, index, start, length, channel="mono"):
    samples = np.frombuffer(_samples(path, index, start, length, channel), "<f4")
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(samples, (288, 288)), 576)[
        ::120
    ]
    window = np.hanning(576)
    out = np.empty((len(frames), 342), dtype=np.float32)
    for i in range(0, len(frames), 512):
        out[i : i + 512] = np.abs(
            np.fft.rfft(frames[i : i + 512] * window, 1024)[:, :342]
        )
    return out


def overview(path, index, start_ms, width_ms, channel, stride, cancelled):
    """Peak-pool aligned 5ms bins, with context at internal tile edges."""
    count = max(1, int(np.ceil(width_ms / 5)))
    # Limit each FFT batch to 60 s of audio. Keep partial pooled bins across tiles.
    result = np.zeros(((count + stride - 1) // stride, 342), dtype=np.float32)
    for first in range(0, count, 12000):
        if cancelled():
            return None
        end = min(first + 12000, count)
        pad = min(4, int(start_ms / 5) + first)
        chunk = spectrum(
            path,
            index,
            (start_ms + (first - pad) * 5) / 1000,
            (end - first + pad + 4) * 0.005,
            channel,
        )
        chunk = chunk[pad : pad + end - first]
        if not len(chunk):
            continue
        if stride == 1:
            result[first : first + len(chunk)] = chunk
        else:
            cuts = np.r_[
                0, np.arange(stride - first % stride, len(chunk), stride, dtype=int)
            ]
            pooled = np.maximum.reduceat(chunk, cuts, axis=0)
            offset = first // stride
            np.maximum(
                result[offset : offset + len(pooled)],
                pooled,
                out=result[offset : offset + len(pooled)],
            )
    return result

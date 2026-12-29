"""Project sampled media times onto the display clock, in milliseconds."""

# Allow a 24 fps frame and a polling interval. Beyond that, hold the
# display until the decoder supplies another sample.
MAX_LEAD_MS = 75
RESTART_MS = 150


class Playhead:
    def __init__(self, position, now, speed):
        self.sample = self.anchor = self.shown = position
        self.when = now
        self.speed = speed

    def observe(self, position, now, speed):
        if position == self.sample and speed == self.speed:
            return
        # mpv repeats the same frame time across polls. Correct phase only on
        # new samples, without following the polling jitter frame by frame.
        elapsed = now - self.when
        predicted = self.anchor + elapsed * self.speed
        error = position - predicted
        if position < self.sample or elapsed > RESTART_MS or abs(error) > MAX_LEAD_MS:
            # Loop wrap, decoder restart or a discontinuous jump.
            self.anchor = self.shown = position
        else:
            self.anchor = predicted + error * 0.125
        self.sample, self.when, self.speed = position, now, speed

    def frame(self, now, limit):
        # Bound extrapolation when decoding stalls. A slightly older GTK
        # frame timestamp must not make the spectrum move backwards.
        projected = self.anchor + (now - self.when) * self.speed
        self.shown = min(limit, self.sample + MAX_LEAD_MS, max(self.shown, projected))
        return self.shown

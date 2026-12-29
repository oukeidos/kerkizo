"""Half-open display intervals. Pair identity is independent of cue order."""

from dataclasses import dataclass

from .formats import bounds

Span = tuple[int, int]
Pair = tuple[str, str, str]


@dataclass(frozen=True)
class Facts:
    pairs: dict[Pair, Span]
    inversions: set[Pair]


@dataclass(frozen=True)
class Change:
    pair: Pair
    before: Span | None
    after: Span | None

    @property
    def kind(self):
        if self.before is None:
            return "new"
        if self.after is None:
            return "resolved"
        l, r = self.before
        x, y = self.after
        if l <= x and y <= r:
            return "reduced"
        if x <= l and r <= y:
            return "expanded"
        return "shifted"

    @property
    def unsafe(self):
        return self.kind in ("new", "expanded", "shifted")


def intersections(ordered):
    """Yield earlier ID, later ID, intersection. Rows must be in start order."""
    active = []
    for cue in ordered:
        start, stop = bounds(cue)
        key = cue["cue_id"]
        if active:
            active = [(k, r) for k, r in active if r > start]
            for earlier, end in active:
                yield earlier, key, (start, min(end, stop))
        active.append((key, stop))


def analyze(snapshot):
    pairs = {}
    inversions = set()
    for track in snapshot["tracks"]:
        tid = track["track_id"]
        rows = track["cues"]
        ordered = True
        prev = None
        for row in rows:
            if prev and bounds(prev)[0] > bounds(row)[0]:
                inversions.add((tid, prev["cue_id"], row["cue_id"]))
                ordered = False
            prev = row
        if not ordered:
            rows = sorted(rows, key=lambda c: bounds(c)[0])
        for a, b, span in intersections(rows):
            pairs[tid, min(a, b), max(a, b)] = span
    return Facts(pairs, inversions)


def changes(before, after):
    """Unchanged pairs disappear. A reduction never introduces a covered instant."""
    for pair, span in after.pairs.items():
        old = before.pairs.get(pair)
        if old != span:
            yield Change(pair, old, span)
    for pair, old in before.pairs.items():
        if pair not in after.pairs:
            yield Change(pair, old, None)

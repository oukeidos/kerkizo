"""Indexes belong to one immutable cue list or link list. Undo replaces the list."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from itertools import accumulate

from ..formats import bounds


class CueIndex:
    def __init__(self, rows):
        self.rows = rows
        self.rank = {c["cue_id"]: i for i, c in enumerate(rows)}
        self.starts = [bounds(c)[0] for c in rows]
        self.ends = list(accumulate((bounds(c)[1] for c in rows), max))

    def intersect(self, left, right):
        # Prefix maxima preserve long cues crossing shorter, nested cues.
        for i in range(bisect_right(self.ends, left), bisect_left(self.starts, right)):
            if bounds(self.rows[i])[1] > left:
                yield i

    def selected(self, keys):
        return [
            self.rows[i] for i in sorted({self.rank[k] for k in keys if k in self.rank})
        ]


class Lookup:
    def cue_index(self, rows):
        if not hasattr(self, "_indexes"):
            self._indexes = {}
        if id(rows) not in self._indexes:
            if len(self._indexes) >= 8:
                self._indexes.pop(next(iter(self._indexes)))
            self._indexes[id(rows)] = CueIndex(rows)
        return self._indexes[id(rows)]

    def relations(self, links):
        if getattr(self, "_links", None) is not links:
            by_id = defaultdict(list)
            for link in links:
                group = link["source_ids"] + link["target_ids"]
                for k in group:
                    by_id[k].append(link)
            self._links = links
            self._by_id = by_id
        return self._by_id

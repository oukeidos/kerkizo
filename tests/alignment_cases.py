"""Authored alignments, with no synthetic cue number used as evidence."""

from kerkizo.formats import import_srt, render, sha, window


def timed(tid, lang, rows, role="candidate", src=None):
    t = import_srt(b"", tid, lang, role, src)
    t["cues"] = [
        dict(
            cue_id=tid + str(i),
            display=window(l, r),
            layout="plain",
            lines=[dict(text=x) for x in words.split("\n")],
        )
        for i, (l, r, words) in enumerate(rows)
    ]
    t["srt_sha256"] = sha(render(t))
    return t


def corpus(lang):
    day, noon, night = ("아침", "낮", "밤") if lang == "ko" else ("朝", "昼", "夜")
    left = timed(
        "work",
        lang,
        [
            (0, 1000, day),
            (1000, 1500, noon),
            (1500, 2000, night),
            (2200, 2400, "A"),
            (3000, 3400, "B"),
            (3600, 3900, "C"),
            (4200, 4500, "D"),
        ],
    )
    right = timed(
        "alt",
        lang,
        [
            (0, 500, day),
            (500, 1000, "!"),
            (1000, 2000, noon + night),
            (2600, 2800, "X"),
            (3100, 3700, "B"),
            (3400, 3900, "C"),
            (4700, 4900, "D"),
        ],
    )
    return left, right


GROUPS = [
    (["work0"], ["alt0", "alt1"]),
    (["work1", "work2"], ["alt2"]),
    (["work3"], []),
    ([], ["alt3"]),
    (["work4", "work5"], ["alt4", "alt5"]),
    (["work6"], ["alt6"]),
]

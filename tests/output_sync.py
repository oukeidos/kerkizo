"""Generate a 25 fps clock target or compare independent device observations."""

import argparse
import csv
import math
import subprocess
from pathlib import Path

from io_meter import emit, stats

from kerkizo.formats import stamp

FIELDS = ("event", "light_on", "light_off", "sound", "sub_on", "sub_off")


def generate(root, intervals):
    if intervals < 1:
        raise ValueError("positive intervals required")
    root.mkdir(mode=0o700)
    duration = 10 * intervals + 3
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-n",
            "-f",
            "lavfi",
            "-i",
            f"color=s=640x360:r=25:d={duration}",
            "-f",
            "lavfi",
            "-i",
            f"aevalsrc='if(between(mod(t,10),1,1.02),0.1*sin(6283*t),0)':s=48000:d={duration}",
            "-vf",
            "drawbox=x=16:y=16:w=120:h=120:color=white:t=fill:enable='eq(mod(floor(n/25),10),1)'",
            "-c:v",
            "libx264",
            "-threads",
            "2",
            "-preset",
            "veryfast",
            "-c:a",
            "flac",
            root / "clock.mkv",
        ],
        check=True,
    )
    with (root / "clock.srt").open("x", encoding="utf-8") as sub:
        for i in range(intervals + 1):
            start = i * 10000 + 1000
            print(
                i + 1,
                f"{stamp(start)} --> {stamp(start + 1000)}",
                f"SYNC {i + 1}\n",
                sep="\n",
                file=sub,
            )
    with (root / "template.csv").open("x", newline="") as csvfile:
        writer = csv.writer(csvfile)
        writer.writerow(FIELDS)
        for i in range(intervals + 1):
            writer.writerow([i + 1] + [""] * 5)


def read(path):
    with path.open(newline="", encoding="utf-8-sig") as stream:
        rows = csv.DictReader(stream)
        if tuple(rows.fieldnames or ()) != FIELDS:
            raise ValueError("invalid header")
        result = []
        for i, row in enumerate(rows, 1):
            if None in row or int(row["event"]) != i:
                raise ValueError("missing or reordered event")
            values = [float(row[k]) for k in FIELDS[1:]]
            on, off, sound, sub_on, sub_off = values
            if not all(map(math.isfinite, values)) or on >= off or sub_on >= sub_off:
                raise ValueError("invalid clock reading")
            if result and any(a <= b for a, b in zip(values, result[-1])):
                raise ValueError("clock reversal")
            result.append(values)
    if len(result) != 361 or any(
        abs(v[0] - result[0][0] - i * 10000) > 1000 for i, v in enumerate(result)
    ):
        raise ValueError("requires a full hour of observations in milliseconds")
    return result


def compare(reference, editor):
    def offsets(events, signal, light):
        return [e[signal] - e[light] for e in events]

    for kind, signal, light in [("on", 3, 0), ("off", 4, 1), ("av", 2, 0)]:
        before = offsets(reference, signal, light)
        after = offsets(editor, signal, light)
        differences = [abs(a - b) for a, b in zip(before, after)]
        delta = stats(differences)
        yield dict(
            edge=kind,
            delta_ms=delta,
            reference_ms=stats(before),
            editor_ms=stats(after),
            drift_ms=after[-1] - after[0],
            gt2=sum(d > 80 for d in differences),
            within_limit=None
            if kind == "av"
            else delta["p95"] <= 40 and max(differences) <= 80,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--generate", type=Path)
    mode.add_argument("--compare", nargs=2, type=Path)
    args = parser.parse_args()
    if args.generate:
        generate(args.generate, 360)
    else:
        if args.compare[0].samefile(args.compare[1]):
            parser.error("independent observations required")
        results = list(compare(*map(read, args.compare)))
        for result in results:
            emit(**result)
        if any(r["within_limit"] is False for r in results):
            raise SystemExit("subtitle sync limit exceeded")

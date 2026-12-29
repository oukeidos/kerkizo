"""python examples/timeline.py BASE OTHER ... [--aligned ALIGNMENT] [--snapshot V3]"""

import argparse
import json
from pathlib import Path

from kerkizo.segmentwright import parse
from kerkizo.timeline import align_report, linked, read_rows

p = argparse.ArgumentParser()
p.add_argument("base", type=Path)
p.add_argument("other", type=Path, nargs="+")
p.add_argument("--aligned", type=Path)
p.add_argument("--snapshot", type=Path)
p.add_argument("--manual", action="append", default=[])
p.add_argument("--tolerance", type=int, default=120)
p.add_argument("--speed-cps", type=int, default=20)
args = p.parse_args()


def read(path):
    return parse(path.read_bytes())


base = read_rows(read(args.base))


def compare(path):
    return align_report(base, read_rows(read(path)), args.tolerance)


result = dict(transcripts=[compare(path) for path in args.other])
if args.aligned:
    result["alignment"] = compare(args.aligned)
if args.snapshot:
    result["translation"] = linked(
        read(args.snapshot),
        manual=args.manual,
        qa=dict(speed_cps=args.speed_cps),
        tolerance_ms=args.tolerance,
    )
print(json.dumps(result, ensure_ascii=False))

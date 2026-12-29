"""Check the original integrated export before editing. Print JSON to stdout."""

import argparse
import json
from pathlib import Path

from kerkizo.segmentwright import inspect_integrated, parse

p = argparse.ArgumentParser(description=__doc__)
for key in ("transcript", "integrated", "speakers", "srt"):
    p.add_argument(key, type=Path)
p.add_argument(
    "--merges", type=Path, help="integrated_merges.json (Segmentwright 0.3.1+)"
)
args = p.parse_args()
try:
    report = inspect_integrated(
        *(
            parse(f.read_bytes())
            for f in (args.transcript, args.integrated, args.speakers)
        ),
        args.srt.read_bytes(),
        merges=parse(args.merges.read_bytes()) if args.merges else None,
    )
except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
    p.error(str(exc))
print(json.dumps(report, ensure_ascii=False))

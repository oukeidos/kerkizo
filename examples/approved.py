"""Run after begin. Supply a reviewed patch or a separately approved plan hash."""

import argparse
from pathlib import Path

from kerkizo.api import core
from kerkizo.formats import encode, parse
from kerkizo.production import intake, prepare, publish


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("unit", type=Path)
    parser.add_argument("run")
    g = parser.add_mutually_exclusive_group(required=True)
    g.add_argument("--patch", type=Path)
    g.add_argument("--approved")
    g.add_argument("--decision", type=Path)
    g.add_argument("--target", type=Path)
    parser.add_argument("--base-sha256")
    parser.add_argument("--input", action="append", default=[])
    args = parser.parse_args()
    if not args.approved:
        work = intake(args.unit)
        print(encode(work).decode())
        head = work["brief"]["handoff"]
        source = args.unit / head["snapshot_file"]
        if args.patch:
            patch = parse(args.patch.read_bytes())
        elif args.decision:
            patch = core("decide", source, args.decision)
        else:
            target = parse(args.target.read_bytes())
            if (
                args.base_sha256 != head["base"]["snapshot_sha256"]
                or target["revision_id"] != head["base"]["revision_id"]
            ):
                parser.error("stale target or missing --base-sha256")
            patch = core("diff", source, target)
        print(prepare(args.unit, args.run, patch, args.input))
    else:
        print(
            encode(publish(args.unit, args.run, approved_sha256=args.approved)).decode()
        )
        print(encode(core("status", args.unit)).decode())


if __name__ == "__main__":
    main()

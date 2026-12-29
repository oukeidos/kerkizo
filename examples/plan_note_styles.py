"""Use one spec on an explicit list of units. Create plans only. Never publish."""

import json
import sys
from pathlib import Path

from kerkizo import presentation
from kerkizo.api import core
from kerkizo.formats import parse, require


def plans(spec):
    name, sizes = spec["name"], spec["sizes"]
    presentation.check_styles({name: sizes})
    units = [Path(item["unit"]).resolve(strict=True) for item in spec["units"]]
    require(units and len(set(units)) == len(units), "check unit list")
    for unit, item in zip(units, spec["units"], strict=True):
        view = core("produce", unit, dict(operation="inspect"))
        require(view["base"] == item["base"], "changed base, inspect again")
        # Check every current member, including notes outside the new link list.
        current = view.get("line_styles", {}).get(name)
        require(current == item["expected"], "check current sizes and linked cues")
        links = item.get("link", [])
        require(
            isinstance(links, list) and len(set(links)) == len(links), "check cue IDs"
        )
        require(links or current and current["count"], "no notes selected")
        if (
            current
            and current["line_sizes"] == sizes
            and set(links) <= set(current["cue_ids"])
        ):
            yield dict(unit=str(unit), unchanged=True)
            continue
        args = dict(
            line_styles={name: sizes}, reason=spec["reason"], evidence=item["evidence"]
        )
        if links:
            args["line_links"] = {key: name for key in links}
        result = core(
            "produce",
            unit,
            dict(
                operation="presentation",
                run=item["run"],
                base=item["base"],
                args=args,
            ),
        )
        yield dict(
            unit=str(unit),
            run=item["run"],
            **{
                k: result[k]
                for k in (
                    "line_style_changes",
                    "presentation_pending",
                    "plan_sha256",
                    "artifacts",
                )
            },
        )


if __name__ == "__main__":
    for row in plans(parse(Path(sys.argv[1]).read_bytes())):
        print(json.dumps(row, ensure_ascii=False), flush=True)

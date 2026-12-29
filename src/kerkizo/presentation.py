"""One versioned presentation per working copy. Cue text stays in tracks."""

import re
from copy import deepcopy
from difflib import SequenceMatcher

from .formats import canonical, names, require, sha, shape, tracks
from .i18n import tr

FIELDS = "Name Fontname Fontsize PrimaryColour SecondaryColour OutlineColour BackColour Bold Italic Underline StrikeOut ScaleX ScaleY Spacing Angle BorderStyle Outline Shadow Alignment MarginL MarginR MarginV Encoding".split()
DEFAULT = "Main,NanumGothic,67,&H00FFFFFF,&H000000FF,&H00120E0A,&H78000000,-1,0,0,0,100,100,0,0,1,3.4,1.5,2,90,90,62,1"
LIMIT = 4 * 1024 * 1024


def screens(p):
    return ([p["screen"]] if p["screen"] else []) + p.get("extra_screens", [])


def new(body, screen=None, profile_id="main", *, extra_screens=None):
    main = dict(zip(FIELDS, DEFAULT.split(","), strict=True))
    return dict(
        version=1,
        **({"extra_screens": list(extra_screens)} if extra_screens else {}),
        profile_id=profile_id,
        body=body,
        screen=screen,
        info=dict(
            Title="Kerkizo",
            ScriptType="v4.00+",
            PlayResX="1920",
            PlayResY="1080",
            WrapStyle="2",
            ScaledBorderAndShadow="yes",
        ),
        styles=dict(
            Main=main, Label=dict(main, Name="Label", Fontsize="53", Alignment="8")
        ),
        events={},
        rules={},
        evidence={},
        order=[],
        comments=[],
    )


def event(p, k, screen):
    name = "Label" if screen else "Main"
    default = (
        p["events"][k]["style"]
        if "style" in p["events"].get(k, {})
        else name
        if name in p["styles"]
        else next(
            (k for k, v in sorted(p["styles"].items()) if v["Name"] == name),
            min(p["styles"], default=""),
        )
    )
    return dict(
        dict(
            style=default,
            layer=int(screen),
            name="",
            margins=[0, 0, 0],
        ),
        **resolved(p, k),
    )


def resolved(p, key):
    """Return the visual values only. A name change does not alter the ASS."""
    attrs = p["events"].get(key, {})
    if "line_style" not in attrs:
        return attrs
    attrs = attrs.copy()
    name = attrs.pop("line_style")
    require(
        "line_sizes" not in attrs
        and isinstance(name, str)
        and name in p.get("line_styles", {}),
        tr("Check format links and individual sizes"),
    )
    return dict(attrs, line_sizes=p["line_styles"][name])


def digest(value):
    return sha(canonical(value).encode())


def scalar(v):
    return isinstance(v, str) and not re.search(r"[\x00-\x1f,]", v)


def number(n):
    return type(n) is int and 0 <= n <= 999999


def validate_line_sizes(sizes, count):
    """One absolute size or style default per hard line. Omit all-default lists."""
    require(
        type(sizes) is list
        and len(sizes) == count
        and any(n is not None for n in sizes)
        and all(n is None or type(n) is int and 1 <= n <= 999 for n in sizes),
        "line_sizes: one integer 1–999 or null per line, omit if all default",
    )


def reflow_sizes(before, after, sizes):
    """Keep slots on rewrites. Anchor insertions and deletions on unchanged lines."""
    if len(before) == len(after):
        return sizes
    result = [None] * len(after)
    if not any(sizes):
        return result
    match = SequenceMatcher(
        None, [v["text"] for v in before], [v["text"] for v in after]
    )
    for _, i, j, x, y in match.get_opcodes():
        n = min(j - i, y - x)
        result[x : x + n] = sizes[i : i + n]
    return result


def set_sizes(events, key, sizes):
    """Replace only the override, without materializing an implicit style."""
    attrs = dict(events.get(key, {}))
    require("line_style" not in attrs, tr("Unlink shared format first"))
    if sizes is None:
        attrs.pop("line_sizes", None)
    else:
        attrs["line_sizes"] = sizes
    if attrs:
        events[key] = attrs
    else:
        events.pop(key, None)


def check_styles(styles):
    seen = set()
    for name, sizes in styles.items():
        require(
            isinstance(name, str)
            and 0 < len(name) <= 64
            and name.isprintable()
            and name == name.strip()
            and name.casefold() not in seen,
            tr("Use unique format names of 1–64 characters"),
        )
        seen.add(name.casefold())
        require(type(sizes) is list, "line_sizes")
        validate_line_sizes(sizes, len(sizes))


def style_usage(p):
    usage = {
        key: dict(line_sizes=sizes, cue_ids=[], count=0)
        for key, sizes in p.get("line_styles", {}).items()
    }
    for k, attrs in p.get("events", {}).items():
        if name := attrs.get("line_style"):
            usage[name]["cue_ids"].append(k)
            usage[name]["count"] += 1
    for row in usage.values():
        row["cue_ids"].sort()
    return usage


def change_styles(
    p, *, line_styles=None, line_links=None, rename_styles=None, line_sizes=None
):
    """Apply a working-copy-local change. Detach and delete freeze current sizes."""
    events = p["events"].copy()
    styles = p.get("line_styles", {}).copy()
    for change in (line_styles, line_links, rename_styles, line_sizes):
        require(change is None or type(change) is dict, tr("Check line format changes"))
    renames = rename_styles or {}
    for old, new in renames.items():
        require(
            old in p.get("line_styles", {})
            and isinstance(new, str)
            and new not in styles
            and new not in renames,
            tr("Check line format name"),
        )
        styles[new] = styles.pop(old)
    if renames:
        for key, attrs in events.items():
            if (name := attrs.get("line_style")) in renames:
                events[key] = dict(attrs, line_style=renames[name])
    for name, sizes in (line_styles or {}).items():
        if sizes is None:
            require(name in styles, tr("No line format to delete"))
            previous = styles.pop(name)
            for key, attrs in events.items():
                if attrs.get("line_style") == name:
                    row = events[key] = attrs.copy()
                    del row["line_style"]
                    row["line_sizes"] = previous.copy()
        else:
            require(type(sizes) is list, "line_sizes")
            styles[name] = sizes.copy()
    check_styles(styles)
    for key, name in (line_links or {}).items():
        attrs = events[key] = events.get(key, {}).copy()
        if name is None:
            require("line_style" in attrs, tr("No line format link to remove"))
            attrs["line_sizes"] = styles[attrs.pop("line_style")].copy()
        else:
            require(isinstance(name, str) and name in styles, tr("Check line format"))
            attrs.pop("line_sizes", None)
            attrs["line_style"] = name
    for key, sizes in (line_sizes or {}).items():
        if sizes is None:
            require("line_sizes" in events.get(key, {}), "no sizes to reset")
        set_sizes(events, key, sizes)
    p["events"] = events
    if styles:
        p["line_styles"] = styles
    else:
        p.pop("line_styles", None)


def adjust_lines(p, pairs):
    """Copy only once per edit so undo and previews keep their original events."""
    events = p["events"]
    for before, after in pairs:
        key = before["cue_id"]
        attrs = resolved(p, key)
        sizes = attrs.get("line_sizes")
        if sizes and len(sizes) != len(after["lines"]):
            if events is p["events"]:
                events = events.copy()
            sizes = reflow_sizes(before["lines"], after["lines"], sizes)
            events[key] = attrs
            set_sizes(events, key, sizes if any(sizes) else None)
    return p if events is p["events"] else dict(p, events=events)


def style(row):
    require(set(row) == set(FIELDS), "style fields")
    for key, v in row.items():
        require(scalar(v) and v.strip() == v and v, "invalid style " + key)
        if key in ("Name", "Fontname"):
            continue
        if key.endswith("Colour"):
            ok = re.fullmatch("&H[0-9a-fA-F]{8}", v)
        elif key in ("Bold", "Underline", "StrikeOut", "Italic"):
            ok = v in ("-1", "0", "1")
        elif key in ("Alignment", "BorderStyle"):
            ok = v in (list("123456789") if key == "Alignment" else ["1", "3"])
        elif key.startswith("Margin") or key == "Encoding":
            ok = re.fullmatch("[0-9]{1,6}", v)
        else:
            ok = re.fullmatch(r"-?[0-9]{1,6}(?:\.[0-9]{1,8})?", v) and (
                key in ("Angle", "Spacing") or float(v) >= 0
            )
        require(ok, "invalid style " + key)


def validate(s):
    if "presentation" not in s:
        return
    p = shape(s["presentation"], "presentation")
    ts = tracks(s)
    b, t = p["body"], p["screen"]
    ids = screens(p)
    require(
        (t or not ids) and len(ids) == len(set(ids)) and b not in ids,
        "duplicate profile member",
    )
    require(
        b != t
        and all(
            k in ts
            and not ts[k].get("archived")
            and ts[k]["role"] in ("translation", "other", "transcript")
            for k in (b, *ids)
            if k is not None
        ),
        "profile track",
    )
    for t in ids:
        require(
            ts[t]["role"] == "other"
            and ts[t].get("content") == "signs"
            and ts[t]["language"] == ts[b]["language"],
            "screen track",
        )
    body = set(names(ts[b]["cues"]))
    signs = {k for t in ids for k in names(ts[t]["cues"])}
    cues = {c["cue_id"]: c for tid in (b, *ids) for c in ts[tid]["cues"]}
    ids = cues.keys()
    info = p["info"]
    require(
        info.keys() == new(b)["info"].keys()
        and info["ScriptType"] == "v4.00+"
        and info["WrapStyle"] in list("0123")
        and info["ScaledBorderAndShadow"] in ("yes", "no")
        and all(
            re.fullmatch("[1-9][0-9]{0,4}", info[k]) for k in ("PlayResX", "PlayResY")
        )
        and not re.search(r"[\x00\r\n]", info["Title"]),
        "script info",
    )
    require(p["styles"], "missing styles")
    check_styles(p.get("line_styles", {}))
    require(len(set(p["order"])) == len(p["order"]), "duplicate order")
    seen = set()
    for key, row in p["styles"].items():
        shape(key, "id")
        style(row)
        n = row["Name"].casefold()
        require(n not in seen, "duplicate style")
        seen.add(n)
    require(p["events"].keys() <= ids and set(p["order"]) <= ids, "missing event cue")
    for k in ids:
        a = event(p, k, k in signs)
        require(
            a.keys() <= {"style", "layer", "name", "margins", "pos", "an", "line_sizes"}
            and isinstance(a["style"], str)
            and a["style"] in p["styles"]
            and number(a["layer"])
            and scalar(a["name"])
            and isinstance(a["margins"], list)
            and len(a["margins"]) == 3
            and all(map(number, a["margins"])),
            "invalid event",
        )
        if "pos" in a:
            require(
                type(a["pos"]) is list
                and len(a["pos"]) == 2
                and all(map(number, a["pos"])),
                "position",
            )
        if "an" in a:
            require(number(a["an"]) and 1 <= a["an"] <= 9, "alignment")
        if "line_sizes" in a:
            validate_line_sizes(a["line_sizes"], len(cues[k]["lines"]))
    for key, r in p["rules"].items():
        if r.get("mode") == "inline":
            from . import inline

            inline.validate_rule(r)
            require(key in signs and r["body_cue_id"] in body, "missing inline cue")
            continue
        require(
            key in signs
            and r.keys() <= {"mode", "body_cue_id", "short_text", "window_ms", "reason"}
            and r.get("mode") in ("solo", "join", "omit")
            and isinstance(r.get("reason"), str)
            and bool(r["reason"].strip()),
            "SRT rule",
        )
        if r["mode"] == "join":
            require(
                isinstance(r.get("body_cue_id"), str) and r.get("body_cue_id") in body,
                "missing body cue",
            )
        else:
            require("body_cue_id" not in r, "unexpected body")
        if "window_ms" in r:
            w = r["window_ms"]
            require(
                type(w) is list
                and len(w) == 2
                and all(type(x) is int for x in w)
                and 0 <= w[0] < w[1] <= s.get("duration_ms", 2**53 - 1),
                "SRT window",
            )
        if "short_text" in r:
            require(
                isinstance(r["short_text"], str)
                and "\x00" not in r["short_text"]
                and all(l.strip() for l in r["short_text"].split("\n"))
                and "\r" not in r["short_text"],
                "empty short text",
            )
    refs = {
        c["cue_id"]
        for v in ts.values()
        if v["role"] == "reference" and not v.get("archived")
        for c in v["cues"]
    }
    for k, v in p["evidence"].items():
        require(
            k in signs and (v in refs or v.startswith("observed/") and v[9:].strip()),
            "screen evidence",
        )
    for c in p["comments"]:
        require(
            c.startswith((";", "Comment:")) and not re.search(r"[\x00\r\n]", c),
            "comment",
        )
    if "source" in p:
        src = p["source"]
        raw = src["raw"].encode()
        require(len(raw) <= LIMIT and sha(raw) == src["sha256"], "ASS source hash")


def rename(p, mapping):
    p = deepcopy(p)

    def change(k):
        return mapping.get(k, k)

    for key in ("events", "rules", "evidence"):
        p[key] = {change(k): v for k, v in p[key].items()}
    p["order"] = list(map(change, p["order"]))
    for r in p["rules"].values():
        if "body_cue_id" in r:
            r["body_cue_id"] = change(r["body_cue_id"])
    p["evidence"] = {k: change(v) for k, v in p["evidence"].items()}
    return p

"""Immutable named ranges over the existing verified linear history."""

from datetime import datetime, timezone

from .formats import base, canonical, encode, parse, require, sha
from .i18n import tr


def fingerprint(obj):
    return sha(canonical(obj).encode())


def title(value):
    require(
        isinstance(value, str)
        and value.strip() == value
        and 0 < len(value) <= 160
        and value.isprintable(),
        tr("Check work name"),
    )
    return value


def submissions(reviews):
    return {key: value for row in reviews for key, value in row["submissions"].items()}


class Journal:
    def __init__(self, u, s, raw, past, reviews):
        self.u = u
        self.s = s
        self.patches = past[::-1]
        self.refs = {p["base"]["revision_id"]: p["base"] for p in self.patches}
        self.refs[s["revision_id"]] = base(s, raw)
        self.ids = list(self.refs)
        self.responses = submissions(reviews)
        self.requests = {r["request"]["request_id"]: r["request"] for r in reviews}
        self.folder = u / "state/commits"
        require(not self.folder.is_symlink(), "commit directory")
        self.records = {}
        self.tags = {}
        self.last = None
        self.tip = None
        self.root = self.point(self.ids[0], {})
        self.head = self.point(self.ids[-1], self.responses)
        for seq, path in enumerate(sorted(self.folder.glob("*.json")), 1):
            require(not path.is_symlink(), "commit symlink")
            row = parse(path.read_bytes())
            key = fingerprint(row)
            require(
                path.name == f"{seq:09}-{key}.json"
                and row["parent"] == self.tip
                and row["identity"] == s["identity"]
                and row["schema"] == "subwork.commit.v1",
                "invalid commit chain",
            )
            self.accept(key, row)
        self.token = fingerprint([self.head, self.tip])

    def point(self, rid, responses):
        return dict(base=self.refs[rid], responses=responses)

    def position(self, point):
        require(point.keys() == {"base", "responses"}, "invalid commit point")
        rid = point["base"]["revision_id"]
        require(
            self.refs.get(rid) == point["base"]
            and point["responses"].items() <= self.responses.items(),
            "unknown revision or response",
        )
        return self.ids.index(rid)

    def accept(self, key, row):
        self.position(row["end"])
        name = title(row["title"])
        if row["kind"] == "tag":
            require(name not in self.tags, tr("Tag already exists"))
            self.tags[name] = row["end"]
        else:
            require(
                row["kind"] == "commit"
                and self.position(row["start"]) <= self.position(row["end"])
                and row["start"]["responses"].items() <= row["end"]["responses"].items()
                and row["start"] != row["end"],
                tr("No saved differences"),
            )
            self.last = row["end"]
        self.records[key] = row
        self.tip = key

    def resolve(self, ref):
        if ref == "HEAD":
            return self.head
        if ref == "ROOT":
            return self.root
        if ref.startswith("@"):
            return self.tags[ref[1:]]
        if ref.startswith("rev:"):
            return self.point(ref[4:], {})
        return self.records[ref]["end"]

    def describe(self):
        return dict(
            token=self.token,
            head=self.head,
            revisions=self.ids,
            records=[dict(row, id=k) for k, row in reversed(self.records.items())],
        )

    def append(self, kind, spec, author):
        from .store import persist

        require(
            spec.keys() <= {"title", "description", "token", "start", "end"}
            and spec["token"] == self.token,
            "stale commit plan",
        )
        desc = spec.get("description", "")
        require(
            isinstance(desc, str) and len(desc) <= 4000 and "\0" not in desc,
            "description",
        )
        row = dict(
            schema="subwork.commit.v1",
            identity=self.s["identity"],
            parent=self.tip,
            kind=kind,
            title=spec["title"],
            description=desc,
            author=author,
            created_at=datetime.now(timezone.utc).isoformat(),
            end=self.resolve(spec.get("end", "HEAD")),
        )
        if kind == "commit":
            start = spec.get("start", self.last or self.root)
            row["start"] = self.resolve(start) if isinstance(start, str) else start
        else:
            require("start" not in spec, "tag start")
        key = fingerprint(row)
        self.accept(key, row)
        path = self.folder / f"{len(self.records):09}-{key}.json"
        persist(path, encode(row))
        return dict(row, id=key)

    def compare(self, source, target, opts):
        if source == "PARENT":
            a = self.records[target]["start"]
        else:
            a = self.resolve(source)
        return self.compare_points(a, self.resolve(target), opts)

    def compare_points(self, a, b, opts):
        from .commit_diff import compare
        from .store import load

        i, j = self.position(a), self.position(b)
        require(i <= j, tr("Check comparison base order"))
        left, right = (load(self.u, self.ids[n])[0] for n in (i, j))
        result = compare(left, right, self.patches[i:j], **opts)
        from .comment_history import decisions

        related = decisions(self.patches[i:j][::-1])
        referenced = {key[0] for key in related}
        submitted = b["responses"].keys() - a["responses"].keys()
        responses = []
        linked = []
        for path in sorted((self.u / "reviews").glob("*/responses/*.json")):
            rid = path.stem
            if rid not in submitted and rid not in referenced:
                continue
            raw = path.read_bytes()
            digest = sha(raw)
            require(digest == self.responses[rid], "response changed")
            response = parse(raw)
            if rid in submitted:
                responses.append(response)
            if rid not in referenced:
                continue
            prompts = {
                item["item_id"]: item["prompt"]
                for item in self.requests[response["request_id"]]["items"]
            }
            for entry in response["notes"] + response["answers"]:
                key = (rid, entry.get("answer_id", entry.get("note_id")), digest)
                if key in related:
                    linked.append(
                        dict(
                            response_id=rid,
                            entry=entry,
                            prompt=prompts.get(entry.get("item_id")),
                            result=related[key],
                        )
                    )
        return dict(
            result,
            start=a,
            end=b,
            responses=responses,
            linked_reviews=linked,
            token=self.token,
        )

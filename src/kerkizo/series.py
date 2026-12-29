"""Atomic project manifests over immutable unit points and independent documents."""

import fcntl
import os
import re
import tomllib
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import document, store
from .commit_diff import compare
from .commits import Journal, fingerprint, title
from .formats import encode, parse, require, sha
from .i18n import tr
from .turns import output_path


@contextmanager
def directory_lock(path, exclusive=False):
    fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def child(root, name):
    require(
        isinstance(name, str)
        and name not in ("", ".", "..")
        and Path(name).name == name,
        "invalid member",
    )
    path = root / name
    require(path.resolve() == path, "symlink member")
    return path


def check_project(root):
    manifest = tomllib.loads((root / "project.toml").read_text("utf8"))
    workspace = root.parent.parent
    entry = tomllib.loads((workspace / "workspace.toml").read_text("utf8"))["projects"][
        root.name
    ]
    require(
        manifest["id"] == root.name
        and entry["layout"] == "standard"
        and entry["read_only"] is False
        and (workspace / entry["path"]).resolve() == root,
        "registration",
    )
    return root.name


class Series:
    def __init__(self, path):
        path = Path(path)
        require(not path.is_symlink(), "symlink source")
        path = path.resolve(strict=True)
        self.single = path.is_file()
        self.root = path.parent if self.single else path
        if self.single:
            require(path.suffix.lower() == ".subwork", tr("Check standalone file"))
            output_path(path)
            self.scope = dict(document=path.name)
            self.folder = child(self.root, path.name + ".history")
        else:
            self.scope = dict(project=check_project(self.root))
            self.folder = child(self.root, "commits")
        self.objects = child(self.folder, "objects")
        self.entries = child(self.folder, "records")

    def history(self):
        rows = {}
        latest = None
        for i, path in enumerate(sorted(self.entries.glob("*.json")), 1):
            require(not path.is_symlink(), "symlink record")
            row = parse(path.read_bytes())
            key = fingerprint(row)
            require(
                path.name == f"{i:09}-{key}.json"
                and row["scope"] == self.scope
                and row["schema"] == "subwork.series.v1"
                and row["parent"] == latest,
                "invalid project history",
            )
            latest = key
            rows[key] = row
        return rows

    def unit(self, name):
        u = child(self.root / "units", name)
        require(
            not self.single
            and u.is_dir()
            and store.registered(u)["identity"]["project_id"] == self.root.name,
            tr("Check project and episode"),
        )
        return u

    def blob(self, key):
        require(re.fullmatch("[a-f0-9]{64}", key), "document key")
        return child(self.objects, key)

    def record(self, spec, approval=None):
        require(
            isinstance(spec, dict) and spec.keys() <= {"title", "units", "documents"},
            "project spec",
        )
        refs = spec.get("units", {})
        paths = spec.get("documents", {})
        if self.single:
            require(
                spec.keys() == {"title"},
                tr("Specify only a title for standalone files"),
            )
            paths = {"document": self.scope["document"]}
        require(
            type(refs) is dict and type(paths) is dict and (refs or paths),
            tr("Episode or work file required"),
        )
        units = {
            k: self.unit(k)
            for k in sorted(refs.keys() | (paths.keys() if not self.single else set()))
        }
        files = {}
        for name, rel in paths.items():
            root = units[name] if not self.single else self.root
            path = root / rel
            require(
                not Path(rel).is_absolute()
                and path.resolve(strict=True) == path
                and path.is_relative_to(root)
                and path.suffix.lower() == ".subwork",
                tr("Use a path relative to the episode"),
            )
            files[name] = path
        with ExitStack() as stack:
            stack.enter_context(directory_lock(self.root, approval is not None))
            for u in units.values():
                stack.enter_context(store.unit_lock(u, shared=True))
            for folder in sorted({f.parent for f in files.values()} - {self.root}):
                stack.enter_context(directory_lock(folder))
            rows = self.history()
            prev = next(reversed(rows), None)
            record = dict(
                schema="subwork.series.v1",
                scope=self.scope,
                parent=prev,
                title=title(spec["title"]),
                units={},
                documents={},
            )
            before = {u: store.inventory(u) for u in units.values()}
            proofs = {}
            for name, ref in sorted(refs.items()):
                u = units[name]
                info = store.unit(u, recorded=True)
                with store.snapshot_reads():
                    ctx = store.read_context(u, info, False)
                    _, s, raw, past, *_ = ctx
                    j = Journal(u, s, raw, past, ctx[-2])
                    point = j.resolve(ref)
                    store.load(u, point["base"]["revision_id"], proofs)
                    proofs.update(ctx[-1])
                    record["units"][name] = dict(
                        ref=ref, point=point, identity=s["identity"]
                    )
            for name, path in files.items():
                doc, key = document.read(path)
                if not self.single and doc["media"]:
                    who = store.registered(units[name])["identity"]
                    require(
                        doc["media"]["sha256"] == who["media_sha256"]
                        and doc["media"]["audio"] == who["audio_index"],
                        tr("Work file for another video"),
                    )
                record["documents"][name] = dict(path=paths[name], sha256=key)
            expected = fingerprint(record)
            if approval is not None:
                require(
                    approval == expected,
                    tr("Project commit plan changed. Review it again."),
                )
                for name, path in files.items():
                    key = record["documents"][name]["sha256"]
                    raw = store.checked_read(path, proofs)
                    require(sha(raw) == key, tr("Work file changed"))
                    store.persist(self.blob(key), raw)
            require(
                store.unchanged(proofs)
                and all(before[u] == store.inventory(u) for u in units.values()),
                tr("Changed during project commit"),
            )
            if approval is None:
                return dict(record, approval=expected)
            if not self.single:
                check_project(self.root)
            record.update(
                created_at=datetime.now(timezone.utc).isoformat(), approval=expected
            )
            key = fingerprint(record)
            store.persist(
                self.entries / f"{len(rows) + 1:09}-{key}.json", encode(record)
            )
            return dict(record, id=key)

    def read_doc(self, ref):
        doc, key = document.read(self.blob(ref["sha256"]))
        require(key == ref["sha256"], tr("Work file fingerprint mismatch"))
        return doc

    def copy(self, key, name, dest):
        ref = self.history()[key]["documents"][name]
        doc = self.read_doc(ref)
        dest = Path(dest).absolute()
        require(dest.suffix.lower() == ".subwork", tr("Specify a new .subwork file"))
        if doc["media"]:
            root = self.root if self.single else self.unit(name)
            orig = root / ref["path"]
            doc["media"]["path"] = os.path.relpath(
                orig.parent / doc["media"]["path"], dest.parent
            )
        return dict(
            sha256=document.replace_file(dest, encode(doc)), original=ref["sha256"]
        )

    def diff(self, a, b, only=None):
        rows = self.history()
        require(
            list(rows).index(a) <= list(rows).index(b), tr("Check comparison order")
        )
        old, new = rows[a], rows[b]
        result = {}
        for kind in ("units", "documents"):
            left, right = old[kind], new[kind]
            changes = {}
            result[kind] = changes
            for name in sorted(left.keys() | right.keys()):
                if only is not None and name != only:
                    continue
                if name not in left or name not in right:
                    changes[name] = dict(status="added" if name in right else "removed")
                    continue
                x, y = left[name], right[name]
                if kind == "units":
                    require(x["identity"] == y["identity"], tr("Different editions"))
                    report = store.project("series-diff", self.unit(name), (x, y))
                else:
                    docs = [self.read_doc(ref) for ref in (x, y)]

                    def media(d):
                        info = d["media"]
                        return (info["sha256"], info["audio"]) if info else None

                    require(media(docs[0]) == media(docs[1]), tr("Different video"))
                    report = compare(
                        *(dict(d, duration_ms=document.UNLIMITED) for d in docs)
                    )
                    report["media_sha256"] = (docs[1]["media"] or {}).get("sha256")
                    report["notes_changed"] = docs[0]["notes"] != docs[1]["notes"]
                changes[name] = (
                    report
                    if only is not None
                    else dict(
                        status="same" if x == y else "changed",
                        events=len(report["events"]),
                        blocks=len(report["blocks"]),
                        responses=len(report.get("responses", [])),
                        notes_changed=report.get("notes_changed", False),
                    )
                )
        require(any(result.values()), tr("No episodes to compare"))
        return result

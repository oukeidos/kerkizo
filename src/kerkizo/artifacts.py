"""Append-only production outputs. All paths are relative to a new unit run."""

from pathlib import Path

from .formats import digest, encode, render, require
from .production import fingerprints, run_path


class Run:
    def __init__(self, work, name):
        work.check()
        self.work = work
        self.folder = run_path(work.unit, name)
        self.folder.mkdir(parents=True)
        self.files = {}

    def capture_inputs(self, paths):
        return self.work.verify_inputs(paths)

    def save(self, name, raw):
        require(
            isinstance(name, str)
            and Path(name).name == name
            and name not in ("", ".", "..", "manifest.json"),
            "artifact name",
        )
        self.work.check()
        require(
            not self.folder.is_symlink() and not self.folder.parent.is_symlink(),
            "unsafe run",
        )
        path = self.folder / name
        with path.open("xb") as f:
            f.write(raw)
        self.files[name] = digest(path)
        return path

    def save_json(self, name, obj):
        return self.save(name, encode(obj))

    def save_srt(self, name, track):
        return self.save(name, render(track))

    def verify(self):
        self.work.check()
        require(fingerprints(self.folder, self.files) == self.files, "artifact changed")

    def report(self):
        self.verify()
        manifest = dict(
            base=self.work.base,
            identity=self.work.snapshot["identity"],
            inputs=self.work.inputs.copy(),
            outputs=self.files.copy(),
        )
        with (self.folder / "manifest.json").open("xb") as out:
            out.write(encode(manifest))
        return manifest

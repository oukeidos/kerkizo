"""Audit candidate storage calls, including native and subprocess boundaries."""

import ast
import collections
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src/kerkizo"
GROUPS = {
    "input": "read_bytes read_text read readline readinto digest fromfile load",
    "output": "write_bytes write_text write flush truncate persist replace_file export",
    "metadata": "stat lstat exists is_file is_dir is_symlink iterdir glob rglob scandir listdir resolve access readlink",
    "handle": "open fdopen close NamedTemporaryFile TemporaryDirectory mkstemp mkdtemp",
    "publish": "fsync flock lockf link replace rename unlink mkdir makedirs remove rmdir copyfile copy2 copytree rmtree symlink chmod",
    "external": "check_output run Popen call CDLL Player command spectrum overview",
}
OPS = {op: group for group, words in GROUPS.items() for op in words.split()}


def inventory():
    for path in sorted(ROOT.rglob("*.py")):
        tree = ast.parse(path.read_text())
        parents = {
            kid: node for node in ast.walk(tree) for kid in ast.iter_child_nodes(node)
        }
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call):
                continue
            name = ast.unparse(call.func)
            op = name.split(".")[-1]
            if op in {"close", "remove", "run", "flush"} and not name.startswith(
                ("os.", "subprocess.", "sp.", "f.", "self.lease.", "temp.", "tmp.")
            ):
                continue
            if op == "read" and name == "read" and path.name != "local.py":
                continue
            if op not in OPS:
                continue
            if op == "replace" and len(call.args) > 1:
                # str.replace(), excluding the two-argument os.replace().
                if ast.unparse(call.func) != "os.replace":
                    continue
            node = call
            while node in parents and not isinstance(
                node, (ast.FunctionDef, ast.AsyncFunctionDef)
            ):
                node = parents[node]
            yield dict(
                source=path.relative_to(ROOT).as_posix(),
                line=call.lineno,
                function=getattr(node, "name", "<module>"),
                operation=op,
                group=OPS[op],
            )


if __name__ == "__main__":
    rows = sorted(inventory(), key=lambda r: (r["source"], r["line"]))
    for row in rows:
        print(json.dumps(row))
    print(
        json.dumps(
            dict(
                sites=len(rows),
                modules=len({r["source"] for r in rows}),
                groups=collections.Counter(r["group"] for r in rows),
            )
        )
    )

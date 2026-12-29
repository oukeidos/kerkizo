"""The product name can change without changing the interchange format."""

import json
import subprocess
import sys
from pathlib import Path

from kerkizo.environment import full_verify


def test_cli_and_module_keep_wire_format():
    root = Path(__file__).resolve().parents[1]
    expected = subprocess.check_output([root / "kerkizo", "capabilities"])
    assert json.loads(expected)["schema"] == "subwork.capabilities.v1"
    cmd = [sys.executable, "-B", "-m", "kerkizo", "capabilities"]
    assert subprocess.check_output(cmd, cwd=root / "src") == expected


def test_full_verify_accepts_either_name(monkeypatch):
    monkeypatch.delenv("SUBWORK_FULL_VERIFY", raising=False)
    monkeypatch.delenv("KERKIZO_FULL_VERIFY", raising=False)
    assert not full_verify()
    monkeypatch.setenv("SUBWORK_FULL_VERIFY", "1")
    monkeypatch.setenv("KERKIZO_FULL_VERIFY", "")
    assert full_verify()
    monkeypatch.delenv("SUBWORK_FULL_VERIFY")
    monkeypatch.setenv("KERKIZO_FULL_VERIFY", "1")
    assert full_verify()

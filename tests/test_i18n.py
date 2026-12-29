import ast
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from kerkizo import i18n
from kerkizo.editor import local


@pytest.mark.parametrize(
    "tag, expected", [("ko_KR.UTF-8", "ko"), ("en_GB", "en"), ("fr", "en"), ("C", "en")]
)
def test_locale(tag, expected):
    assert i18n.resolve("auto", {"LANG": tag}) == expected
    assert i18n.resolve("ko", {"LANG": tag}) == "ko"


def test_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert i18n.preference(local.read()) == "en"
    local.update(width=850)
    assert local.read()["ui_language"] == "en"
    local.config().write_text('{"language":"ja","width":1234}')
    assert i18n.preference(local.read()) == "en"
    local.preferences("ja", 220, 280, "en")
    assert local.read() == dict(
        ui_language="en", language="ja", zoom=220, pad=280, width=1234
    )
    assert i18n.preference({"ui_language": "unknown"}) == "en"
    with pytest.raises(ValueError):
        local.preferences("ja", 220, 280, "invalid")


def test_cli_override(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("KERKIZO_UI_LANG", raising=False)
    monkeypatch.setenv("LANGUAGE", "zh_HK")
    local.preferences("ja", 120, 200, "ko")
    before = local.config().read_bytes()
    for cmd in [["kerkizo", "editor"], ["kerkizo-editor"]]:
        cmd[0] = Path(sys.executable).with_name(cmd[0])
        output = subprocess.check_output([*cmd, "--help"], text=True)
        assert "Kerkizo 자막 편집기" in output
        for tag, code in [("en", "en"), ("auto", "zh-Hant"), ("zh-CN", "zh-Hans")]:
            output = subprocess.check_output(
                [*cmd, "--ui-lang", tag, "--lang", "ja", "--help"], text=True
            )
            assert i18n.catalog(code).gettext("Kerkizo subtitle editor") in output
        invalid = subprocess.run(
            [*cmd, "--ui-lang", "unknown", "--help"], capture_output=True, text=True
        )
        assert invalid.returncode == 2 and "zh-Hant" in invalid.stderr
        assert local.config().read_bytes() == before


@pytest.mark.parametrize("count", [0, 1, 2])
def test_deletion_question(count):
    for code in ("en", "ko"):
        text = (
            i18n.catalog(code)
            .ngettext("Delete {n} cue?", "Delete {n} cues?", count)
            .format(n=count)
        )
        if code == "en":
            assert text == f"Delete {count} cue{'s' if count != 1 else ''}?"
        else:
            assert text == f"{count}개 자막을 삭제할까요?"


def test_catalog_set_and_placeholders():
    # No build tools are needed to run the installed application or unit suite.
    from runpy import run_path

    project = Path(__file__).resolve().parents[1]
    checker = run_path(str(project / "scripts" / "i18n.py"))
    entries = checker["extract"]()
    fields = checker["fields"]
    assert (project / "po" / "kerkizo.pot").read_text() == checker["template"](entries)
    assert {p.stem for p in (project / "po").glob("*.po")} == set(i18n.LANGUAGES) - {
        "en"
    }
    for code in i18n.LANGUAGES:
        translations = i18n.catalog(code)
        for key, ids in entries.items():
            for n in (0, 1, 2) if len(ids) == 2 else (1,):
                text = (
                    translations.ngettext(*ids, n)
                    if len(ids) == 2
                    else translations.gettext(key)
                )
                assert text and fields(text) == fields(key), (code, key)
                if code != "en":
                    lookup = (key, translations.plural(n)) if len(ids) == 2 else key
                    assert lookup in translations._catalog, (code, key)


@pytest.mark.parametrize(
    "tag,code",
    [
        ("ja_JP.UTF-8", "ja"),
        ("zh", "zh-Hans"),
        ("zh_CN.UTF-8", "zh-Hans"),
        ("zh-SG", "zh-Hans"),
        ("zh-TW", "zh-Hant"),
        ("zh_HK", "zh-Hant"),
        ("zh-MO", "zh-Hant"),
        ("zh-Hant-CN", "zh-Hant"),
        ("zh_Hans_TW", "zh-Hans"),
    ],
)
def test_east_asian_tags(tag, code):
    assert i18n.resolve("auto", {"LANG": "ko", "LC_MESSAGES": tag}) == code
    assert i18n.resolve("auto", {"LANGUAGE": "fr:" + tag, "LANG": "en"}) == code
    assert i18n.option(tag) == code
    assert i18n.resolve("ko", {"LANG": tag}) == "ko"


def test_distinct_cjk_labels():
    for code, save in [("ja", "保存"), ("zh-Hans", "保存"), ("zh-Hant", "儲存")]:
        catalog = i18n.catalog(code)
        assert catalog.gettext("Save") == save
        assert catalog.gettext("Interface language") in (
            "表示言語",
            "界面语言",
            "介面語言",
        )


def test_default_language_and_scope(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("KERKIZO_UI_LANG", raising=False)
    monkeypatch.setenv("LANGUAGE", "ko")
    cmd = Path(sys.executable).with_name("kerkizo")

    def title(*args):
        return subprocess.check_output([cmd, *args, "editor", "--help"], text=True)

    assert "Kerkizo subtitle editor" in title()
    assert "Kerkizo 자막 편집기" in title("--ui-lang=auto")
    local.preferences("ja", 200, 100, "ko")
    assert "Kerkizo 자막 편집기" in title()
    monkeypatch.setenv("KERKIZO_UI_LANG", "ja")
    assert i18n.catalog("ja").gettext("Kerkizo subtitle editor") in title()
    assert "Kerkizo subtitle editor" in title("--ui-lang", "en")
    assert local.read()["language"] == "ja" and local.read()["ui_language"] == "ko"


@pytest.mark.parametrize("code", i18n.LANGUAGES)
def test_command_messages(tmp_path, monkeypatch, code):
    cmd = Path(sys.executable).with_name("kerkizo")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("KERKIZO_UI_LANG", "ko" if code == "en" else "en")
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    sample = Path(__file__).resolve().parents[1] / "examples/walkthrough.py"
    unit = subprocess.check_output(
        [sys.executable, sample, "--practice"], text=True
    ).strip()

    def handoff(language):
        return subprocess.run(
            [cmd, "--ui-lang", language, "handoff", unit, "--brief", "--progress"],
            capture_output=True,
            text=True,
            check=True,
        )

    before = handoff("en")
    result = handoff(code)
    assert json.loads(before.stdout) == json.loads(result.stdout)
    translate = i18n.catalog(code).gettext
    progress = [json.loads(line)["progress"] for line in result.stderr.splitlines()]
    assert progress[-1] == translate("Check complete")
    assert translate("Checking project and input") in progress
    error = subprocess.run(
        [cmd, "--ui-lang", code, "finish", unit], capture_output=True, text=True
    )
    assert error.returncode == 2 and not error.stdout
    assert json.loads(error.stderr)["error"] == translate(
        "Editing lock changed. Check the latest version and lock."
    )
    monkeypatch.setenv("KERKIZO_UI_LANG", code)
    aux = subprocess.run(
        [sys.executable, "-m", "kerkizo.scratch", tmp_path],
        capture_output=True,
        text=True,
    )
    assert aux.returncode == 2 and translate("A command is required") in aux.stderr


def test_invalid_command_language():
    error = subprocess.run(
        [Path(sys.executable).with_name("kerkizo"), "--ui-lang=unknown", "help"],
        capture_output=True,
        text=True,
    )
    assert error.returncode == 2 and not error.stdout
    assert "zh-Hant" in json.loads(error.stderr)["error"]


def test_korean_literals_are_data():
    """Keep UI and core messages in the catalogs, including CLI-only errors."""
    package = Path(__file__).resolve().parents[1] / "src/kerkizo"
    # Native language name, reading validation, and a multilingual input test.
    allowed = {
        "i18n.py": {"한국어"},
        "materials.py": {"[가-힣]"},
        "editor/app.py": {"ㅎ", "받침 日本語 中文 عربي é 🌏"},
    }
    for path in package.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if re.search("[ㄱ-ㆎ가-힣]", node.value):
                    assert node.value in allowed.get(
                        path.relative_to(package).as_posix(), set()
                    ), (path, node.lineno)


def test_examples_use_english_by_default():
    examples = Path(__file__).resolve().parents[1] / "examples"
    for path in examples.rglob("*"):
        if path.suffix in {".py", ".json", ".md", ".srt"}:
            assert not re.search("[ㄱ-ㆎ가-힣]", path.read_text()), path


def test_default_subtitle_language(tmp_path, monkeypatch):
    from kerkizo.editor.app import options
    from kerkizo.editor.desktop import file_options

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert options([]).lang == file_options(tmp_path / "test.srt").lang == "en"
    local.preferences("ko", 200, 100, "en")
    assert options([]).lang == file_options(tmp_path / "test.srt").lang == "ko"
    assert options(["--lang", "de"]).lang == "de"

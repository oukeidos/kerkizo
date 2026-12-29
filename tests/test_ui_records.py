import pytest

from kerkizo import i18n
from kerkizo.editor import records


@pytest.fixture(autouse=True)
def reset_language():
    initial = i18n.language
    try:
        yield
    finally:
        i18n.configure(initial)


def test_legacy_review_records():
    i18n.configure("ko")
    memo = "재검토 요청 · 再確認\n\n[이전 판정 기록]\n원문"
    assert records.request("再確認", "원문") == memo
    assert records.split_request(memo) == ("재검토 요청 · 再確認", "원문")
    for text in ("재검토 요청 · 再確認", "본문\n\n[이전 판정 기록]\n원문"):
        assert records.split_request(text) == (text, None)
    assert records.restore_title("speech") == "선택 복원 · 발화 시각"

    i18n.configure("en")
    assert records.split_request(memo) == ("Follow-up · 再確認", "원문")


@pytest.mark.parametrize("code", i18n.LANGUAGES)
def test_follow_up_in_another_language(code):
    i18n.configure(code)
    history = records.history(
        "원문", dict(decision="keep", reason="原文"), "item-2", "patch-3"
    )
    assert "원문" in history and "原文" in history
    assert "item-2" in history and "patch-3" in history
    memo = records.request("Review 한국어", history)
    for language in i18n.LANGUAGES:
        i18n.configure(language)
        body, saved = records.split_request(memo)
        assert body == i18n.tr("Follow-up · {text}").format(text="Review 한국어")
        assert saved == history
    assert records.split_request("text\n\n[Previous decision]\nnotes")[1] is None

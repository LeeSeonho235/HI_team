"""화면 글 검사 (media/screen_text.py): 도우미 [적용]과 대본 수정 화면의 화면 글 고치기가 같이 쓴다. 웹 검사(src/lib/screenText.js)와 같은 기준."""

import json
from pathlib import Path

import pytest

from media.screen_text import MAX_TITLE_CHARS, check_screen_text, text_rules
from media.templates import EXPLAINER_FIELDS

FIXTURES = Path(__file__).resolve().parents[2] / "renderer" / "fixtures"


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("ex_*.json")), ids=lambda p: p.stem)
def test_renderer_fixtures_only_over_cases_are_refused(path):
    """웹 screenText.test.js 와 같은 기준: 넘치게 만든 예시(_over_)만 거절, 나머지는 통과."""
    p = json.loads(path.read_text(encoding="utf-8"))
    fields = {k: p[k] for k in EXPLAINER_FIELDS[p["template"]] if k in p}
    c = check_screen_text(p["template"], p["title"], p["bullets"], fields, has_image=False)
    assert c.ok is ("_over_" not in path.stem), (c.code, c.issue)


def test_codes_in_order():
    ok = check_screen_text("cards", " 세 가지 특징 ", ["쉬운 사용법", "빠른 속도"], {}, has_image=False)
    assert ok.ok and ok.title == "세 가지 특징"
    assert check_screen_text("cards", "가" * (MAX_TITLE_CHARS + 1), ["가", "나"], {}, has_image=False).code == "title"
    assert check_screen_text("cards", "제목", ["가", " "], {}, has_image=False).code == "bullets"
    assert check_screen_text("cards", "제목", ["가"], {}, has_image=False).code == "shape"
    assert check_screen_text("cards", "제목", ["가" * 16, "나"], {}, has_image=False).code == "item_chars"
    assert check_screen_text("cards", "제목 <b>", ["가", "나"], {}, has_image=False).code == "unsafe_text"
    hub = check_screen_text("explain_fanout", "제목", ["가", "나"], {"hub": "가나다라마바사아자차카타파하가나다라마바사아자차카타"}, has_image=False)
    assert hub.code == "screen"


def test_marks_follow_the_edited_text():
    """강조 낱말은 고친 글에 남아 있으면 유지, 없으면 뺀다 (도우미와 같은 snap)."""
    keep = check_screen_text("explain_lines", "제목", ["캐시는 빠르게 읽어요"], {"marks": ["캐시"]}, has_image=False)
    assert keep.ok and keep.fields["marks"] == ["캐시"]
    gone = check_screen_text("explain_lines", "제목", ["메모리는 빠르게 읽어요"], {"marks": ["캐시"]}, has_image=False)
    assert gone.ok and gone.fields["marks"] == [None]


def test_text_rules():
    assert text_rules({"template": "cards", "bullets": ["a", "b", "c"]}) == {"title_chars": 40, "explainer": False, "item_chars": [15, 15, 15]}
    assert text_rules({"template": "definition", "bullets": ["a", "b"]})["item_chars"] == [15, 45]
    assert text_rules({"template": "explain_lines", "bullets": ["a"]}) == {"title_chars": 40, "explainer": True, "item_chars": []}

"""템플릿 계약 표 테스트."""

import re
from pathlib import Path

import pytest

from media import templates as t


@pytest.mark.parametrize(
    ("template", "n", "image", "ok"),
    [
        ("title_bullets", 1, False, True),
        ("title_bullets", 4, False, True),
        ("title_bullets", 0, False, False),
        ("title_bullets", 5, False, False),
        ("title_bullets", 3, True, False),
        ("image_focus", 0, True, True),
        ("image_focus", 3, True, True),
        ("image_focus", 4, True, False),
        ("image_focus", 2, False, False),
        ("steps", 1, False, False),
        ("steps", 2, False, True),
        ("cards", 4, False, True),
        ("cards", 5, False, False),
        ("section_title", 0, False, True),
        ("section_title", 1, False, False),
        ("poster", 3, False, False),
    ],
)
def test_check_shape(template, n, image, ok):
    assert (t.check_shape(template, n, image) is None) is ok


def test_expected_markers():
    assert t.expected_markers(0) == []
    assert t.expected_markers(3) == ["e1", "e2", "e3"]
    assert t.expected_markers(4) == ["e1", "e2", "e3", "e4"]
    assert t.expected_markers(2, has_image=True) == ["e1", "e2", "e3"]  # 그림 e1, 캡션 e2, e3
    assert t.expected_markers(0, has_image=True) == ["e1"]


def test_default_is_renderable_and_known():
    assert t.DEFAULT_TEMPLATE in t.TEMPLATES and t.DEFAULT_TEMPLATE in t.RENDERABLE
    assert t.RENDERABLE <= set(t.TEMPLATES)
    assert t.MAX_ITEMS == 4


# ---------------------------------------------------------------- S1: big_statement, definition, checklist 계약

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    ("template", "n", "ok"),
    [
        ("big_statement", 0, False), ("big_statement", 1, True), ("big_statement", 2, False),
        ("definition", 1, False), ("definition", 2, True), ("definition", 3, False),
        ("checklist", 1, False), ("checklist", 2, True), ("checklist", 4, True), ("checklist", 5, False),
    ],
)  # fmt: skip
def test_check_shape_new_templates(template, n, ok):
    assert (t.check_shape(template, n, False) is None) is ok
    assert t.check_shape(template, n, True) is not None  # 그림은 쓸 수 없다


def test_char_limits_per_position():
    assert [t.max_item_chars("big_statement", 0)] == [40]
    assert [t.max_item_chars("definition", i) for i in (0, 1)] == [15, 45]  # 용어, 정의
    assert [t.max_item_chars("checklist", i) for i in range(4)] == [24] * 4
    for old in ("title_bullets", "steps", "cards", "image_focus", "section_title"):
        assert [t.max_item_chars(old, i) for i in range(4)] == [15] * 4  # 기존 템플릿은 15 그대로
    assert t.max_item_chars("poster", 0) == t.DEFAULT_ITEM_CHARS == 15


def test_cue_targets_follow_renderer_rule():  # renderer/src/cueTargets.ts: 항목 순서대로 e1..eN (그림이 없는 템플릿)
    assert t.expected_markers(1) == ["e1"]  # big_statement
    assert t.expected_markers(2) == ["e1", "e2"]  # definition: e1 용어, e2 정의
    assert t.expected_markers(4) == ["e1", "e2", "e3", "e4"]  # checklist
    ts = (REPO / "renderer/src/cueTargets.ts").read_text(encoding="utf-8")
    assert "big_statement: e1 하나" in ts and "definition: e1 용어, e2 정의" in ts


def test_new_templates_do_not_change_max_items_or_default_split():
    # 2026-11-07: explain_checklist(설명형, 3~5개)는 MAX_ITEMS(PPT 입력 흐름의 씬당 상한)에 넣지 않는다. 설명형 아닌 템플릿은 그대로 4 이하
    assert t.MAX_ITEMS == 4 and all(s.max_items <= 4 for s in t.TEMPLATES.values() if not s.explainer)
    assert all(s.max_items <= 4 for s in t.TEMPLATES.values() if s.explainer and s.name != "explain_checklist")
    from pipeline.slides_to_scenes import balanced_sizes

    assert [balanced_sizes(n) for n in (1, 4, 5, 7, 9, 12)] == [[1], [4], [3, 2], [4, 3], [3, 3, 3], [4, 4, 4]]


def test_renderable_is_explicit_and_matches_renderer_layouts():
    # 2026-10-30: slide_image(원본 슬라이드 그림) 추가로 13 -> 14종. 기존 13종은 그대로다 (렌더러 협의 완료, ⑤)
    # 2026-11-06: 설명형 explain_contrast(전/후 비교) 추가로 14 -> 15종. 기존 14종은 그대로다 (조장 승인)
    # 2026-11-07: 설명형 explain_checklist(체크리스트) 추가로 15 -> 16종. 기존 15종은 그대로다 (조장 허락)
    assert t.RENDERABLE == {"title_bullets", "image_focus", "slide_image", "steps", "cards", "section_title",
                            "big_statement", "definition", "checklist",
                            "explain_lines", "explain_fanout", "explain_table", "explain_flow", "explain_callout",
                            "explain_contrast", "explain_checklist"}  # fmt: skip
    assert len(t.RENDERABLE) == 16 and t.RENDERABLE <= set(t.TEMPLATES)
    # 렌더러는 기존 9종을 Scene.tsx 의 LAYOUTS 에, 설명형 7종을 explainer/layouts.tsx 의 EXPLAINER_LAYOUTS 에 둔다 (두 표를 합쳐 비교)
    text = (REPO / "renderer/src/Scene.tsx").read_text(encoding="utf-8")
    block = text.split("const LAYOUTS", 1)[1].split("\n};", 1)[0]
    layouts = set(re.findall(r"^\s{2}(\w+): \{ render", block, re.M))
    ex_text = (REPO / "renderer/src/explainer/layouts.tsx").read_text(encoding="utf-8")
    ex_block = ex_text.split("const EXPLAINER_LAYOUTS", 1)[1].split("\n};", 1)[0]
    explainer_layouts = set(re.findall(r"^\s{2}(\w+): \{ render", ex_block, re.M))
    assert not layouts & explainer_layouts  # 같은 키가 두 표에 있으면 안 된다
    assert layouts | explainer_layouts == set(t.RENDERABLE)
    assert explainer_layouts == set(t.EXPLAINER_TEMPLATES)

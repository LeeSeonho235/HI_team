"""화면 배치 값 검사 (media/placement.py)와 렌더러 감싸개 이름이 서버 표와 같은지."""

import re
from pathlib import Path

import pytest

from media.placement import BOXES, PLACEABLE, PlacementError, check_placement, moved_boxes, placeable, scene_placement
from media.templates import TEMPLATES

RENDERER = Path(__file__).resolve().parents[2] / "renderer" / "src"
LINES = {"template": "explain_lines", "bullets": ["가", "나"]}


def test_every_template_has_a_row():
    assert set(PLACEABLE) == set(TEMPLATES)
    assert PLACEABLE["slide_image"] == ()
    assert all(set(v) <= set(BOXES) for v in PLACEABLE.values())


def test_image_focus_without_captions_has_no_body():
    assert placeable({"template": "image_focus", "bullets": ["설명"]}) == ("title", "image", "body")
    assert placeable({"template": "image_focus", "bullets": []}) == ("title", "image")


@pytest.mark.parametrize(("value", "want"), [
    ({}, None),
    ({"title": {"dx": 0, "dy": 0, "s": 1}}, None),  # 모두 기본값이면 키를 쓰지 않는다
    ({"title": {}}, None),
    ({"body": {"dx": 10}}, {"body": {"dx": 10, "dy": 0, "s": 1}}),
    ({"body": {"s": 0.4}}, {"body": {"dx": 0, "dy": 0, "s": 0.4}}),
    ({"body": {"s": 1.6}}, {"body": {"dx": 0, "dy": 0, "s": 1.6}}),
    ({"body": {"s": 0.8549}}, {"body": {"dx": 0, "dy": 0, "s": 0.85}}),  # 소수 둘째 자리
    ({"body": {"dx": -1920, "dy": 1080}}, {"body": {"dx": -1920, "dy": 1080, "s": 1}}),
    ({"body": {"dy": 5}, "title": {"dx": 5}}, {"title": {"dx": 5, "dy": 0, "s": 1}, "body": {"dx": 0, "dy": 5, "s": 1}}),  # 상자 순서 고정
])  # fmt: skip
def test_check_placement_normalizes(value, want):
    assert check_placement(value, LINES) == want


@pytest.mark.parametrize("value", [
    [], "x", None,
    {"image": {"dx": 1}},  # 사진 없는 템플릿
    {"subtitle": {"dx": 1}},  # 자막은 자막 버튼에서
    {"title": {"dx": 1, "x": 2}},
    {"title": {"s": 0.39}}, {"title": {"s": 1.61}}, {"title": {"s": "1"}}, {"title": {"s": True}}, {"title": {"s": float("nan")}},
    {"title": {"dx": 1.5}}, {"title": {"dx": "10"}}, {"title": {"dx": True}}, {"title": {"dx": 1921}}, {"title": {"dy": -1081}},
    {"title": 3},
])  # fmt: skip
def test_check_placement_refuses(value):
    with pytest.raises(PlacementError) as e:
        check_placement(value, LINES)
    assert e.value.code == "bad_placement"


def test_slide_image_cannot_move():
    with pytest.raises(PlacementError):
        check_placement({"image": {"dx": 1}}, {"template": "slide_image", "bullets": []})


def test_scene_placement_and_moved_boxes():
    assert scene_placement({"template": "explain_lines"}) is None
    saved = {"title": {"dx": 1, "dy": 0, "s": 1}}
    assert scene_placement({**LINES, "placement": saved}) == saved
    assert moved_boxes(None, saved) == 1
    assert moved_boxes(saved, {**saved, "body": {"dx": 0, "dy": 1, "s": 1}}) == 1
    assert moved_boxes(saved, None) == 1 and moved_boxes(None, None) == 0


def test_renderer_wraps_the_same_boxes():
    """렌더러 <Placed id=...> 의 이름과 범위가 서버 표와 같다 (템플릿 파일에서 직접 센다)."""
    src = (RENDERER / "placement.tsx").read_text(encoding="utf-8")
    assert re.search(r'PlaceId = "title" \| "body" \| "image"', src)
    assert "PLACE_SCALE_MIN = 0.4" in src and "PLACE_SCALE_MAX = 1.6" in src
    files = {
        "title_bullets": "layouts/TitleBulletsV2.tsx", "image_focus": "layouts/ImageFocus.tsx", "steps": "layouts/Steps.tsx",
        "cards": "layouts/Cards.tsx", "section_title": "layouts/SectionTitle.tsx", "big_statement": "layouts/BigStatement.tsx",
        "definition": "layouts/Definition.tsx", "checklist": "layouts/Checklist.tsx", "slide_image": "layouts/SlideImage.tsx",
        "explain_lines": "explainer/ExplainLines.tsx", "explain_fanout": "explainer/ExplainFanout.tsx", "explain_table": "explainer/ExplainTable.tsx",
        "explain_flow": "explainer/ExplainFlow.tsx", "explain_callout": "explainer/ExplainCallout.tsx",
        "explain_contrast": "explainer/ExplainContrast.tsx", "explain_checklist": "explainer/ExplainChecklist.tsx",
    }  # fmt: skip
    assert set(files) == set(PLACEABLE)
    for template, path in files.items():
        text = (RENDERER / path).read_text(encoding="utf-8")
        ids = set(re.findall(r'<Placed id="(\w+)"', text))
        if "<ExTitle" in text and "placement={placement}" in text:
            ids.add("title")  # 설명형 공용 제목 (explainer/common.tsx 가 감싼다)
        assert ids == set(PLACEABLE[template]), template

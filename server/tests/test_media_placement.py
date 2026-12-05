"""화면 배치 값 검사 (media/placement.py)와 렌더러 감싸개 이름이 서버 표와 같은지."""

import re
from pathlib import Path

import pytest

from media.placement import (
    BOXES,
    PLACEABLE,
    PlacementError,
    check_placement,
    moved_boxes,
    placeable,
    PLACEABLE_V4,
    is_v4,
    scene_placement,
)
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


def test_v4_explainer_and_cover_are_placeable():
    """배치 버전 4 설명형·표지도 화면 배치를 쓴다: 머리 = title, 본문 덩어리 = body (강조 카드는 body 하나, 표지는 title 하나)."""
    move = {"title": {"dx": 40, "dy": -20, "s": 0.9}}
    lines = {"template": "explain_lines", "layout_version": 4, "bullets": ["가"]}
    assert is_v4(lines) and placeable(lines) == ("title", "body")
    assert check_placement(move, lines) == move
    cover = {"template": "section_title", "layout_version": 4, "bullets": []}
    assert placeable(cover) == ("title",)
    callout = {"template": "explain_callout", "layout_version": 4, "bullets": ["가"]}
    assert placeable(callout) == PLACEABLE_V4["explain_callout"] == ("body",)
    with pytest.raises(PlacementError):
        check_placement(move, callout)  # 지금 보내는 값은 표 밖 상자를 거절한다
    v3 = {"template": "explain_callout", "layout_version": 3, "bullets": ["가"]}
    assert not is_v4(v3) and placeable(v3) == PLACEABLE["explain_callout"]
    img = {"template": "image_focus", "layout_version": 4, "bullets": ["가"]}
    assert not is_v4(img) and placeable(img) == PLACEABLE["image_focus"]


def test_v4_saved_value_outside_boxes_is_dropped():
    """v4 화면 배치 준비 중이던 때 저장된 값(그때는 그리지 않았다)에 지금 없는 상자가 있어도 다시 만들기를 막지 않는다."""
    body = {"dx": 0, "dy": 30, "s": 1}
    callout = {"template": "explain_callout", "layout_version": 4, "bullets": ["가"],
               "placement": {"title": {"dx": 40, "dy": 0, "s": 1}, "body": body}}  # fmt: skip
    assert scene_placement(callout) == {"body": {"dx": 0, "dy": 30, "s": 1}}
    only_title = {**callout, "placement": {"title": {"dx": 40, "dy": 0, "s": 1}}}
    assert scene_placement(only_title) is None
    v3 = {**callout, "layout_version": 3}
    assert scene_placement(v3) == {"title": {"dx": 40, "dy": 0, "s": 1}, "body": body}


def test_renderer_v4_boxes_match_server():
    """v4 렌더러가 상자를 서버 표와 같게 감싼다: 머리(V4Header)에 placement 를 넘기면 title, 본문 덩어리(V4Body)는 body."""
    v4 = RENDERER / "v4"
    common = (v4 / "common.tsx").read_text(encoding="utf-8")
    assert '<Placed id="title"' in common and '<Placed id="body"' in common and 'data-slot="title"' in common
    for f in v4.glob("*.tsx"):
        text = f.read_text(encoding="utf-8")
        if "<V4Frame" not in text:
            continue
        ids = set(re.findall(r'<Placed id="(\w+)"', text))
        if re.search(r"<V4Header [^>]*placement=\{placement\}", text):
            ids.add("title")
        if "<V4Body placement={placement}" in text:
            ids.add("body")
        if "<V4Header" in text:
            assert len(re.findall(r"<V4Header ", text)) == len(re.findall(r"<V4Header [^>]*placement=\{placement\}", text)), f.name
        want = {"Callout.tsx": {"body"}, "Cover.tsx": {"title"}}.get(f.name, {"title", "body"})
        assert ids == want, f.name

"""scenes_to_pptx 의 explain_contrast 슬라이드: 빈 화면이 없고, 제목·전후 글·라벨이 모두 글로 들어 있고, 빈 글상자가 없다."""

from pathlib import Path

import pytest
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from pipeline.scenes_to_pptx import BUILDERS, CONTRAST_BOX_H, build_pptx

PX = 6350
SCENES = [
    {"template": "explain_contrast", "title": "비밀번호 보관", "theme": "navy",
     "bullets": ["모니터에 비밀번호 메모를 붙여 둔다", "회사 비밀번호 관리 도구에 저장한다"]},
    {"template": "explain_contrast", "title": "자리 비울 때", "theme": "teal",
     "bullets": ["화면을 켜 둔 채 자리를 비운다", "Windows+L로 화면을 잠그고 일어난다"],
     "labels": ["이러면 위험", "이렇게"], "icons": ["monitor", "lock"]},
    {"template": "explain_contrast", "title": "무거운 상자 들기",
     "bullets": ["허리를 굽힌 채 무거운 상자를 혼자서 한 번에 들어 올리고 그대로 몸을 비틀어 옮긴 뒤 바닥에 던지듯 내려놓는다",
                 "무릎을 굽혀 앉은 뒤 상자를 몸에 바짝 붙이고 허리를 곧게 편 채로 다리 힘으로 천천히 일어서며 들어 올린다"],
     "labels": ["허리 굽혀 한 번에 번쩍 드는 방법", "무릎을 굽혀 몸에 붙여서 드는 법"], "icons": ["x", "circle-check"]},
]  # fmt: skip
OTHER = {"template": "explain_lines", "title": "다른 장면", "bullets": ["API는 프로그램끼리 주고받는 창구예요"], "theme": "navy"}


def texts(slide) -> list[str]:
    return [sh.text_frame.text for sh in slide.shapes if sh.has_text_frame and sh.text_frame.text.strip()]


def is_title_bar(sh) -> bool:  # 모든 설명형 슬라이드의 제목 위 80x8 포인트 막대 (글 없는 장식)
    return sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and round(sh.width / PX) == 80 and round(sh.height / PX) == 8


@pytest.fixture(scope="module")
def deck(tmp_path_factory) -> tuple[dict, Presentation, Path]:
    out = tmp_path_factory.mktemp("pptx") / "deck.pptx"
    res = build_pptx([OTHER, *SCENES], out)
    return res, Presentation(out), out


def test_builder_registered():
    assert "explain_contrast" in BUILDERS


def test_every_contrast_slide_has_title_all_texts_and_no_empty_text_box(deck):
    res, prs, _ = deck
    assert res["slides"] == 4 and res["templates"] == {"explain_contrast": 3, "explain_lines": 1} and res["unfit"] == 0
    for sc, slide in zip(SCENES, list(prs.slides)[1:], strict=True):
        got = texts(slide)
        labels = sc.get("labels") or ["잘못된 예", "올바른 예"]
        assert got[0] == sc["title"]
        for want in [*sc["bullets"], *labels]:
            assert want in got, (sc["title"], want)
        for sh in slide.shapes:
            if sh.shape_type == MSO_SHAPE_TYPE.TEXT_BOX:
                assert sh.text_frame.text.strip(), (sc["title"], sh.name)  # 빈 글상자 없음
            elif sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and not is_title_bar(sh):
                assert sh.text_frame.text.strip(), (sc["title"], sh.name)  # 전/후 상자는 글을 품는다
        icons = [sh.name for sh in slide.shapes if sh.name.startswith("Icon ")]
        assert icons == [f"Icon {n}" for n in sc.get("icons") or ["x", "circle-check"]]  # 없으면 기본 아이콘


def test_box_backgrounds_and_arrow(deck):
    _, prs, _ = deck
    slide = list(prs.slides)[1]  # navy
    boxes = [sh for sh in slide.shapes if sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and not is_title_bar(sh)]
    assert [str(sh.fill.fore_color.rgb) for sh in boxes] == ["F3F4F6", "EDEFF6"]  # 왼쪽 옅은 회색, 오른쪽 navy 8%
    arrow = next(sh for sh in slide.shapes if sh.shape_type == MSO_SHAPE_TYPE.LINE)
    assert round(arrow.line.width / PX) == 6 and round(arrow.begin_x / PX) == 924 and round(arrow.end_x / PX) == 996  # 1008 - 12


def test_boxes_stay_above_subtitle_band(deck):
    _, prs, _ = deck
    assert CONTRAST_BOX_H == 332
    for slide in list(prs.slides)[1:]:
        bottom = max(round((sh.top + sh.height) / PX) for sh in slide.shapes)
        assert bottom == 794 and bottom <= 898


def test_same_input_same_bytes(deck, tmp_path):
    _, _, first = deck
    again = tmp_path / "again.pptx"
    build_pptx([OTHER, *SCENES], again)
    assert again.read_bytes() == first.read_bytes()

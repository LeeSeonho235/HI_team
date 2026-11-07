"""scenes_to_pptx 의 explain_checklist 슬라이드: 제목과 모든 항목이 글상자로 들어 있고, 빈 글상자가 없고, 항목마다 체크 아이콘이 있다."""

from pathlib import Path

import pytest
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from pipeline.scenes_to_pptx import BUILDERS, build_pptx

PX = 6350
SCENES = [
    {"template": "explain_checklist", "title": "회의 준비 점검", "theme": "navy",
     "bullets": ["안건을 정리했는지 확인한다", "자료를 미리 공유했는지 확인한다", "회의실을 예약했는지 확인한다", "참석자에게 시간을 알렸는지 확인한다"]},
    {"template": "explain_checklist", "title": "보고서 제출 전 점검", "theme": "teal",
     "bullets": ["맞춤법을 점검한다", "숫자가 맞는지 점검한다", "출처를 적었는지 점검한다"]},
    {"template": "explain_checklist", "title": "제출 전 마지막 점검",
     "bullets": ["제출 기한과 제출 방법을 담당자에게 다시 확인했는지 한 번 더 살펴보고 메모해 둔다",
                 "표와 그래프의 숫자가 본문의 숫자와 같은지 하나씩 대조해 보고 틀린 곳은 바로 고친다",
                 "맞춤법과 띄어쓰기를 끝까지 점검한다", "인용한 자료의 출처를 적었는지 확인한다", "파일 이름을 규칙대로 바꾼다"]},
]  # fmt: skip
OTHER = {"template": "explain_lines", "title": "다른 장면", "bullets": ["API는 프로그램끼리 주고받는 창구예요"], "theme": "navy"}


def texts(slide) -> list[str]:
    return [sh.text_frame.text for sh in slide.shapes if sh.has_text_frame and sh.text_frame.text.strip()]


@pytest.fixture(scope="module")
def deck(tmp_path_factory) -> tuple[dict, Presentation, Path]:
    out = tmp_path_factory.mktemp("pptx") / "deck.pptx"
    res = build_pptx([OTHER, *SCENES], out)
    return res, Presentation(out), out


def test_builder_registered():
    assert "explain_checklist" in BUILDERS


def test_every_checklist_slide_has_title_and_all_items_as_text_boxes(deck):
    res, prs, _ = deck
    assert res["slides"] == 4 and res["templates"] == {"explain_checklist": 3, "explain_lines": 1} and res["unfit"] == 0
    for sc, slide in zip(SCENES, list(prs.slides)[1:], strict=True):
        got = texts(slide)
        assert got[0] == sc["title"] and got[1:] == sc["bullets"], sc["title"]  # 제목, 항목이 위에서 아래 순서로 모두 글상자
        boxes = [sh for sh in slide.shapes if sh.shape_type == MSO_SHAPE_TYPE.TEXT_BOX]
        assert len(boxes) == 1 + len(sc["bullets"])
        for sh in boxes:
            assert sh.text_frame.text.strip(), (sc["title"], sh.name)  # 빈 글상자 없음
        icons = [sh for sh in slide.shapes if sh.name.startswith("Icon ")]
        assert [sh.name for sh in icons] == ["Icon circle-check"] * len(sc["bullets"])  # 항목마다 체크 아이콘
        tops = [round(sh.top / PX) for sh in boxes[1:]]
        assert tops == sorted(tops)  # 위에서 아래로


def test_items_stay_inside_safe_area(deck):
    _, prs, _ = deck
    for slide in list(prs.slides)[1:]:
        bottom = max(round((sh.top + sh.height) / PX) for sh in slide.shapes)
        assert bottom <= 898  # 자막 띠 윗변 914 안쪽 (내용 한도)


def test_same_input_same_bytes(deck, tmp_path):
    _, _, first = deck
    again = tmp_path / "again.pptx"
    build_pptx([OTHER, *SCENES], again)
    assert again.read_bytes() == first.read_bytes()

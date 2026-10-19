"""pptx_parse 의 글머리 종류(bullet_kind): 합성 PPTX 로 buAutoNum 을 직접 만들어 확인한다 (샘플 PPT 에는 자동 번호가 없다)."""

import pytest
from lxml import etree
from pptx import Presentation
from pptx.util import Inches

from media.pptx_parse import parse_pptx

A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def _set_bullet(para, tag: str | None, **attrs) -> None:
    ppr = para._p.get_or_add_pPr()
    for old in list(ppr):
        ppr.remove(old)
    if tag is not None:
        el = etree.SubElement(ppr, f"{{{A}}}{tag}")
        for k, v in attrs.items():
            el.set(k, v)


@pytest.fixture()
def deck(tmp_path):
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    box = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(6), Inches(4))
    tf = box.text_frame
    kinds = [("buAutoNum", {"type": "arabicPeriod"}), ("buChar", {"char": "•"}), ("buBlip", {}), (None, {}), ("buNone", {})]
    for i, (tag, attrs) in enumerate(kinds):
        para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        para.text = f"항목 {i}"
        _set_bullet(para, tag, **attrs)
    path = tmp_path / "synthetic.pptx"
    prs.save(str(path))
    return parse_pptx(path).data


def _paras(deck):
    return deck["slides"][0]["elements"][0]["paragraphs"]


def test_bullet_kind_per_paragraph(deck):
    assert [p["bullet_kind"] for p in _paras(deck)] == ["autonum", "char", "blip", None, None]


def test_bullet_bool_is_unchanged_and_consistent(deck):
    # 기존 키 bullet 은 종류와 상관없이 "글머리가 있는가"다 (buNone 과 pPr 없음은 False)
    assert [p["bullet"] for p in _paras(deck)] == [True, True, True, False, False]
    assert all(p["bullet"] == (p["bullet_kind"] is not None) for p in _paras(deck))


def test_existing_keys_and_stats_are_unchanged(deck):
    p = _paras(deck)[0]
    assert set(p) == {"text", "level", "bullet", "bullet_kind", "font_pt"}  # 기존 4개 + bullet_kind 하나만 추가
    assert deck["slides"][0]["stats"]["bullet_count"] == 3  # 통계는 종류를 구분하지 않는다

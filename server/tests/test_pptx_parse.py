from pathlib import Path

import pytest

from media.pptx_parse import parse_pptx

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
GOOD = SAMPLES / "good_deck.pptx"
BAD = SAMPLES / "bad_deck.pptx"

pytestmark = pytest.mark.skipif(not (GOOD.exists() and BAD.exists()), reason="samples/ missing")


@pytest.fixture(scope="module")
def good():
    return parse_pptx(GOOD)


@pytest.fixture(scope="module")
def bad():
    return parse_pptx(BAD)


def slide(deck, n):
    return deck.data["slides"][n - 1]


def of_type(sl, t):
    return [e for e in sl["elements"] if e["type"] == t]


def test_slide_counts(good, bad):
    assert len(good.data["slides"]) == 7
    assert len(bad.data["slides"]) == 8


def test_notes_extracted_from_good_deck(good):
    assert all(s["notes"].strip() for s in good.data["slides"])


def test_bad_deck_notes_are_really_empty(bad):
    # 샘플 파일 자체에 노트 텍스트가 없다 (XML의 <a:t></a:t>)
    assert all(s["notes"] == "" for s in bad.data["slides"])


def test_bad_slide3_many_small_bullets(bad):
    st = slide(bad, 3)["stats"]
    assert st["min_font_pt"] == 12
    assert st["bullet_count"] == 9


def test_bad_slide4_image(bad):
    img = of_type(slide(bad, 4), "image")[0]
    assert img["pixel_size"] == [60, 40]
    assert img["display_size_emu"] == [6858000, 4572000]
    assert bad.media[img["path"]][:8] == b"\x89PNG\r\n\x1a\n"


def test_bad_slide6_table(bad):
    t = of_type(slide(bad, 6), "table")[0]
    assert (t["n_rows"], t["n_cols"]) == (6, 3)  # 헤더 1행 + 데이터 5행
    assert t["rows"][0] == ["항목", "TCP", "UDP"]
    assert t["min_font_pt"] < 16


def test_good_slide5_table(good):
    t = of_type(slide(good, 5), "table")[0]
    assert (t["n_rows"], t["n_cols"]) == (5, 3)
    assert t["rows"][0] == ["구분", "TCP", "UDP"]


def test_good_slide6_image(good):
    assert len(of_type(slide(good, 6), "image")) == 1


def test_bad_slide7_title_only(bad):
    els = slide(bad, 7)["elements"]
    assert len(els) == 1
    assert els[0]["type"] == "text" and els[0]["text"] == "실제 사례"


def test_text_is_preserved_verbatim(bad):
    first = of_type(slide(bad, 2), "text")[0]
    assert first["text"] == "OSI 7계층이란?"


def test_ids_unique_and_boxes_in_canvas(good, bad):
    for deck in (good, bad):
        ids = [e["id"] for s in deck.data["slides"] for e in s["elements"]]
        assert len(ids) == len(set(ids))
        for s in deck.data["slides"]:
            for e in s["elements"]:
                assert e["box"] is not None
                x, y, w, h = e["box"]
                assert 0 <= x and 0 <= y and x + w <= 1920 + 1 and y + h <= 1080 + 1


def test_deterministic():
    assert parse_pptx(BAD).data == parse_pptx(BAD).data


def test_soft_line_breaks_are_kept_as_newlines(tmp_path):
    """문단 안 줄바꿈(Shift+Enter, a:br)은 "\\n" 으로 남는다. 예전에는 빠져서 두 줄이 띄어쓰기 없이 붙었다 (2026-11-26)."""
    from pptx import Presentation

    from media.source_parse import pptx_sections
    from pipeline.slides_to_scenes import norm

    p = Presentation()
    s = p.slides.add_slide(p.slide_layouts[1])
    s.shapes.title.text_frame.paragraphs[0].text = "디지털 전환의\v핵심 전략"
    s.placeholders[1].text_frame.paragraphs[0].text = "- 가\v- 나"
    path = tmp_path / "br.pptx"
    p.save(path)
    data = parse_pptx(path).data
    texts = [e for e in data["slides"][0]["elements"] if e["type"] == "text"]
    assert [e["paragraphs"][0]["text"] for e in texts] == ["디지털 전환의\n핵심 전략", "- 가\n- 나"]
    assert norm(texts[0]["paragraphs"][0]["text"]) == "디지털 전환의 핵심 전략"
    assert pptx_sections(data)[0].heading == "디지털 전환의 핵심 전략"  # 문서 흐름 섹션 제목에는 줄바꿈이 없다


def _png() -> bytes:
    import io

    from PIL import Image

    b = io.BytesIO()
    Image.new("RGB", (40, 30), "red").save(b, "PNG")
    return b.getvalue()


def test_picture_in_a_placeholder_is_an_image(tmp_path):
    """그림 틀(개체 틀)에 넣은 사진은 shape_type 이 PLACEHOLDER 라 예전에는 빠졌다 (2026-11-26)."""
    import io

    from pptx import Presentation

    p = Presentation()
    s = p.slides.add_slide(p.slide_layouts[8])  # 기본 템플릿 "Picture with Caption"
    for ph in s.placeholders:
        if ph.placeholder_format.type.name == "PICTURE":
            ph.insert_picture(io.BytesIO(_png()))
    path = tmp_path / "ph.pptx"
    p.save(path)
    deck = parse_pptx(path)
    (img,) = of_type(deck.data["slides"][0], "image")
    assert img["path"] in deck.media and img["pixel_size"] == [40, 30] and img["box"] is not None
    assert deck.data["slides"][0]["stats"]["image_count"] == 1


def _rewrite(src, dst, fn):
    import zipfile

    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zo:
        for i in zi.infolist():
            zo.writestr(i.filename, fn(i.filename, zi.read(i.filename)))


def test_unusual_decks_are_read_instead_of_failing(tmp_path):
    """다른 도구로 만든 PPT 등에서 생기는 세 경우가 예전에는 작업 전체를 unexpected_error 로 실패시켰다 (2026-11-26).
    연결된 그림(파일에 연결) → 못 쓰는 도형, 노트 본문 틀이 없는 노트 → 빈 노트, 슬라이드 크기(p:sldSz) 없음 → 기본 16:9."""
    import io
    import re

    from pptx import Presentation

    p = Presentation()
    s = p.slides.add_slide(p.slide_layouts[1])
    s.shapes.title.text = "A"
    s.shapes.add_picture(io.BytesIO(_png()), 0, 0)
    s.notes_slide.notes_text_frame.text = "노트"
    base = tmp_path / "base.pptx"
    p.save(base)

    def linked(n, d):
        if n == "ppt/slides/slide1.xml":
            return d.replace(b'r:embed="', b'r:link="')
        if n == "ppt/slides/_rels/slide1.xml.rels":
            return re.sub(rb'Target="\.\./media/image1\.png"', b'Target="file:///C:/x.png" TargetMode="External"', d)
        return d

    def no_notes_body(n, d):
        if n.startswith("ppt/notesSlides/notesSlide") and n.endswith(".xml"):
            return re.sub(rb'<p:sp>(?:(?!</p:sp>).)*type="body"(?:(?!</p:sp>).)*</p:sp>', b"", d, flags=re.S)
        return d

    def no_size(n, d):
        return re.sub(rb"<p:sldSz[^>]*/>", b"", d) if n == "ppt/presentation.xml" else d

    for name, fn in (("linked", linked), ("notes", no_notes_body), ("size", no_size)):
        _rewrite(base, tmp_path / f"{name}.pptx", fn)
    before = parse_pptx(base).data["slides"][0]["stats"]["empty_shape_count"]
    sl = parse_pptx(tmp_path / "linked.pptx").data["slides"][0]
    assert of_type(sl, "image") == [] and sl["stats"]["empty_shape_count"] == before + 1 and sl["notes"] == "노트"
    assert parse_pptx(tmp_path / "notes.pptx").data["slides"][0]["notes"] == ""
    size = parse_pptx(tmp_path / "size.pptx").data["slide_size"]
    assert (size["width_emu"], size["height_emu"]) == (12192000, 6858000)

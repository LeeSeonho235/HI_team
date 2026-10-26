"""media.source_parse 정리 규칙: NFC, 깨진 쪽, PDF 머리말·쪽번호, 글꼴 제목, PPTX 읽기 순서·제목·차트·SmartArt·수식."""

import copy
import shutil
import unicodedata
from pathlib import Path

import pytest
from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.opc.package import Part
from pptx.opc.packuri import PackURI
from pptx.util import Inches, Pt

from media import source_parse as sp
from media.pptx_parse import parse_pptx
from pipeline import sources as S

needs_pdftotext = pytest.mark.skipif(shutil.which("pdftotext") is None, reason="pdftotext 없음")


# ---------- NFC · 깨짐 ----------


def test_nfc_joins_jamo_but_keeps_compat_ideographs():
    jamo = unicodedata.normalize("NFD", "한글 자료")
    assert jamo != "한글 자료" and sp.nfc(jamo) == "한글 자료"
    compat = "豈 " + jamo  # CJK 호환 한자는 NFC 가 바꿔 버리므로 그대로 둔다
    assert sp.nfc(compat) == "豈 한글 자료"


def test_garbled_ratio():
    assert sp.garbled_ratio("정상 글자") == 0
    assert sp.garbled_ratio("�가") == 0.75
    assert sp.garbled_ratio("  \n") == 0


def _fake_pdf(tmp_path, monkeypatch, pages):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    monkeypatch.setattr(S, "pdf_pages", lambda path, n: (pages, len(pages)))
    monkeypatch.setattr(S, "pdf_heading_lines", lambda path, n, skip: None)
    return pdf


def test_garbled_pages_skipped_with_warning(tmp_path, monkeypatch):
    bad = "" * 10
    ok = "본문은 스캔본으로 보이지 않을 만큼 충분히 길게 씁니다. 쪽마다 같은 길이로 둡니다."
    pdf = _fake_pdf(tmp_path, monkeypatch, ["첫 쪽 " + ok, bad, bad, "넷째 쪽 " + ok])
    data = S.build_sources([pdf], root=tmp_path)
    (src,) = data["sources"]
    assert [c["loc"] for c in src["chunks"]] == [{"page": 1}, {"page": 4}]
    (w,) = data["warnings"]
    assert w["code"] == "pdf_pages_garbled" and w["detail"].endswith(": 2-3")


def test_all_garbled_is_no_text(tmp_path, monkeypatch):
    pdf = _fake_pdf(tmp_path, monkeypatch, ["" * 50, "�" * 50])
    data = S.build_sources([pdf], root=tmp_path)
    assert data["sources"] == [] and [w["code"] for w in data["warnings"]] == ["pdf_no_text"]
    assert "깨짐" in data["warnings"][0]["detail"]


# ---------- PDF 머리말·쪽번호 ----------


def _page(no: int, body: str) -> str:
    return f"강의 머리말\n\n{body}\n\n- {no + 2} -"


def test_strip_repeated_header_and_page_numbers():
    pages = [_page(i, f"{i}쪽 본문입니다.") for i in range(1, 6)]
    clean, repeated, numbered = sp.strip_repeated(pages)
    assert repeated == ["강의 머리말"] and numbered == 5
    assert clean == [f"\n{i}쪽 본문입니다.\n" for i in range(1, 6)]


def test_strip_repeated_keeps_rare_lines_and_short_docs():
    pages = [_page(1, "a"), _page(2, "b")]  # 2쪽짜리는 되풀이로 보지 않는다
    assert sp.strip_repeated(pages) == (pages, [], 0)
    pages = ["1. 소개\n본문 가", "1. 소개\n본문 나", "2. 방법\n본문 다", "2. 방법\n본문 라", "3. 정리\n본문 마"]
    assert sp.strip_repeated(pages) == (pages, [], 0)  # 단원 제목이 몇 쪽에 걸쳐 나오는 것은 남긴다


def test_strip_repeated_keeps_numbers_that_are_not_page_numbers():
    pages = [f"제목 {i}\n" + "\n".join(f"{i}쪽 본문 {k}" for k in range(5)) + "\n01" for i in range(1, 6)]
    # 모든 쪽 끝의 "01" 은 쪽 번호와 함께 늘지 않으므로 쪽번호가 아니다. 숫자뿐인 줄은 쪽번호 규칙으로만 뺀다
    assert sp.strip_repeated(pages) == (pages, [], 0)


# ---------- PDF 글꼴 제목 ----------


def test_pdf_sections_split_at_headings_and_carry_over():
    pages = ["머리 글\n\nLab 1 제목\n\n본문 가\n\nExercise 1 –\n긴 제목 끝\n본문 나", "본문 다\n\nExercise 2\n본문 라"]
    heads = [[["Lab 1 제목"], ["Exercise 1 –", "긴 제목 끝"]], [["Exercise 2"]]]
    secs = sp.pdf_sections(pages, heads)
    assert [(s.loc["page"], s.heading, s.paras[0].text.split("\n")[0]) for s in secs] == [
        (1, None, "머리 글"),
        (1, "Lab 1 제목", "Lab 1 제목"),
        (1, "Exercise 1 – 긴 제목 끝", "Exercise 1 –"),
        (2, "Exercise 1 – 긴 제목 끝", "본문 다"),  # 다음 제목 전까지 이어 쓴다
        (2, "Exercise 2", "Exercise 2"),
    ]


def test_pdf_sections_without_font_info_uses_first_short_line():
    secs = sp.pdf_sections(["짧은 제목\n본문입니다.", "이 줄은 마침표로 끝난다.\n본문"])
    assert [s.heading for s in secs] == ["짧은 제목", None]


def make_styled_pdf(path: Path, pages: list[list[tuple[str, int, bool]]]) -> Path:
    """줄마다 (글, 크기, 굵게) 를 정한 영문 PDF."""
    objs: list[bytes] = [b"", b""]
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")
    kids = []
    for lines in pages:
        y, ops = 770, []
        for text, size, bold in lines:
            y -= size  # 줄 높이만큼 내려 쓴다 (큰 글씨가 윗줄과 겹치면 pdfplumber 가 한 줄로 합친다)
            ops.append(f"BT /{'F2' if bold else 'F1'} {size} Tf 72 {y} Td ({text}) Tj ET")
            y -= 14
        stream = "\n".join(ops).encode()
        kids.append(len(objs) + 1)
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
            f"/Contents {len(objs) + 2} 0 R >>".encode()
        )
        objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objs[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>".encode()
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for no, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % no + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    path.write_bytes(bytes(out))
    return path


@needs_pdftotext
def test_bold_headings_found_in_pdf(tmp_path):
    body = "Body text that is long enough to be the main style of this page."
    pdf = make_styled_pdf(tmp_path / "lab.pdf", [
        [("Lab 5 Optimization", 12, True), (body, 12, False), ("Exercise 1 Bond stretching", 12, True), (body, 12, False)],
        [(body, 12, False), (body, 12, False), ("Exercise 2 Angle bending", 12, True), (body, 12, False)],
    ])  # fmt: skip
    data = S.build_sources([pdf], root=tmp_path)
    (src,) = data["sources"]
    assert [(c["loc"]["page"], c["heading"]) for c in src["chunks"]] == [
        (1, "Lab 5 Optimization"),
        (1, "Exercise 1 Bond stretching"),
        (2, "Exercise 1 Bond stretching"),
        (2, "Exercise 2 Angle bending"),
    ]
    assert "Exercise 1 Bond stretching" in src["chunks"][1]["text"]  # 제목 줄도 글에 남는다


@needs_pdftotext
def test_large_titles_beat_cover_only_font_and_header_removed(tmp_path):
    body = "Body sentence number {} keeps the reader informed."
    pages = [[("Course Header", 9, False), ("Huge Cover", 40, False), (body.format(0), 12, False)]]
    pages += [[("Course Header", 9, False), (f"Unit {i}", 24, False), (body.format(i), 12, False)] for i in range(1, 5)]
    data = S.build_sources([make_styled_pdf(tmp_path / "deck.pdf", pages)], root=tmp_path)
    (src,) = data["sources"]
    assert [c["heading"] for c in src["chunks"]] == ["Huge Cover", "Unit 1", "Unit 2", "Unit 3", "Unit 4"]  # 표지는 그 쪽의 큰 글씨
    assert all("Course Header" not in c["text"] for c in src["chunks"])
    assert [w["code"] for w in data["warnings"]] == ["pdf_repeated_lines_removed"]


# ---------- PPTX 읽기 순서 ----------


def _t(text, x, y, w, h):
    return {"type": "text", "text": text, "box": [x, y, w, h]}


def _order(els):
    return [e["text"] for e in sp.reading_order(els)]


def test_columns_read_top_to_bottom_with_number_labels():
    els = [
        _t("제목", 180, 200, 900, 90),
        _t("03", 1540, 450, 70, 60), _t("셋", 1450, 560, 250, 55), _t("셋 본문", 1320, 650, 330, 200),
        _t("01", 300, 450, 70, 60), _t("하나", 220, 560, 250, 55), _t("하나 본문", 100, 650, 550, 100),
        _t("02", 920, 450, 70, 60), _t("둘", 840, 560, 250, 55), _t("둘 본문", 700, 650, 550, 150),
        _t("맺음", 120, 940, 1670, 45),
    ]  # fmt: skip
    assert _order(els) == ["제목", "01", "하나", "하나 본문", "02", "둘", "둘 본문", "03", "셋", "셋 본문", "맺음"]


def test_label_and_content_rows_read_row_by_row():
    els = [
        _t("내용 가", 540, 420, 1200, 90), _t("항목 가", 180, 430, 370, 70),
        _t("내용 나", 540, 640, 1150, 90), _t("항목 나", 180, 650, 300, 70),
    ]  # fmt: skip
    assert _order(els) == ["항목 가", "내용 가", "항목 나", "내용 나"]


def test_number_label_attaches_to_item_on_its_right():
    els = [
        _t("02", 810, 735, 76, 63), _t("01", 810, 433, 76, 63),
        _t("Eleven", 970, 413, 670, 56), _t("Eleven 본문", 970, 476, 780, 147),
        _t("API", 207, 499, 260, 247), _t("Claude", 970, 719, 670, 56), _t("Claude 본문", 970, 781, 730, 147),
        _t("덧붙임", 104, 908, 673, 88),  # API 아래 같은 단
    ]  # fmt: skip
    assert _order(els) == ["API", "덧붙임", "01", "Eleven", "Eleven 본문", "02", "Claude", "Claude 본문"]


def test_unboxed_elements_keep_original_order_at_end():
    els = [{"type": "text", "text": "위치 모름", "box": None}, _t("아래", 0, 500, 100, 50), _t("위", 0, 100, 100, 50)]
    assert _order(els) == ["위", "아래", "위치 모름"]


# ---------- PPTX 제목 자리·차트·SmartArt·수식 ----------

_M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
_DGM = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

_MATH = (
    f'<mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
    f'<mc:Choice xmlns:a14="http://schemas.microsoft.com/office/drawing/2010/main" Requires="a14"><a14:m>'
    f'<m:oMathPara xmlns:m="{_M}"><m:oMath><m:r><m:t>E=m</m:t></m:r><m:sSup><m:e><m:r><m:t>c</m:t></m:r></m:e>'
    f"<m:sup><m:r><m:t>2</m:t></m:r></m:sup></m:sSup></m:oMath></m:oMathPara></a14:m></mc:Choice>"
    f'<mc:Fallback><a:r xmlns:a="{_A}"><a:t>[그림]</a:t></a:r></mc:Fallback></mc:AlternateContent>'
)

_DIAGRAM = (
    f'<dgm:dataModel xmlns:dgm="{_DGM}" xmlns:a="{_A}"><dgm:ptLst>'
    '<dgm:pt modelId="0" type="doc"><dgm:t><a:bodyPr/><a:p><a:endParaRPr/></a:p></dgm:t></dgm:pt>'
    '<dgm:pt modelId="1"><dgm:t><a:bodyPr/><a:p><a:r><a:t>입력</a:t></a:r></a:p></dgm:t></dgm:pt>'
    '<dgm:pt modelId="2" type="parTrans"><dgm:t><a:bodyPr/><a:p><a:r><a:t>연결</a:t></a:r></a:p></dgm:t></dgm:pt>'
    '<dgm:pt modelId="3"><dgm:t><a:bodyPr/><a:p><a:r><a:t>출력</a:t></a:r></a:p></dgm:t></dgm:pt>'
    "</dgm:ptLst></dgm:dataModel>"
)


def _smartart_frame(rid: str) -> str:
    return (
        f'<p:graphicFrame xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="{_A}" '
        f'xmlns:r="{_R}"><p:nvGraphicFramePr><p:cNvPr id="90" name="SmartArt 1"/><p:cNvGraphicFramePr/><p:nvPr/>'
        f'</p:nvGraphicFramePr><p:xfrm><a:off x="457200" y="3200400"/><a:ext cx="4572000" cy="1371600"/></p:xfrm>'
        f'<a:graphic><a:graphicData uri="{_DGM}"><dgm:relIds xmlns:dgm="{_DGM}" r:dm="{rid}" r:lo="" r:qs="" r:cs=""/>'
        f"</a:graphicData></a:graphic></p:graphicFrame>"
    )


@pytest.fixture(scope="module")
def rich_deck(tmp_path_factory):
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])  # 제목만 있는 레이아웃
    slide.shapes.title.text = "아래쪽 제목"
    slide.shapes.title.top = Inches(4)  # 제목 자리가 가장 위가 아니어도 제목이다
    box = slide.shapes.add_textbox(Inches(1), Inches(0.2), Inches(6), Inches(0.5))
    box.text_frame.text = "맨 위 머리글"
    eq = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(0.5))
    eq.text_frame.text = "에너지: "
    eq.text_frame.paragraphs[0].runs[0].font.size = Pt(20)
    eq.text_frame.paragraphs[0]._p.append(etree.fromstring(_MATH))

    chart_slide = prs.slides.add_slide(prs.slide_layouts[6])
    cd = CategoryChartData()
    cd.categories = ["1분기", "2분기"]
    cd.add_series("매출", (10, 12.5))
    cd.add_series("비용", (7, None))
    chart = chart_slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(1), Inches(6), Inches(4), cd).chart
    chart.has_title = True
    chart.chart_title.text_frame.text = "분기 실적"

    part = Part(PackURI("/ppt/diagrams/data1.xml"), "application/vnd.openxmlformats-officedocument.drawingml.diagramData+xml",
                chart_slide.part.package, _DIAGRAM.encode())  # fmt: skip
    rid = chart_slide.part.relate_to(part, f"{_R}/diagramData")
    chart_slide.shapes._spTree.append(etree.fromstring(_smartart_frame(rid)))
    path = tmp_path_factory.mktemp("deck") / "rich.pptx"
    prs.save(path)
    return parse_pptx(path).data


def test_placeholder_title_and_math(rich_deck):
    els = rich_deck["slides"][0]["elements"]
    title = next(e for e in els if e["text"] == "아래쪽 제목")
    assert title["placeholder"] == "TITLE"
    assert next(e for e in els if e["text"].startswith("맨 위"))["placeholder"] is None
    assert any(e["text"] == "에너지: E=mc2" for e in els)  # 수식은 m:t 를 이어 쓰고 Fallback 그림 글은 쓰지 않는다
    (sec,) = sp.pptx_sections(rich_deck)[:1]
    assert sec.heading == "아래쪽 제목"
    assert [p.text for p in sec.paras] == ["맨 위 머리글", "에너지: E=mc2", "아래쪽 제목"]


def test_chart_and_smartart(rich_deck):
    sl = rich_deck["slides"][1]
    chart = next(e for e in sl["elements"] if e["type"] == "chart")
    assert chart["title"] == "분기 실적" and chart["categories"] == ["1분기", "2분기"]
    assert chart["series"] == [{"name": "매출", "values": [10.0, 12.5]}, {"name": "비용", "values": [7.0, None]}]
    art = next(e for e in sl["elements"] if e["type"] == "smartart")
    assert art["texts"] == ["입력", "출력"]  # 연결선(parTrans) 글과 빈 점은 뺀다
    assert sl["stats"]["empty_shape_count"] == 2  # 씬 단계가 보는 값은 예전과 같다
    (sec,) = sp.pptx_sections(rich_deck)[1:]
    assert [p.text for p in sec.paras] == ["분기 실적\n항목 | 매출 | 비용\n1분기 | 10 | 7\n2분기 | 12.5 | ", "입력\n출력"]


def test_slides_without_new_fields_still_parse():
    old = {"slides": [{"index": 1, "notes": "", "elements": [_t("제목", 0, 0, 100, 50) | {"paragraphs": [{"text": "제목"}]}]}]}
    (sec,) = sp.pptx_sections(copy.deepcopy(old))
    assert sec.heading == "제목"

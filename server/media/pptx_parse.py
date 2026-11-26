"""PPTX에서 슬라이드별 글자·표·이미지·노트·글자 크기를 읽는다.

순수 파싱만 한다 (파일 쓰기·LLM 호출 없음). 원문은 가공하지 않는다.
요소 순서는 PPTX 안의 도형 순서(z-order)를 그대로 따른다.
판정(too_much_text 등)은 ANALYZE의 몫이므로 여기서는 사실만 모은다.

python-pptx 가 run 으로 보여 주지 않는 글도 읽는다:
  - 수식(OMML): 문단 안의 m:t 글을 순서대로 이어 붙인다 (위·아래 첨자는 한 줄로 펴진다).
  - 차트: 제목, 항목, 계열별 값 ("chart" 요소).
  - SmartArt: 도식 데이터 part 의 글 ("smartart" 요소).
"""

from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.shapes.picture import Picture
from pptx.util import Emu

CANVAS_W, CANVAS_H = 1920, 1080
DEFAULT_SLIDE_EMU = (12192000, 6858000)  # presentation.xml 에 슬라이드 크기(p:sldSz)가 없을 때: PowerPoint 기본 16:9
_BULLET_TAGS = ("buChar", "buAutoNum", "buBlip")
_BULLET_KINDS = {"buChar": "char", "buAutoNum": "autonum", "buBlip": "blip"}
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_DGM = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
_DGM_SKIP = ("parTrans", "sibTrans", "pres")  # 연결선·표시용 점 (글이 아님)


@dataclass
class ParsedDeck:
    data: dict
    media: dict[str, bytes] = field(default_factory=dict)  # data 안 상대경로 -> 원본 바이트


class _Transform:
    """그룹 도형의 자식 좌표를 슬라이드 좌표(EMU)로 옮기는 아핀 변환."""

    def __init__(self, sx=1.0, sy=1.0, ox=0.0, oy=0.0):
        self.sx, self.sy, self.ox, self.oy = sx, sy, ox, oy

    def apply(self, left, top, width, height):
        return (
            self.ox + left * self.sx,
            self.oy + top * self.sy,
            width * self.sx,
            height * self.sy,
        )

    def child(self, group) -> "_Transform":
        xfrm = group._element.grpSpPr.xfrm
        if xfrm is None or not xfrm.chExt.cx or not xfrm.chExt.cy:
            return self
        sx, sy = xfrm.ext.cx / xfrm.chExt.cx, xfrm.ext.cy / xfrm.chExt.cy
        gx, gy, _, _ = self.apply(xfrm.off.x, xfrm.off.y, 0, 0)
        return _Transform(
            self.sx * sx,
            self.sy * sy,
            gx - xfrm.chOff.x * self.sx * sx,
            gy - xfrm.chOff.y * self.sy * sy,
        )


def _bbox_px(box, slide_w, slide_h) -> list[int]:
    x, y, w, h = box
    return [
        round(x * CANVAS_W / slide_w),
        round(y * CANVAS_H / slide_h),
        round(w * CANVAS_W / slide_w),
        round(h * CANVAS_H / slide_h),
    ]


def _pt(size) -> float | None:
    return round(Emu(size).pt, 2) if size is not None else None


def _para_font_pt(para) -> float | None:
    """run에 명시된 크기 중 가장 작은 값. 없으면 문단 기본값. 그래도 없으면 None (추정하지 않는다)."""
    sizes = [r.font.size for r in para.runs if r.font.size is not None and r.text.strip()]
    if sizes:
        return _pt(min(sizes))
    return _pt(para.font.size) if para.font.size is not None else None


def _bullet_kind(para) -> str | None:
    """글머리 종류: "char" | "autonum"(자동 번호) | "blip"(그림 글머리) | None(글머리 없음)."""
    ppr = para._p.pPr
    if ppr is None:
        return None
    for tag in _BULLET_TAGS:
        if ppr.find(f"{{*}}{tag}") is not None:
            return _BULLET_KINDS[tag]
    return None


def _min(values):
    vals = [v for v in values if v is not None]
    return min(vals) if vals else None


def _para_text(para) -> str:
    """run 글을 잇는다. 수식이 있는 문단은 run 과 수식(m:t)을 문단 안 순서대로 잇는다.
    문단 안 줄바꿈(Shift+Enter, a:br)은 "\\n" 으로 남긴다: 예전에는 빠져서 "디지털 전환의↵핵심 전략"이 "디지털 전환의핵심 전략"으로 붙었다.
    받는 쪽은 줄을 빈칸으로 잇거나(norm) 손 글머리 줄마다 나눈다 (slides_to_scenes._body_paragraphs) (2026-11-26)"""
    p = para._p
    has_math = next(p.iter(f"{{{_M}}}t"), None) is not None
    parts = []
    for child in p:
        if child.tag == f"{{{_A}}}r":
            parts.append("".join(t.text or "" for t in child.iter(f"{{{_A}}}t")))
        elif child.tag == f"{{{_A}}}br":
            parts.append("\n")
        elif has_math:  # mc:AlternateContent / a14:m 안의 수식. Fallback 쪽의 a:t(대개 그림)는 쓰지 않는다
            parts.append("".join(t.text or "" for t in child.iter(f"{{{_M}}}t")))
    return "".join(parts)


def _placeholder(shape) -> str | None:
    """제목 자리 등 placeholder 종류 이름 (TITLE, CENTER_TITLE, BODY ...). placeholder 가 아니면 None."""
    if not shape.is_placeholder:
        return None
    try:
        return shape.placeholder_format.type.name
    except (AttributeError, ValueError):
        return None


def _text_element(shape, box):
    paragraphs = []
    for para in shape.text_frame.paragraphs:
        text = _para_text(para)
        if not text.strip():
            continue
        kind = _bullet_kind(para)
        paragraphs.append(
            {
                "text": text,
                "level": para.level,
                "bullet": kind is not None,
                "bullet_kind": kind,
                "font_pt": _para_font_pt(para),
            }
        )
    if not paragraphs:
        return None
    return {
        "type": "text",
        "name": shape.name,
        "box": box,
        "paragraphs": paragraphs,
        "text": "\n".join(p["text"] for p in paragraphs),
        "min_font_pt": _min(p["font_pt"] for p in paragraphs),
        "placeholder": _placeholder(shape),
    }


def _table_element(shape, box):
    table = shape.table
    rows, sizes = [], []
    for row in table.rows:
        cells = []
        for cell in row.cells:
            cells.append(cell.text)
            for para in cell.text_frame.paragraphs:
                if para.text.strip():
                    sizes.append(_para_font_pt(para))
        rows.append(cells)
    return {
        "type": "table",
        "name": shape.name,
        "box": box,
        "n_rows": len(rows),
        "n_cols": len(table.columns),
        "first_row_is_header": bool(table.first_row),
        "rows": rows,
        "min_font_pt": _min(sizes),
    }


def _chart_element(shape, box):
    chart = shape.chart
    title = chart.chart_title.text_frame.text if chart.has_title and chart.chart_title.has_text_frame else ""
    plots = list(chart.plots)
    categories = [str(c) for c in plots[0].categories] if plots else []
    series = [{"name": s.name, "values": list(s.values)} for plot in plots for s in plot.series]
    if not title.strip() and not series:
        return None
    return {"type": "chart", "name": shape.name, "box": box, "title": title, "categories": categories, "series": series}


def _smartart_element(shape, box, slide):
    """graphicFrame 의 dgm:relIds r:dm 이 가리키는 도식 데이터 part 에서 점(node)마다 글을 읽는다."""
    rel = shape._element.find(f".//{{{_DGM}}}relIds")
    rid = rel.get(f"{{{_R}}}dm") if rel is not None else None
    if not rid:
        return None
    root = etree.fromstring(slide.part.related_part(rid).blob)
    texts = []
    for pt in root.iter(f"{{{_DGM}}}pt"):
        if pt.get("type") in _DGM_SKIP:
            continue
        body = pt.find(f"{{{_DGM}}}t")
        if body is None:
            continue
        for p in body.iter(f"{{{_A}}}p"):
            line = "".join(t.text or "" for t in p.iter(f"{{{_A}}}t"))
            if line.strip():
                texts.append(line)
    if not texts:
        return None
    return {"type": "smartart", "name": shape.name, "box": box, "texts": texts}


def _image_element(shape, box, slide_no, img_no, media):
    """그림 요소. 그림 파일이 PPT 안에 없으면(삽입 → "파일에 연결") None: 못 쓰는 도형으로 센다."""
    try:
        image = shape.image
    except (ValueError, KeyError):  # python-pptx: "no embedded image" (연결된 그림) / 깨진 관계
        return None
    rel = f"media/slide{slide_no:02d}_img{img_no}.{image.ext}"
    media[rel] = image.blob
    return {
        "type": "image",
        "name": shape.name,
        "box": box,
        "path": rel,
        "pixel_size": list(image.size),
        "display_size_emu": [int(shape.width), int(shape.height)],
    }


def _walk(shapes, tf, slide_w, slide_h, slide_no, media, out, counters, slide):
    for shape in shapes:
        st = shape.shape_type
        if st == MSO_SHAPE_TYPE.GROUP:
            _walk(shape.shapes, tf.child(shape), slide_w, slide_h, slide_no, media, out, counters, slide)
            continue
        if shape.left is None:  # 위치 정보가 없는 도형(상속 placeholder)은 좌표를 알 수 없다
            box = None
        else:
            box = _bbox_px(tf.apply(shape.left, shape.top, shape.width, shape.height), slide_w, slide_h)

        el = None
        # 그림: 그림 틀(개체 틀)에 넣은 사진(PlaceholderPicture)은 shape_type 이 PLACEHOLDER 라 isinstance 로 본다 (예전에는 빠졌다)
        if st == MSO_SHAPE_TYPE.PICTURE or isinstance(shape, Picture):
            el = _image_element(shape, box, slide_no, counters["img"] + 1, media)
            if el is not None:
                counters["img"] += 1
        elif getattr(shape, "has_table", False) and shape.has_table:
            el = _table_element(shape, box)
        elif getattr(shape, "has_chart", False) and shape.has_chart:
            el = _chart_element(shape, box)
        elif shape._element.find(f".//{{{_DGM}}}relIds") is not None:
            el = _smartart_element(shape, box, slide)
        elif shape.has_text_frame:
            el = _text_element(shape, box)
        if el is None or el["type"] in ("chart", "smartart"):  # 차트·SmartArt 는 씬에 못 쓰는 도형으로 센다 (예전 값 유지)
            counters["empty_shapes"] += 1
        if el is None:
            continue
        counters["n"] += 1
        out.append({"id": f"s{slide_no}_e{counters['n']}", **el})


def _stats(elements, empty_shapes) -> dict:
    texts = [e for e in elements if e["type"] == "text"]
    tables = [e for e in elements if e["type"] == "table"]
    chars = sum(len(e["text"].replace("\n", "")) for e in texts)
    chars += sum(len(c) for t in tables for row in t["rows"] for c in row)
    return {
        "char_count": chars,
        "paragraph_count": sum(len(e["paragraphs"]) for e in texts),
        "bullet_count": sum(p["bullet"] for e in texts for p in e["paragraphs"]),
        "min_font_pt": _min(e["min_font_pt"] for e in texts + tables),
        "table_count": len(tables),
        "image_count": sum(e["type"] == "image" for e in elements),
        "empty_shape_count": empty_shapes,
    }


def parse_pptx(path: str | Path) -> ParsedDeck:
    path = Path(path)
    prs = Presentation(str(path))
    w, h = prs.slide_width, prs.slide_height
    slide_w, slide_h = (int(w), int(h)) if w and h else DEFAULT_SLIDE_EMU
    media: dict[str, bytes] = {}
    slides = []
    for no, slide in enumerate(prs.slides, start=1):
        elements: list[dict] = []
        counters = {"n": 0, "img": 0, "empty_shapes": 0}
        _walk(slide.shapes, _Transform(), slide_w, slide_h, no, media, elements, counters, slide)
        notes_tf = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None  # 노트 본문 틀이 없는 노트(다른 도구로 만든 PPT)는 None
        notes = notes_tf.text if notes_tf is not None else ""
        entry = {
            "index": no,
            "notes": notes,
            "elements": elements,
            "stats": _stats(elements, counters["empty_shapes"]),
        }
        if slide._element.get("show") == "0":  # 숨긴 슬라이드 (슬라이드쇼에서 안 보임). 숨기지 않은 슬라이드는 키가 없다
            entry["hidden"] = True
        slides.append(entry)
    data = {
        "source": path.name,
        "slide_size": {"width_emu": slide_w, "height_emu": slide_h, "canvas": [CANVAS_W, CANVAS_H]},
        "slides": slides,
    }
    return ParsedDeck(data=data, media=media)

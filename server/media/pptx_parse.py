"""PPTX에서 슬라이드별 글자·표·이미지·노트·글자 크기를 읽는다.

순수 파싱만 한다 (파일 쓰기·LLM 호출 없음). 원문은 가공하지 않는다.
요소 순서는 PPTX 안의 도형 순서(z-order)를 그대로 따른다.
판정(too_much_text 등)은 ANALYZE의 몫이므로 여기서는 사실만 모은다.
"""

from dataclasses import dataclass, field
from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.util import Emu

CANVAS_W, CANVAS_H = 1920, 1080
_BULLET_TAGS = ("buChar", "buAutoNum", "buBlip")
_BULLET_KINDS = {"buChar": "char", "buAutoNum": "autonum", "buBlip": "blip"}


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


def _text_element(shape, box):
    paragraphs = []
    for para in shape.text_frame.paragraphs:
        text = "".join(r.text for r in para.runs)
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


def _image_element(shape, box, slide_no, img_no, media):
    image = shape.image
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


def _walk(shapes, tf, slide_w, slide_h, slide_no, media, out, counters):
    for shape in shapes:
        st = shape.shape_type
        if st == MSO_SHAPE_TYPE.GROUP:
            _walk(shape.shapes, tf.child(shape), slide_w, slide_h, slide_no, media, out, counters)
            continue
        if shape.left is None:  # 위치 정보가 없는 도형(상속 placeholder)은 좌표를 알 수 없다
            box = None
        else:
            box = _bbox_px(tf.apply(shape.left, shape.top, shape.width, shape.height), slide_w, slide_h)

        el = None
        if st == MSO_SHAPE_TYPE.PICTURE:
            counters["img"] += 1
            el = _image_element(shape, box, slide_no, counters["img"], media)
        elif getattr(shape, "has_table", False) and shape.has_table:
            el = _table_element(shape, box)
        elif shape.has_text_frame:
            el = _text_element(shape, box)
        if el is None:
            counters["empty_shapes"] += 1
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
    slide_w, slide_h = int(prs.slide_width), int(prs.slide_height)
    media: dict[str, bytes] = {}
    slides = []
    for no, slide in enumerate(prs.slides, start=1):
        elements: list[dict] = []
        counters = {"n": 0, "img": 0, "empty_shapes": 0}
        _walk(slide.shapes, _Transform(), slide_w, slide_h, no, media, elements, counters)
        notes = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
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

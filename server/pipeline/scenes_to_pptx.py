"""설명형 장면 -> PPTX: python -m pipeline.scenes_to_pptx <폴더|scenes.json> --out <파일.pptx> [--font 이름]

<폴더>는 outline_to_video 의 --out 폴더(2_script/scenes.json 을 읽음), 2_script 폴더, 또는 scenes.json 파일.
장면 하나 = 슬라이드 하나, 슬라이드 노트 = 그 장면의 대본(마커 제거). 사람이 PowerPoint 에서 고칠 수 있게 그림이 아니라
글상자, 도형, 표로 만든다. 좌표와 글자 크기는 렌더러(renderer/src/explainer, 1920x1080)와 같다: 1px = 6350 EMU = 0.5pt.
글자 크기 단계는 media/text_budget 이 고른 것을 그대로 쓰고, 글상자 폭은 안전 영역 끝까지 넓혀 글꼴 차이를 흡수한다.
아이콘은 media/pptx_icons 의 자유형 도형 하나(아이콘 하나의 모든 경로). 흰 배경, 포인트 색 하나, 경고만 빨강.
설명형 7종만 받는다 (다른 템플릿이 있으면 거절). 외부 호출 없음, 결정적(파일 안 시각은 고정값).
"""

import argparse
import datetime as dt
import io
import json
import math
import sys
import zipfile
from pathlib import Path

from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Pt

from media import text_budget as tb
from media.cues import parse_markers
from media.explainer import check_explainer, is_explainer
from media.pptx_icons import cust_geom_xml
from media.templates import CONTRAST_DEFAULT_LABELS, EXPLAINER_DEFAULT_THEME

PX = 6350  # EMU / px (1920px = 12,192,000 EMU = 13.333in)
DEFAULT_FONT = "맑은 고딕"
# renderer/src/theme/palettes.ts 의 primary, renderer/src/theme/explainer.ts 의 EX 색
PALETTE = {"burgundy": "800020", "teal": "0F766E", "navy": "1E3A8A", "orange": "C2410C"}
TEXT, SUB, WARN, RULE = "1A1A1A", "5B6270", "C81E1E", "D5D9E0"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
FIXED_TIME = dt.datetime(2026, 1, 1)  # core.xml 시각 고정 (같은 입력 = 같은 슬라이드 XML)

# renderer/src/theme/explainer.ts 와 explainer/*.tsx 의 배치값
PAD_X, SAFE_TOP, SAFE_BOTTOM, RIGHT = 160, 140, 940, 1760
BODY_TOP = 316  # EX_BODY_TOP
CENTER_Y = 628  # (BODY_TOP + SAFE_BOTTOM) / 2
STROKE = 4  # 도식 선, 테두리 (px)
ICON, ICON_GAP = 64, 36
BULLET_INDENT = 36  # 글머리 문단의 들여쓰기 (px)
LINES_ROW_GAP = 48
HUB_W, HUB_PAD_X, HUB_PAD_Y = 520, 28, 40
ITEM_X, ARROW_GAP = 1044, 24
ROW_SPACING = {2: 220, 3: 180, 4: 150}
FLOW_BOX_W, FLOW_GAP, FLOW_PAD_X, FLOW_PAD_Y, FLOW_ICON_GAP, FLOW_ARROW_GAP = {2: 520, 3: 440, 4: 320}, 96, 28, 32, 16, 16
TABLE_LABEL_W, TABLE_LABEL_PAD, TABLE_HEAD_H = 620, 28, 80
TABLE_COL_W, TABLE_ROW_H = {2: 320, 3: 280, 4: 240}, {2: 160, 3: 140, 4: 120}
TABLE_MARK = 56
CELL_MARKS = {"check": "✓", "x": "✕", "none": ""}
# 글꼴 여유: 렌더러 단계는 Pretendard(한글 0.864em, 계산 0.88em) 기준이다. PPTX 는 받는 사람 글꼴(맑은 고딕 등)이 더 넓을 수 있어
# 한글 0.94em(나눔고딕 실측, 확인용 대체 글꼴)으로 다시 세고, 줄 수 한도를 넘으면 2px 씩 줄인다 (본문 최소 28px, CLAUDE.md)
WIDE = 0.94 / tb.HANGUL_EM
MIN_SIZE = 28
RADIUS = 24  # 둥근 상자 모서리 (px)
RR_TEXT_INSET = RADIUS * 0.29289  # 둥근 사각형(roundRect)의 글 영역은 모서리 반지름 x (1 - 1/sqrt2) 만큼 안쪽이다 (프리셋 정의)
CALLOUT_PAD, CALLOUT_ICON, CALLOUT_ICON_GAP, CALLOUT_BADGE_GAP, CALLOUT_ROW_GAP = 40, 80, 28, 36, 28
# explain_contrast: 상자 752 x 2 + 가운데 화살표 칸 96 = 1600. 상자 높이는 글 3줄(60) 기준 고정 332 -> 위 462, 아래 794
CONTRAST_BOX_W, CONTRAST_GAP, CONTRAST_PAD, CONTRAST_HEAD, CONTRAST_HEAD_GAP, CONTRAST_LABEL_GAP = 752, 96, 28, 64, 24, 20
CONTRAST_BOX_H = 2 * (CONTRAST_PAD + STROKE) + CONTRAST_HEAD + CONTRAST_HEAD_GAP + 3 * 60
# 렌더러 ExplainContrast.tsx 와 같은 값: 기본 아이콘, 상자 배경(왼쪽 옅은 회색, 오른쪽 포인트 색 8%), 굵은 화살표(칸 96 = 12 + 72 + 12)
CONTRAST_DEFAULT_ICONS = ("x", "circle-check")
CONTRAST_LEFT_BG, CONTRAST_RIGHT_TINT = "F3F4F6", 0.08
CONTRAST_ARROW_GAP, CONTRAST_ARROW_STROKE = 12, 6
# explain_checklist: 항목 사이 간격 (렌더러 ExplainChecklist.tsx 의 ROW_GAP 과 같다). 항목 앞 아이콘은 circle-check
CHECKLIST_ROW_GAP, CHECKLIST_ICON = 28, "circle-check"


def _tint(hex6: str, a: float) -> str:
    """RRGGBB 를 흰색과 섞는다 (a = 색의 비율, 렌더러와 같은 반올림)."""
    return "".join(f"{math.floor(255 - (255 - int(hex6[k:k + 2], 16)) * a + 0.5):02X}" for k in (0, 2, 4))  # JS Math.round


class ScenesPptxError(Exception):
    pass


def px(v: float) -> Emu:
    return Emu(round(v * PX))


def pt_of(v_px: float) -> Pt:
    return Pt(v_px / 2)


def load_scenes(path: Path) -> list[dict]:
    path = Path(path)
    for cand in (path / "2_script" / "scenes.json", path / "scenes.json", path):
        if cand.is_file():
            data = json.loads(cand.read_text(encoding="utf-8"))
            scenes = data.get("scenes") if isinstance(data, dict) else None
            if not isinstance(scenes, list) or not scenes:
                raise ScenesPptxError(f"{cand.name}: 'scenes' 목록이 없습니다")
            return scenes
    raise ScenesPptxError("scenes.json 을 찾을 수 없습니다 (<폴더>/2_script/scenes.json, <폴더>/scenes.json 또는 파일 경로)")


def notes_text(scene: dict) -> str:
    """슬라이드 노트 = 대본에서 마커를 뺀 글 (TTS 로 보내는 글과 같음, 발음 사전 적용 전)."""
    script = scene.get("script") or ""
    return parse_markers(script).clean_text.strip() if script else ""


class _Builder:
    def __init__(self, font: str) -> None:
        self.font = font
        self.shrunk = 0  # 글꼴 여유 때문에 렌더러 단계보다 작게 쓴 글 묶음 수
        self.unfit = 0  # 가장 작은 크기로도 넓은 글꼴 기준 한도를 넘는 글 묶음 수 (렌더러 계약은 통과한 글)
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = px(1920), px(1080)
        self.blank = self.prs.slide_layouts[6]

    # ------------------------------------------------------------ 글
    def _run_font(self, run, size_px: float, bold: bool, color: str) -> None:
        f = run.font
        f.size, f.bold = pt_of(size_px), bold
        f.color.rgb = RGBColor.from_string(color)
        f.name = self.font
        rpr = run._r.get_or_add_rPr()
        latin = rpr.find(qn("a:latin"))
        for tag in ("a:cs", "a:ea"):  # latin 바로 뒤에 ea, cs 순서 (스키마 순서)
            el = rpr.find(qn(tag))
            if el is None:
                el = etree.SubElement(rpr, qn(tag))
                latin.addnext(el)
            el.set("typeface", self.font)

    def _bullet(self, para, color: str) -> None:
        ppr = para._p.get_or_add_pPr()
        ppr.set("marL", str(BULLET_INDENT * PX))
        ppr.set("indent", str(-BULLET_INDENT * PX))
        clr = etree.SubElement(ppr, qn("a:buClr"))
        etree.SubElement(clr, qn("a:srgbClr")).set("val", color)
        etree.SubElement(ppr, qn("a:buFont")).set("typeface", "Arial")
        etree.SubElement(ppr, qn("a:buChar")).set("char", "•")

    def text(self, slide, x, y, w, h, paras: list[dict], *, anchor=MSO_ANCHOR.TOP, align=PP_ALIGN.LEFT):
        """글상자. paras: {runs: [(글, 굵게, 색)], size, lineH, before(px), bullet(색|None)}."""
        box = slide.shapes.add_textbox(px(x), px(y), px(w), px(h))
        self._fill_text(box.text_frame, paras, anchor=anchor, align=align, insets=(0, 0, 0, 0))
        return box

    def _fill_text(self, tf, paras, *, anchor, align, insets) -> None:
        tf.word_wrap = True
        tf.auto_size = None
        tf.margin_left, tf.margin_top, tf.margin_right, tf.margin_bottom = (px(v) for v in insets)
        tf.vertical_anchor = anchor
        for k, spec in enumerate(paras):
            para = tf.paragraphs[0] if k == 0 else tf.add_paragraph()
            para.alignment = align
            para.line_spacing = pt_of(spec["lineH"])
            if spec.get("before"):
                para.space_before = pt_of(spec["before"])
            ppr = para._p.get_or_add_pPr()
            ppr.set("eaLnBrk", "0")  # 한글을 낱말 단위로 줄바꿈 (렌더러의 keep-all)
            if spec.get("bullet"):
                self._bullet(para, spec["bullet"])
            for txt, bold, color in spec["runs"]:
                if txt:
                    run = para.add_run()
                    run.text = txt
                    self._run_font(run, spec["size"], bold, color)

    # ------------------------------------------------------------ 도형
    @staticmethod
    def _plain(shape) -> None:
        """기본 도형 스타일(p:style: 그림자, 테마 선·글자 색)을 지운다. 선·채움·글자 색은 직접 정한다."""
        style = shape._element.find(qn("p:style"))
        if style is not None:
            shape._element.remove(style)

    def rect(self, slide, x, y, w, h, *, line: str | None = None, fill: str | None = None, radius: float = 0):
        shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE, px(x), px(y), px(w), px(h))
        if radius:
            shape.adjustments[0] = min(0.5, radius / min(w, h))
        if fill:
            shape.fill.solid()
            shape.fill.fore_color.rgb = RGBColor.from_string(fill)
        else:
            shape.fill.background()
        if line:
            shape.line.color.rgb = RGBColor.from_string(line)
            shape.line.width = px(STROKE)
        else:
            shape.line.fill.background()
        self._plain(shape)
        return shape

    def icon(self, slide, name: str, x, y, size, color: str):
        """아이콘 하나 = 자유형 도형 하나 (24 격자 선 굵기 2 = 화면 size/12 px). 채움 노드는 같은 색으로 채운다."""
        shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, px(x), px(y), px(size), px(size))
        sp_pr = shape._element.spPr
        prst = sp_pr.find(qn("a:prstGeom"))
        prst.addprevious(etree.fromstring(cust_geom_xml(name).replace("<a:custGeom>", f'<a:custGeom xmlns:a="{_A}">', 1)))
        sp_pr.remove(prst)
        shape.fill.solid()
        shape.fill.fore_color.rgb = RGBColor.from_string(color)
        shape.line.color.rgb = RGBColor.from_string(color)
        shape.line.width = px(size / 12)
        ln = sp_pr.find(qn("a:ln"))
        ln.set("cap", "rnd")
        etree.SubElement(ln, qn("a:round"))
        self._plain(shape)
        shape.name = f"Icon {name}"
        return shape

    def arrow(self, slide, x0, y0, x1, y1, color: str, curved: bool):
        conn = slide.shapes.add_connector(MSO_CONNECTOR.CURVE if curved else MSO_CONNECTOR.STRAIGHT, px(x0), px(y0), px(x1), px(y1))
        conn.line.color.rgb = RGBColor.from_string(color)
        conn.line.width = px(STROKE)
        ln = conn._element.spPr.find(qn("a:ln"))
        ln.set("cap", "rnd")
        etree.SubElement(ln, qn("a:round"))
        tail = etree.SubElement(ln, qn("a:tailEnd"))
        tail.set("type", "triangle")
        tail.set("w", "med")
        tail.set("len", "med")
        self._plain(conn)
        return conn

    def fit(self, texts: list[str], width: float, step: dict, max_lines: int, *, total: int | None = None,
            marks: list | None = None, whole_words: bool = False) -> tuple[dict, list[int]]:  # fmt: skip
        """렌더러 단계(step)에서 시작해 넓은 글꼴 기준(WIDE)으로 줄 수를 센다. 넘으면 2px 씩 줄인다. ({size, lineH}, 줄 수 목록)."""
        size0, lh0 = step["size"], step["lineH"]
        size = size0
        while True:
            cap = width / size / WIDE
            lines = [tb.estimate_lines(t, cap, tb.valid_mark(t, marks[i]) if marks else None) for i, t in enumerate(texts)]
            ok = (all(n <= max_lines for n in lines) and (total is None or sum(lines) <= total)
                  and (not whole_words or all(tb.longest_word_em(t) <= cap for t in texts)))  # fmt: skip
            if ok or size - 2 < MIN_SIZE:
                break
            size -= 2
        self.shrunk += size != size0
        self.unfit += not ok
        return {"size": size, "lineH": round(lh0 * size / size0)}, lines

    # ------------------------------------------------------------ 슬라이드
    def title(self, slide, title: str, point: str) -> None:
        self.rect(slide, PAD_X, SAFE_TOP, 80, 8, fill=point, radius=4)
        st, _ = self.fit([title], 1600, {"size": tb.LIMITS["title"]["size"], "lineH": 72}, 1)
        self.text(slide, PAD_X, SAFE_TOP + 8 + 24, 1600, 72,
                  [{"runs": [(title, True, TEXT)], "size": st["size"], "lineH": st["lineH"]}], anchor=MSO_ANCHOR.MIDDLE)  # fmt: skip

    def save(self, out: Path, title: str) -> None:
        cp = self.prs.core_properties
        cp.title, cp.author, cp.last_modified_by, cp.revision = title, "", "", 1
        cp.created = cp.modified = cp.last_printed = FIXED_TIME
        out.parent.mkdir(parents=True, exist_ok=True)
        buf = io.BytesIO()
        self.prs.save(buf)
        out.write_bytes(_fixed_zip_times(buf.getvalue()))


def _fixed_zip_times(data: bytes) -> bytes:
    """python-pptx 는 zip 항목마다 저장한 시각(2초 단위)을 적는다. 같은 입력이 저장 시각에 따라 다른 바이트가 되지 않게
    항목 순서·내용·압축은 그대로 두고 시각만 FIXED_TIME 으로 바꿔 다시 쓴다."""
    src, dst = zipfile.ZipFile(io.BytesIO(data)), io.BytesIO()
    with src, zipfile.ZipFile(dst, "w") as z:
        for info in src.infolist():
            z.writestr(zipfile.ZipInfo(info.filename, FIXED_TIME.timetuple()[:6]), src.read(info), compress_type=info.compress_type)
    return dst.getvalue()


def _marked_runs(text: str, mark: str | None, color: str, mark_color: str) -> list[tuple[str, bool, str]]:
    if not mark or mark not in text:
        return [(text, False, color)]
    i = text.index(mark)
    return [(text[:i], False, color), (mark, True, mark_color), (text[i + len(mark) :], False, color)]


def _icon_at(fields: dict, i: int) -> str | None:
    tones = fields.get("tones") or []
    if i < len(tones) and tones[i] == "warn":
        return "triangle-alert"
    icons = fields.get("icons") or []
    return icons[i] if i < len(icons) else None


def _tone(fields: dict, i: int) -> str:
    tones = fields.get("tones") or []
    return tones[i] if i < len(tones) else "normal"


def slide_lines(b: _Builder, slide, sc: dict, f: dict, point: str) -> None:
    bullets, marks = sc["bullets"], f.get("marks") or [None] * len(sc["bullets"])
    icon_col = any(_icon_at(f, i) for i in range(len(bullets)))
    x = PAD_X + ICON + ICON_GAP if icon_col else PAD_X
    L = tb.LIMITS["lines"]
    st, counts = b.fit(bullets, RIGHT - x - (0 if icon_col else BULLET_INDENT), tb.lines_step(bullets, marks), L["maxLinesEach"],
                       total=L["maxLinesTotal"], marks=marks)  # fmt: skip
    y = BODY_TOP
    for i, text in enumerate(bullets):
        rows = counts[i]
        warn = _tone(f, i) == "warn"
        name = _icon_at(f, i)
        if name:
            b.icon(slide, name, PAD_X, y + (st["lineH"] - ICON) / 2, ICON, WARN if warn else point)
        h = rows * st["lineH"]
        b.text(slide, x, y, RIGHT - x, h, [{"runs": _marked_runs(text, marks[i], TEXT, WARN if warn else point),
                                            "size": st["size"], "lineH": st["lineH"],
                                            "bullet": None if icon_col else (WARN if warn else point)}])  # 아이콘이 글머리 자리  # fmt: skip
        y += h + LINES_ROW_GAP


def slide_fanout(b: _Builder, slide, sc: dict, f: dict, point: str) -> None:
    bullets, n = sc["bullets"], len(sc["bullets"])
    hs, hub_lines = b.fit([f["hub"]], HUB_W - 2 * (HUB_PAD_X + STROKE), tb.hub_step(f["hub"]), tb.LIMITS["fanout"]["hubMaxLines"], whole_words=True)
    hub_h = 2 * (HUB_PAD_Y + STROKE) + hub_lines[0] * hs["lineH"]
    hub = b.rect(slide, PAD_X, CENTER_Y - hub_h / 2, HUB_W, hub_h, line=point, radius=RADIUS)
    pad = HUB_PAD_X + STROKE - RR_TEXT_INSET  # 글 폭 = 렌더러와 같은 456
    b._fill_text(hub.text_frame, [{"runs": [(f["hub"], True, point)], "size": hs["size"], "lineH": hs["lineH"]}],
                 anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.CENTER, insets=(pad, 0, pad, 0))  # fmt: skip
    spacing = ROW_SPACING.get(n, 150)
    icon_col = any(_icon_at(f, i) for i in range(n))
    x = ITEM_X + ICON + ICON_GAP if icon_col else ITEM_X
    it, _ = b.fit(bullets, RIGHT - x - BULLET_INDENT, tb.item_step(bullets), tb.LIMITS["fanout"]["itemMaxLines"])
    it["lineH"] = tb.STEPS["item"][0]["lineH"]  # 항목 줄 높이는 70 고정 (렌더러와 같음)
    for i, text in enumerate(bullets):
        y = CENTER_Y + (i - (n - 1) / 2) * spacing
        color = WARN if _tone(f, i) == "warn" else point
        b.arrow(slide, PAD_X + HUB_W + ARROW_GAP, CENTER_Y, ITEM_X - ARROW_GAP, y, color, curved=True)
        name = _icon_at(f, i)
        if name:
            b.icon(slide, name, ITEM_X, y - ICON / 2, ICON, color)
        b.text(slide, x, y - it["lineH"] / 2, RIGHT - x, it["lineH"],
               [{"runs": [(text, False, TEXT)], "size": it["size"], "lineH": it["lineH"], "bullet": color}], anchor=MSO_ANCHOR.MIDDLE)  # fmt: skip


def slide_flow(b: _Builder, slide, sc: dict, f: dict, point: str) -> None:
    bullets, n = sc["bullets"], len(sc["bullets"])
    box_w = FLOW_BOX_W.get(n, (1600 - FLOW_GAP * (n - 1)) // n)
    st, counts = b.fit(bullets, box_w - 2 * (FLOW_PAD_X + STROKE), tb.flow_step(bullets), tb.LIMITS["flow"]["maxLines"], whole_words=True)
    total = n * box_w + (n - 1) * FLOW_GAP
    icon_row = any(_icon_at(f, i) for i in range(n))
    top_in = FLOW_PAD_Y + STROKE + (ICON + FLOW_ICON_GAP if icon_row else 0)
    box_h = 2 * (FLOW_PAD_Y + STROKE) + (ICON + FLOW_ICON_GAP if icon_row else 0) + max(counts) * st["lineH"]
    top = CENTER_Y - box_h / 2

    def left(i: int) -> float:
        return PAD_X + round((1600 - total) / 2) + i * (box_w + FLOW_GAP)

    for i, text in enumerate(bullets):
        color = WARN if _tone(f, i) == "warn" else point
        if i > 0:
            b.arrow(slide, left(i - 1) + box_w + FLOW_ARROW_GAP, CENTER_Y, left(i) - FLOW_ARROW_GAP, CENTER_Y, color, curved=False)
        box = b.rect(slide, left(i), top, box_w, box_h, line=color, radius=RADIUS)
        pad = FLOW_PAD_X + STROKE - RR_TEXT_INSET  # 글 영역 = 렌더러와 같은 폭, 같은 시작 높이
        b._fill_text(box.text_frame, [{"runs": [(text, True, TEXT)], "size": st["size"], "lineH": st["lineH"]}], anchor=MSO_ANCHOR.TOP,
                     align=PP_ALIGN.CENTER, insets=(pad, top_in - RR_TEXT_INSET, pad, FLOW_PAD_Y + STROKE - RR_TEXT_INSET))  # fmt: skip
        name = _icon_at(f, i)
        if name:
            b.icon(slide, name, left(i) + (box_w - ICON) / 2, top + FLOW_PAD_Y + STROKE, ICON, color)


def _cell_border(cell, bottom: str | None) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for tag in ("a:lnL", "a:lnR", "a:lnT", "a:lnB"):
        ln = etree.SubElement(tc_pr, qn(tag))
        if tag == "a:lnB" and bottom:
            ln.set("w", str(2 * PX))
            etree.SubElement(etree.SubElement(ln, qn("a:solidFill")), qn("a:srgbClr")).set("val", bottom)
        else:
            ln.set("w", "0")
            etree.SubElement(ln, qn("a:noFill"))
    etree.SubElement(tc_pr, qn("a:noFill"))


def slide_table(b: _Builder, slide, sc: dict, f: dict, point: str) -> None:
    rows, cols, cells, texts = sc["bullets"], f["columns"], f.get("cells"), f.get("texts")
    n, k = len(rows), len(cols)
    if texts is not None:  # 글 칸 표: 행 이름 칸과 열 칸이 같은 폭 (렌더러 ExplainTable 과 같다)
        ts = tb.table_text_step(rows, cols, texts)
        col_w = label_w = 1600 // (k + 1)
    else:
        ts = tb.table_step(rows, cols, cells)
        col_w, label_w = TABLE_COL_W.get(k, (1600 - TABLE_LABEL_W) // k), TABLE_LABEL_W
    row_h = TABLE_ROW_H.get(n, 120)
    st = {"row": b.fit(rows, label_w - 2 * TABLE_LABEL_PAD, ts["row"], 1)[0], "col": b.fit(cols, col_w - 2 * TABLE_LABEL_PAD, ts["col"], 1)[0]}
    if texts is not None:
        st["cell"] = b.fit([v for r in texts for v in r if v] or [""], col_w - 2 * TABLE_LABEL_PAD, ts["cell"], tb.LIMITS["table"]["cellMaxLines"],
                           whole_words=True)[0]  # fmt: skip
    gf = slide.shapes.add_table(n + 1, k + 1, px(PAD_X), px(BODY_TOP), px(label_w + k * col_w), px(TABLE_HEAD_H + n * row_h))
    table = gf.table
    tbl_pr = gf._element.graphic.graphicData.tbl.tblPr
    tbl_pr.set("firstRow", "1")
    tbl_pr.set("bandRow", "0")
    table.columns[0].width = px(label_w)
    for c in range(k):
        table.columns[c + 1].width = px(col_w)
    table.rows[0].height = px(TABLE_HEAD_H)
    for r in range(n):
        table.rows[r + 1].height = px(row_h)

    def put(cell, text: str, size, line_h, bold, color, align, pad) -> None:
        tf = cell.text_frame
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        cell.margin_left = cell.margin_right = px(pad)
        cell.margin_top = cell.margin_bottom = px(0)
        b._fill_text(tf, [{"runs": [(text, bold, color)], "size": size, "lineH": line_h}], anchor=MSO_ANCHOR.MIDDLE, align=align,
                     insets=(pad, 0, pad, 0))  # fmt: skip

    put(table.cell(0, 0), "", st["col"]["size"], st["col"]["lineH"], True, TEXT, PP_ALIGN.LEFT, TABLE_LABEL_PAD)
    for c, name in enumerate(cols):
        put(table.cell(0, c + 1), name, st["col"]["size"], st["col"]["lineH"], True, TEXT, PP_ALIGN.LEFT if texts is not None else PP_ALIGN.CENTER,
            TABLE_LABEL_PAD)  # fmt: skip
    for r, name in enumerate(rows):
        warn = _tone(f, r) == "warn"
        put(table.cell(r + 1, 0), name, st["row"]["size"], st["row"]["lineH"], False, TEXT, PP_ALIGN.LEFT, TABLE_LABEL_PAD)
        for c in range(k):
            if texts is not None:
                put(table.cell(r + 1, c + 1), texts[r][c], st["cell"]["size"], st["cell"]["lineH"], False, TEXT, PP_ALIGN.LEFT, TABLE_LABEL_PAD)
                continue
            v = cells[r][c]
            color = point if v == "check" else (WARN if warn else SUB)
            put(table.cell(r + 1, c + 1), CELL_MARKS[v], TABLE_MARK, TABLE_MARK, True, color, PP_ALIGN.CENTER, 0)
    for r in range(n + 1):
        for c in range(k + 1):
            _cell_border(table.cell(r, c), RULE)


def slide_callout(b: _Builder, slide, sc: dict, f: dict, point: str) -> None:
    bullets, marks = sc["bullets"], f.get("marks") or [None] * len(sc["bullets"])
    warn = f.get("tone") == "warn"
    color = WARN if warn else point
    inner = STROKE + CALLOUT_PAD
    tx = PAD_X + inner + CALLOUT_ICON + CALLOUT_ICON_GAP
    tw = PAD_X + 1600 - inner - tx
    L = tb.LIMITS["callout"]
    bs, _ = b.fit([f["badge"]], tw, tb.callout_badge_step(f["badge"]), L["badgeMaxLines"])
    # 문장은 글머리 문단 (다시 가져올 때 문장 하나 = 항목 하나, 라벨은 항목이 아님)
    cs, counts = b.fit(bullets, tw - BULLET_INDENT, tb.callout_step(bullets, marks), L["maxLinesEach"], total=L["maxLinesTotal"], marks=marks)
    row_h = max(CALLOUT_ICON, bs["lineH"])
    body_h = sum(counts) * cs["lineH"] + CALLOUT_ROW_GAP * (len(bullets) - 1)
    box_h = 2 * inner + row_h + CALLOUT_BADGE_GAP + body_h
    b.rect(slide, PAD_X, BODY_TOP, 1600, box_h, line=color, radius=RADIUS)
    x0, y0 = PAD_X + inner, BODY_TOP + inner
    b.icon(slide, "triangle-alert" if warn else "info", x0, y0 + (row_h - CALLOUT_ICON) / 2, CALLOUT_ICON, color)
    slack = 4  # 큰 라벨은 글꼴 높이(ascent+descent)가 줄 높이에 가까워 위아래로 조금 넓힌다 (가운데는 같음)
    b.text(slide, tx, y0 - slack, tw, row_h + 2 * slack, [{"runs": [(f["badge"], True, color)], "size": bs["size"], "lineH": bs["lineH"]}],
           anchor=MSO_ANCHOR.MIDDLE)  # fmt: skip
    paras = [{"runs": _marked_runs(t, marks[i], TEXT, color), "size": cs["size"], "lineH": cs["lineH"],
              "before": CALLOUT_ROW_GAP if i else 0, "bullet": color} for i, t in enumerate(bullets)]  # fmt: skip
    b.text(slide, tx, y0 + row_h + CALLOUT_BADGE_GAP, tw, body_h, paras)


def slide_contrast(b: _Builder, slide, sc: dict, f: dict, point: str) -> None:
    """왼쪽 잘못된 예(회색) -> 화살표 -> 오른쪽 올바른 예(포인트 색). 칸마다 아이콘 + 라벨 한 줄 아래 전·후 글.
    아이콘이 없으면(null 포함) 왼쪽 x, 오른쪽 circle-check."""
    bullets = sc["bullets"]
    labels = f.get("labels") or list(CONTRAST_DEFAULT_LABELS)
    icons = [name or CONTRAST_DEFAULT_ICONS[i] for i, name in enumerate(f.get("icons") or [None, None])]
    inner = CONTRAST_PAD + STROKE
    text_w = CONTRAST_BOX_W - 2 * inner  # 688 (text_budget TEXT_W["contrast"])
    L = tb.LIMITS["contrast"]
    st, _ = b.fit(bullets, text_w, tb.contrast_step(bullets), L["maxLinesEach"], whole_words=True)
    ls, _ = b.fit(labels, tb.TEXT_W["contrastLabel"], tb.contrast_label_step(labels), L["labelMaxLines"])
    top = CENTER_Y - CONTRAST_BOX_H / 2
    lefts = (PAD_X, PAD_X + CONTRAST_BOX_W + CONTRAST_GAP)
    arrow = b.arrow(slide, lefts[0] + CONTRAST_BOX_W + CONTRAST_ARROW_GAP, CENTER_Y, lefts[1] - CONTRAST_ARROW_GAP, CENTER_Y, point, curved=False)
    arrow.line.width = px(CONTRAST_ARROW_STROKE)
    tail = arrow._element.spPr.find(qn("a:ln")).find(qn("a:tailEnd"))
    tail.set("w", "lg")
    tail.set("len", "lg")
    for i, text in enumerate(bullets):
        color = SUB if i == 0 else point
        x = lefts[i]
        bg = CONTRAST_LEFT_BG if i == 0 else _tint(point, CONTRAST_RIGHT_TINT)
        box = b.rect(slide, x, top, CONTRAST_BOX_W, CONTRAST_BOX_H, line=color, fill=bg, radius=RADIUS)
        pad = inner - RR_TEXT_INSET
        b._fill_text(box.text_frame, [{"runs": [(text, False, TEXT)], "size": st["size"], "lineH": st["lineH"]}], anchor=MSO_ANCHOR.TOP,
                     align=PP_ALIGN.LEFT, insets=(pad, inner + CONTRAST_HEAD + CONTRAST_HEAD_GAP - RR_TEXT_INSET, pad, pad))  # fmt: skip
        lx = x + inner
        b.icon(slide, icons[i], lx, top + inner, ICON, color)
        lx += ICON + CONTRAST_LABEL_GAP
        b.text(slide, lx, top + inner, x + CONTRAST_BOX_W - inner - lx, CONTRAST_HEAD,
               [{"runs": [(labels[i], True, color)], "size": ls["size"], "lineH": ls["lineH"]}], anchor=MSO_ANCHOR.MIDDLE)  # fmt: skip


def slide_checklist(b: _Builder, slide, sc: dict, f: dict, point: str) -> None:
    """확인 항목이 위에서 아래로: 왼쪽 circle-check 아이콘(포인트 색) + 오른쪽 글상자 하나(항목 하나 = 문단 하나)."""
    bullets = sc["bullets"]
    x = PAD_X + ICON + ICON_GAP
    L = tb.LIMITS["checklist"]
    st, counts = b.fit(bullets, RIGHT - x, tb.checklist_step(bullets), L["maxLinesEach"], total=L["maxLinesTotal"])
    y = BODY_TOP
    for i, text in enumerate(bullets):
        h = counts[i] * st["lineH"]
        b.icon(slide, CHECKLIST_ICON, PAD_X, y + (st["lineH"] - ICON) / 2, ICON, point)
        b.text(slide, x, y, RIGHT - x, h, [{"runs": [(text, False, TEXT)], "size": st["size"], "lineH": st["lineH"], "bullet": None}])  # 아이콘이 글머리 자리  # fmt: skip
        y += h + CHECKLIST_ROW_GAP


BUILDERS = {"explain_lines": slide_lines, "explain_fanout": slide_fanout, "explain_flow": slide_flow,
            "explain_table": slide_table, "explain_callout": slide_callout, "explain_contrast": slide_contrast,
            "explain_checklist": slide_checklist}  # fmt: skip


def build_pptx(scenes: list[dict], out: Path, *, font: str = DEFAULT_FONT) -> dict:
    """장면 목록 -> PPTX 파일. 결과 요약 {slides, templates, notes_chars}. 계약 위반 장면이 있으면 아무것도 쓰지 않고 거절."""
    checked = []
    for i, sc in enumerate(scenes):
        t = sc.get("template")
        if not is_explainer(t or ""):
            raise ScenesPptxError(f"씬 {i}: 설명형 장면만 내보낼 수 있습니다 (템플릿 {t})")
        if not isinstance(sc.get("bullets"), list) or not sc["bullets"] or not isinstance(sc.get("title"), str):
            raise ScenesPptxError(f"씬 {i}: title, bullets 가 필요합니다")
        chk = check_explainer(t, sc)
        if chk.error:
            raise ScenesPptxError(f"씬 {i}: {chk.error}")
        checked.append((sc, chk.fields))
    b = _Builder(font)
    templates: dict[str, int] = {}
    notes_chars = 0
    for sc, fields in checked:
        point = PALETTE.get(sc.get("theme") or EXPLAINER_DEFAULT_THEME, PALETTE[EXPLAINER_DEFAULT_THEME])
        slide = b.prs.slides.add_slide(b.blank)
        b.title(slide, sc["title"], point)
        BUILDERS[sc["template"]](b, slide, sc, fields, point)
        note = notes_text(sc)
        if note:
            tf = slide.notes_slide.notes_text_frame
            tf.text = note
            for para in tf.paragraphs:
                for run in para.runs:
                    run.font.name = font
        notes_chars += len(note)
        templates[sc["template"]] = templates.get(sc["template"], 0) + 1
    b.save(Path(out), scenes[0]["title"])
    return {"slides": len(checked), "templates": dict(sorted(templates.items())), "notes_chars": notes_chars, "font": font,
            "shrunk": b.shrunk, "unfit": b.unfit}  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline.scenes_to_pptx", description="설명형 장면(대본 포함) -> 고칠 수 있는 PPTX")
    ap.add_argument("input", type=Path, help="outline_to_video --out 폴더, 2_script 폴더 또는 scenes.json")
    ap.add_argument("--out", type=Path, required=True, help="만들 .pptx 파일")
    ap.add_argument("--font", default=DEFAULT_FONT, help=f"글꼴 이름 (기본 {DEFAULT_FONT}. 받는 사람 컴퓨터에 없으면 PowerPoint 가 대체)")
    args = ap.parse_args(argv)
    if args.out.suffix.lower() != ".pptx":
        print("error: --out 은 .pptx 파일이어야 합니다", file=sys.stderr)
        return 1
    try:
        res = build_pptx(load_scenes(args.input), args.out, font=args.font)
    except (ScenesPptxError, OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"슬라이드 {res['slides']}장 (" + ", ".join(f"{k} {v}" for k, v in res["templates"].items()) + f"), 노트 {res['notes_chars']:,}자, 글꼴 {res['font']}"
          + (f", 넓은 글꼴 대비로 글자를 줄인 곳 {res['shrunk']}개" if res["shrunk"] else "")
          + (f", 줄여도 넘칠 수 있는 곳 {res['unfit']}개" if res["unfit"] else ""))
    print(f"결과 파일: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

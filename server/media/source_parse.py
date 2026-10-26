"""참고 자료(TXT, Markdown, 글이 있는 PDF, PPTX)를 읽어 출처를 가리킬 수 있는 구역(Section)으로 나누고 조각으로 묶는다.

순수 파싱만 한다 (파일 쓰기·LLM 호출 없음). 원문 글자는 고치지 않는다 (줄 끝 공백과 줄바꿈 문자만 정리).
자료 id, 조각 id, 상한, 경고는 pipeline.sources 의 몫이다.

조각 나누기:
  - 구역 경계에서는 항상 끊는다. MD 는 `#`~`######` 제목 줄, TXT 는 제목처럼 보이는 줄, PDF 는 쪽, PPTX 는 슬라이드(본문/노트).
  - 구역 안에서는 빈 줄로 문단을 나누고, 순서대로 CHUNK_MAX 자까지 묶는다 (문단 사이는 빈 줄 하나).
  - CHUNK_MAX 자를 넘는 문단은 문장 끝(. ? ! 뒤 공백)에서 자르고, 그래도 긴 문장은 CHUNK_MAX 자에서 자른다.
  - MD·TXT 의 제목 줄은 조각 글에 넣지 않고 heading 에 둔다. PDF·PPTX 는 글을 그대로 두고 heading 은 이름표로만 쓴다.

정리 (글자를 바꾸지 않는 범위):
  - 모든 글은 NFC 로 맞춘다 (분리된 한글 자모를 합친다). CJK 호환 한자는 바꾸지 않는다.
  - PDF: 여러 쪽의 위·아래 가장자리에 되풀이되는 줄(머리말·꼬리말)과 쪽번호는 뺀다 (뺀 것은 pipeline.sources 가 경고로 남긴다).
  - PDF 제목: 글자 크기·굵기(pdfplumber)로 찾은 제목 줄에서 구역을 나누고, 다음 제목이 나올 때까지 이어 쓴다.
    글꼴 정보를 못 읽으면 예전 규칙(쪽 첫 줄이 짧으면 제목)으로 돌아간다. 제목 글도 pdftotext 의 원문 줄을 쓴다.
  - PPTX: 글 상자를 화면 위치 순서(단을 먼저 나누는 XY-cut)로 읽고, 제목 자리(placeholder)가 있으면 그것을 제목으로 쓴다.
"""

import math
import re
import subprocess
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

CHUNK_MAX = 800
HEADING_MAX = 40  # TXT·PDF 에서 제목으로 볼 줄의 최대 길이
PDF_TIMEOUT_S = 30

_MD_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^[ \t]*(```|~~~)")
_SENTENCE_END = re.compile(r"(?<=[.?!])\s+")
_NOT_HEADING_END = tuple(".?!,:;…。")

EDGE_LINES = 3  # 머리말·꼬리말로 볼 수 있는 쪽 위·아래 줄 수
REPEAT_MIN_PAGES = 3
REPEAT_MIN_RATIO = 0.6  # 이 비율 이상의 쪽 가장자리에 같은 줄이 있으면 머리말·꼬리말
_PAGE_NO = re.compile(r"^[-–(\[]?\s*(?:p\.?\s*)?(\d{1,4})\s*(?:/\s*\d{1,4})?\s*[-–)\]]?$", re.I)
GARBLED_RATIO = 0.3  # 사용자 영역(PUA)·U+FFFD 글자 비율이 이보다 높은 쪽은 글꼴 문제로 깨진 쪽
HEADING_GROUP_MAX = 120  # 글꼴로 찾은 제목(여러 줄 합침)의 최대 길이. 넘으면 강조 문단으로 본다
_BOLD = re.compile(r"bold|black|heavy", re.I)
_CJK_COMPAT = re.compile(r"[\uF900-\uFAFF\U0002F800-\U0002FA1F]")
TITLE_PLACEHOLDERS = ("TITLE", "CENTER_TITLE")


@dataclass
class Para:
    text: str
    line: int | None = None  # TXT·MD: 문단 첫 줄 번호 (1부터)


@dataclass
class Section:
    loc: dict  # {"line": n} 는 조각마다 다시 정한다. {"page": n} / {"slide": n} 은 구역 전체
    heading: str | None
    origin: str  # "body" | "notes"
    paras: list[Para] = field(default_factory=list)


@dataclass
class Piece:
    loc: dict
    heading: str | None
    origin: str
    text: str


class SourceReadError(Exception):
    """자료를 읽을 수 없음. code 는 경고 코드 (decode_failed, pdf_unreadable 등)."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


# ---------- 글자 읽기 ----------


def nfc(text: str) -> str:
    """NFC 로 맞춘다. CJK 호환 한자(U+F900 등)는 NFC 가 통합 한자로 바꿔 버리므로 그대로 둔다."""
    if unicodedata.is_normalized("NFC", text):
        return text
    out, last = [], 0
    for m in _CJK_COMPAT.finditer(text):
        out += [unicodedata.normalize("NFC", text[last : m.start()]), m.group()]
        last = m.end()
    out.append(unicodedata.normalize("NFC", text[last:]))
    return "".join(out)


def garbled_ratio(text: str) -> float:
    """공백을 뺀 글자 중 사용자 영역(PUA)과 U+FFFD 의 비율. ToUnicode 가 없는 글꼴로 만든 PDF 에서 높다."""
    vis = [c for c in text if not c.isspace()]
    bad = sum(1 for c in vis if "\ue000" <= c <= "\uf8ff" or c == "\ufffd")
    return bad / len(vis) if vis else 0.0

ENCODINGS = ("utf-8", "cp949", "euc-kr")


def decode_text(raw: bytes) -> tuple[str, str]:
    """UTF-8(BOM 허용) → CP949 → EUC-KR 순서로 시도한다. (글, 쓴 인코딩) 을 돌려준다."""
    for enc in ENCODINGS:
        try:
            text = raw.decode("utf-8-sig" if enc == "utf-8" else enc)
        except UnicodeDecodeError:
            continue
        if "\x00" in text:  # 글 파일이 아님 (CP949 는 대부분의 바이트열을 '읽어' 버린다)
            break
        return nfc(text.replace("\r\n", "\n").replace("\r", "\n")), enc
    raise SourceReadError("decode_failed", "UTF-8, CP949, EUC-KR 모두 실패")


def _lines(text: str) -> list[str]:
    return [ln.rstrip() for ln in text.split("\n")]


def _paras(lines: list[str], first_line: int = 1) -> list[Para]:
    """빈 줄로 문단을 나눈다. 줄바꿈은 그대로 둔다."""
    out: list[Para] = []
    buf: list[str] = []
    start = first_line
    for i, ln in enumerate(lines, start=first_line):
        if ln.strip():
            if not buf:
                start = i
            buf.append(ln)
        elif buf:
            out.append(Para("\n".join(buf), start))
            buf = []
    if buf:
        out.append(Para("\n".join(buf), start))
    return out


def _looks_like_heading(line: str) -> bool:
    s = line.strip()
    return 0 < len(s) <= HEADING_MAX and not s.endswith(_NOT_HEADING_END)


# ---------- 형식별 구역 ----------


def markdown_sections(text: str) -> list[Section]:
    """제목 줄마다 새 구역. heading 은 상위 제목을 ' > ' 로 이은 경로. 코드 블록 안의 # 은 제목이 아니다."""
    sections: list[Section] = []
    path: list[tuple[int, str]] = []
    cur = Section({}, None, "body")
    cur_lines: list[str] = []
    cur_start = 1
    in_fence = False

    def flush() -> None:
        cur.paras = _paras(cur_lines, cur_start)
        if cur.paras:
            sections.append(cur)

    for no, ln in enumerate(_lines(text), start=1):
        if _FENCE.match(ln):
            in_fence = not in_fence
        m = None if in_fence else _MD_HEADING.match(ln)
        if m:
            flush()
            level = len(m.group(1))
            path = [(lv, t) for lv, t in path if lv < level] + [(level, m.group(2))]
            cur = Section({}, " > ".join(t for _, t in path), "body")
            cur_lines, cur_start = [], no + 1
        else:
            cur_lines.append(ln)
    flush()
    return sections


def text_sections(text: str) -> list[Section]:
    """한 줄짜리 짧은 문단(문장부호로 끝나지 않음)을 제목으로 본다. 본문이 없는 '제목' 은 글로 남긴다 (버리지 않음)."""
    groups: list[tuple[Para | None, list[Para]]] = [(None, [])]
    for p in _paras(_lines(text)):
        if "\n" not in p.text and _looks_like_heading(p.text):
            groups.append((p, []))
        else:
            groups[-1][1].append(p)
    out = []
    for head, paras in groups:
        if paras:
            out.append(Section({}, head.text.strip() if head else None, "body", paras))
        elif head is not None:
            out.append(Section({}, None, "body", [head]))
    return out


def pdf_pages(path: Path, max_pages: int) -> tuple[list[str], int]:
    """pdftotext 로 쪽마다 글을 읽는다 (셸 없이, 시간 제한). (쪽별 글, 전체 쪽 수) 를 돌려준다."""
    try:
        info = subprocess.run(["pdfinfo", str(path)], capture_output=True, timeout=PDF_TIMEOUT_S)
        if info.returncode != 0:
            raise SourceReadError("pdf_unreadable", info.stderr.decode("utf-8", "replace").strip()[:200])
        m = re.search(rb"^Pages:\s+(\d+)", info.stdout, re.M)
        total = int(m.group(1)) if m else 0
        last = min(total, max_pages)
        if last == 0:
            return [], total
        r = subprocess.run(
            ["pdftotext", "-enc", "UTF-8", "-f", "1", "-l", str(last), str(path), "-"],
            capture_output=True,
            timeout=PDF_TIMEOUT_S,
        )
    except FileNotFoundError:
        raise SourceReadError("pdf_unreadable", "pdftotext/pdfinfo 가 없습니다") from None
    except subprocess.TimeoutExpired:
        raise SourceReadError("pdf_unreadable", f"{PDF_TIMEOUT_S}초 안에 끝나지 않음") from None
    if r.returncode != 0:
        raise SourceReadError("pdf_unreadable", r.stderr.decode("utf-8", "replace").strip()[:200])
    pages = nfc(r.stdout.decode("utf-8", "replace").replace("\r\n", "\n")).split("\f")
    return pages[:last], total


def _edge_indexes(lines: list[str]) -> list[int]:
    filled = [i for i, ln in enumerate(lines) if ln.strip()]
    return sorted(set(filled[:EDGE_LINES] + filled[-EDGE_LINES:]))


def strip_repeated(pages: list[str]) -> tuple[list[str], list[str], int]:
    """쪽 위·아래 가장자리에 되풀이되는 줄과 쪽번호를 뺀다. (정리한 쪽들, 뺀 줄 글(중복 없이), 쪽번호를 뺀 쪽 수).

    되풀이: 같은 줄이 REPEAT_MIN_PAGES 쪽 이상, 전체의 REPEAT_MIN_RATIO 이상에 있을 때.
    쪽번호: 숫자 하나뿐인 가장자리 줄 중 (숫자 - 쪽 번호) 가 같은 값인 쪽이 위 조건을 채울 때. 우연히 같은 숫자 꼬리표는 남는다.
    """
    n = len(pages)
    need = max(REPEAT_MIN_PAGES, math.ceil(n * REPEAT_MIN_RATIO))
    split = [_lines(p) for p in pages]
    edges = [_edge_indexes(lines) for lines in split]
    seen: Counter = Counter()
    offsets: Counter = Counter()
    for no, (lines, idx) in enumerate(zip(split, edges), start=1):
        seen.update({lines[i].strip() for i in idx})
        offsets.update({int(m.group(1)) - no for i in idx if (m := _PAGE_NO.match(lines[i].strip()))})
    repeated = {t for t, c in seen.items() if c >= need and not _PAGE_NO.match(t)}
    offset, hits = offsets.most_common(1)[0] if offsets else (None, 0)
    if hits < need:
        offset = None
    if not repeated and offset is None:
        return pages, [], 0
    out, numbered = [], 0
    for no, (lines, idx) in enumerate(zip(split, edges), start=1):
        drop = set()
        for i in idx:
            t = lines[i].strip()
            m = _PAGE_NO.match(t)
            if t in repeated or (offset is not None and m and int(m.group(1)) - no == offset):
                drop.add(i)
                numbered += bool(m)
        out.append("\n".join(ln for i, ln in enumerate(lines) if i not in drop))
    return out, sorted(repeated, key=lambda t: list(seen).index(t)), numbered


def pdf_heading_lines(path: Path, n_pages: int, skip: set[str]) -> list[list[list[str]]] | None:
    """pdfplumber 로 쪽마다 제목 줄 묶음을 찾는다: [쪽][제목][줄 글]. 제목 양식을 못 찾거나 읽기에 실패하면 None.

    본문 양식 = 글자 수가 가장 많은 (크기, 굵기). 제목 후보 양식 = 본문보다 크거나, 본문이 굵지 않을 때 같은 크기의 굵은 글씨.
    후보 중 가장 많은 쪽에 나오는 양식의 절반 이상 쪽에 나오는 것 가운데 가장 큰 양식을 1단계 제목으로 쓴다
    (표지에만 있는 큰 글씨가 모든 쪽의 제목이 되지 않도록). 이어진 제목 줄은 한 제목으로 묶는다.
    첫 1단계 제목이 나오기 전의 쪽(표지)은 그 쪽에서 가장 큰 제목 양식 줄을 제목으로 쓴다.
    """
    try:
        import pdfplumber

        pages: list[list[tuple[str, tuple[float, bool]]]] = []
        weight: Counter = Counter()
        with pdfplumber.open(str(path)) as pdf:
            for page in pdf.pages[:n_pages]:
                rows = []
                for ln in page.extract_text_lines(return_chars=True):
                    chars = [c for c in ln["chars"] if c["text"].strip()]
                    text = nfc(ln["text"]).strip()
                    if not chars or not text or text in skip:
                        continue
                    size = Counter(round(c["size"] * 2) / 2 for c in chars).most_common(1)[0][0]
                    bold = sum(bool(_BOLD.search(c["fontname"])) for c in chars) >= 0.8 * len(chars)
                    weight[(size, bold)] += len(chars)
                    rows.append((text, (size, bold)))
                pages.append(rows)
    except Exception:  # 글꼴 정보는 덤이다. 못 읽으면 예전 규칙으로 간다
        return None
    if not weight:
        return None
    body_size, body_bold = weight.most_common(1)[0][0]

    def is_head(style: tuple[float, bool]) -> bool:
        size, bold = style
        return size > body_size + 0.5 or (bold and not body_bold and size >= body_size - 0.5)

    cover = Counter(st for rows in pages for st in {st for _, st in rows if is_head(st)})
    if not cover:
        return None
    top = max(cover.values())
    level1 = max((st for st, c in cover.items() if c * 2 >= top), key=lambda st: (st[0], st[1]))
    out = []
    before_first = True  # 첫 1단계 제목 전의 쪽(표지 등)은 그 쪽에서 가장 큰 제목 양식을 쓴다
    for rows in pages:
        groups = _style_groups(rows, level1)
        if before_first and not groups:
            heads = [st for _, st in rows if is_head(st)]
            groups = _style_groups(rows, max(heads))[:1] if heads else []
        before_first = before_first and not any(st == level1 for _, st in rows)
        out.append(groups)
    return out


def _style_groups(rows: list[tuple[str, tuple[float, bool]]], style: tuple[float, bool]) -> list[list[str]]:
    """style 인 이어진 줄을 한 제목으로 묶는다. 너무 길면 강조 문단으로 보고 뺀다."""
    groups: list[list[str]] = []
    prev = False
    for text, st in rows:
        if st == style:
            if prev:
                groups[-1].append(text)
            else:
                groups.append([text])
        prev = st == style
    return [g for g in groups if len(" ".join(g)) <= HEADING_GROUP_MAX]


def _key(text: str) -> str:
    return "".join(text.split())


def _find_line(lines: list[str], start: int, text: str) -> int | None:
    """글꼴로 찾은 제목 줄이 pdftotext 의 몇째 줄인지 (공백 무시). pdfplumber 와 줄 나눔이 다르면 앞부분이 같은 줄."""
    k = _key(text)
    for i in range(start, len(lines)):
        li = _key(lines[i])
        if li and (li == k or (min(len(li), len(k)) >= 8 and (li.startswith(k) or k.startswith(li)))):
            return i
    return None


def pdf_sections(pages: list[str], headings: list[list[list[str]]] | None = None) -> list[Section]:
    """쪽마다 구역을 만든다. headings(pdf_heading_lines) 가 있으면 제목 줄에서 나누고 제목을 다음 쪽까지 이어 쓴다."""
    out = []
    current: str | None = None
    for no, page in enumerate(pages, start=1):
        lines = _lines(page)
        if headings is None:
            paras = [Para(p.text) for p in _paras(lines)]
            if not paras:
                continue
            first = paras[0].text.split("\n", 1)[0].strip()
            out.append(Section({"page": no}, first if _looks_like_heading(first) else None, "body", paras))
            continue
        cuts: list[tuple[int, str]] = []
        pos = 0
        for group in headings[no - 1] if no - 1 < len(headings) else []:
            i = _find_line(lines, pos, group[0])
            if i is None:
                continue
            title = " ".join(ln.strip() for ln in lines[i : i + len(group)])
            cuts.append((i, title))
            pos = i + len(group)
        bounds = [(0, current)] + cuts
        for (start, head), (end, _) in zip(bounds, bounds[1:] + [(len(lines), None)]):
            paras = [Para(p.text) for p in _paras(lines[start:end])]
            if paras:
                out.append(Section({"page": no}, head, "body", paras))
        if cuts:
            current = cuts[-1][1]
    return out


_LABEL = re.compile(r"^(?:step|no\.?)?\s*[\d①-⑳ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]{1,3}[.)]?$", re.I)
OVERLAP_SLACK = 0.25  # 겹친 두 상자 중 짧은 쪽 길이의 이 비율까지 겹친 것은 겹치지 않은 것으로 본다
COLUMN_WIDTH_RATIO = 2.0  # 한 줄 안의 단 폭이 이 배율 안이어야 같은 역할이 나란한 단으로 본다
LABEL_REACH_PX = 300  # 번호 상자를 붙일 상자까지의 최대 거리 (1920x1080 기준)


def _split_axis(els: list[dict], axis: int) -> list[list[dict]]:
    """axis(0=가로, 1=세로) 위에서 서로 겹치지 않는 묶음으로 나눈다."""
    groups: list[list[dict]] = []
    end = end_len = 0.0
    for e in sorted(els, key=lambda e: e["box"][axis]):
        lo, hi = e["box"][axis], e["box"][axis] + e["box"][axis + 2]
        if groups and lo < end - OVERLAP_SLACK * min(hi - lo, end_len):
            groups[-1].append(e)
            if hi > end:
                end, end_len = hi, hi - lo
        else:
            groups.append([e])
            end, end_len = hi, hi - lo
    return groups


def _even_columns(row: list[dict]) -> int:
    """줄을 단으로 나눈 수. 단 폭이 COLUMN_WIDTH_RATIO 배 넘게 차이 나면 (항목명 | 내용 같은 줄) 0."""
    cols = _split_axis(row, 0)
    widths = [max(e["box"][0] + e["box"][2] for e in c) - min(e["box"][0] for e in c) for c in cols]
    return len(cols) if len(cols) >= 2 and max(widths) <= COLUMN_WIDTH_RATIO * max(1, min(widths)) else 0


def _merge_column_rows(rows: list[list[dict]]) -> list[list[dict]]:
    """이웃한 줄들이 폭이 비슷한 같은 수의 단으로 나뉘고 합쳐도 그대로면 한 덩어리로 합친다 (번호 줄·소제목 줄·본문 줄 → 단마다 읽기).
    '항목명 | 내용' 이 줄마다 되풀이되는 표 모양은 단 폭이 크게 달라 합치지 않는다 (줄마다 읽기)."""
    out = [rows[0]]
    for row in rows[1:]:
        n_prev, n_row = _even_columns(out[-1]), _even_columns(row)
        if n_prev and n_prev == n_row == _even_columns(out[-1] + row):
            out[-1] = out[-1] + row
        else:
            out.append(row)
    return out


def _xy_cut(els: list[dict]) -> list[dict]:
    """단(세로 빈 띠)을 먼저, 그다음 줄(가로 빈 띠)로 나눠 읽는다. 더 못 나누면 위→아래, 왼쪽→오른쪽.

    예외: 모든 줄이 여러 단에 걸치고 그 줄들이 고른 단으로 합쳐지지 않으면 (항목명 | 내용 이 줄마다 되풀이) 줄마다 읽는다.
    """
    if len(els) <= 1:
        return els
    cols, rows = _split_axis(els, 0), _split_axis(els, 1)
    if len(rows) > 1:
        merged = _merge_column_rows(rows)
        col_of = {id(e): i for i, c in enumerate(cols) for e in c}
        crossing = all(len({col_of[id(e)] for e in r}) >= 2 for r in rows)  # 줄마다 여러 단에 걸침: 항목명 | 내용 표 모양
        if len(cols) <= 1 or (len(merged) > 1 and crossing):
            return [e for g in merged for e in _xy_cut(g)]
    if len(cols) > 1:
        return [e for g in cols for e in _xy_cut(g)]
    return sorted(els, key=lambda e: (e["box"][1], e["box"][0]))


def _overlap(a: dict, b: dict, axis: int) -> float:
    return min(a["box"][axis] + a["box"][axis + 2], b["box"][axis] + b["box"][axis + 2]) - max(a["box"][axis], b["box"][axis])


def _label_target(label: dict, others: list[dict]) -> dict | None:
    """번호 상자가 가리키는 상자: 같은 줄 오른쪽(세로로 가장 많이 겹치는 것) → 바로 아래(가장 가까운 것)."""
    x, y, w, h = label["box"]
    right = [e for e in others if e["box"][0] >= x + w / 2 and e["box"][0] - (x + w) < LABEL_REACH_PX and _overlap(label, e, 1) > 0]
    if right:
        return max(right, key=lambda e: (_overlap(label, e, 1), -e["box"][0]))
    below = [e for e in others if e["box"][1] >= y + h / 2 and e["box"][1] - (y + h) < LABEL_REACH_PX and _overlap(label, e, 0) > 0]
    return min(below, key=lambda e: e["box"][1], default=None)


def reading_order(elements: list[dict]) -> list[dict]:
    """화면 위치 순서. 번호뿐인 상자(01, ①, STEP 1)는 가리키는 상자 바로 앞에 둔다. 위치를 모르는 요소는 원래 순서대로 뒤에 둔다."""
    boxed = [e for e in elements if e.get("box")]
    labels = [e for e in boxed if e["type"] == "text" and _LABEL.match(e["text"].strip())]
    rest = [e for e in boxed if all(e is not lb for lb in labels)]
    attached: dict[int, list[dict]] = {}
    for lb in labels:
        target = _label_target(lb, rest)
        if target is None:
            rest.append(lb)
        else:
            attached.setdefault(id(target), []).append(lb)
    out = []
    for e in _xy_cut(rest):
        out += sorted(attached.get(id(e), []), key=lambda lb: (lb["box"][1], lb["box"][0]))
        out.append(e)
    return out + [e for e in elements if not e.get("box")]


def _chart_text(e: dict) -> str:
    lines = [e["title"]] if e.get("title") else []
    series = e.get("series", [])
    if series:
        lines.append(" | ".join(["항목"] + [s["name"] or "" for s in series]))
        for i, cat in enumerate(e.get("categories", [])):
            vals = [s["values"][i] if i < len(s["values"]) else None for s in series]
            lines.append(" | ".join([str(cat)] + ["" if v is None else f"{v:g}" for v in vals]))
    return "\n".join(lines)


def _element_text(e: dict) -> str:
    if e["type"] == "text":
        return e["text"]
    if e["type"] == "table":
        rows = [" | ".join(c.strip() for c in row) for row in e["rows"]]
        return "\n".join(rows) if any(r.strip(" |") for r in rows) else ""
    if e["type"] == "chart":
        return _chart_text(e)
    if e["type"] == "smartart":
        return "\n".join(e["texts"])
    return ""


def pptx_sections(slides_data: dict) -> list[Section]:
    """media.pptx_parse 결과(data) 로 슬라이드마다 본문 구역과 노트 구역을 만든다.

    요소는 화면 위치 순서로 읽는다. 표는 행마다 ' | ' 로 잇고, 차트는 제목과 항목별 값 표, SmartArt 는 글을 줄마다 쓴다.
    제목: 제목 자리(placeholder) → 가장 위 글 상자.
    """
    out = []
    for slide in slides_data["slides"]:
        no = slide["index"]
        texts = [e for e in slide["elements"] if e["type"] == "text"]
        title = next((e for e in texts if e.get("placeholder") in TITLE_PLACEHOLDERS), None)
        top = title or min(texts, key=lambda e: (e["box"] is None, e["box"][1] if e["box"] else 0), default=None)
        heading = nfc(top["paragraphs"][0]["text"].strip()) if top else None
        paras = [Para(nfc(t)) for e in reading_order(slide["elements"]) if (t := _element_text(e))]
        if paras:
            out.append(Section({"slide": no}, heading or None, "body", paras))
        notes = _paras(_lines(nfc(slide["notes"])))
        if notes:
            out.append(Section({"slide": no}, heading or None, "notes", [Para(p.text) for p in notes]))
    return out


# ---------- 조각 묶기 ----------


def _split_long(p: Para, limit: int) -> list[Para]:
    """문장 끝에서 자른다. 문장 사이 공백은 원문 그대로 두고, 자른 자리의 앞뒤 공백만 뗀다."""
    if len(p.text) <= limit:
        return [p]
    cuts = [0] + [m.end() for m in _SENTENCE_END.finditer(p.text)] + [len(p.text)]
    pieces: list[str] = []
    buf = ""
    for a, b in zip(cuts, cuts[1:]):
        unit = p.text[a:b]
        if buf and len(buf + unit.rstrip()) > limit:
            pieces.append(buf.rstrip())
            buf = ""
        buf += unit
        while len(buf.rstrip()) > limit:  # 문장 하나가 상한보다 길면 상한에서 자른다
            pieces.append(buf[:limit])
            buf = buf[limit:]
    if buf.strip():
        pieces.append(buf.rstrip())
    return [Para(t, p.line) for t in pieces if t.strip()]


def pack(sections: list[Section], limit: int = CHUNK_MAX) -> list[Piece]:
    """구역마다 문단을 limit 자까지 순서대로 묶는다. 줄 번호가 있는 구역은 조각 첫 문단의 줄을 loc 으로 쓴다."""
    out: list[Piece] = []
    for s in sections:
        parts = [q for p in s.paras for q in _split_long(p, limit)]
        group: list[Para] = []

        def flush() -> None:
            if not group:
                return
            loc = {"line": group[0].line} if group[0].line is not None else dict(s.loc)
            out.append(Piece(loc, s.heading, s.origin, "\n\n".join(g.text for g in group)))

        for p in parts:
            if group and sum(len(g.text) + 2 for g in group) + len(p.text) > limit:
                flush()
                group = []
            group.append(p)
        flush()
    return out

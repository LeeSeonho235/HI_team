"""참고 자료(TXT, Markdown, 글이 있는 PDF, PPTX)를 읽어 출처를 가리킬 수 있는 구역(Section)으로 나누고 조각으로 묶는다.

순수 파싱만 한다 (파일 쓰기·LLM 호출 없음). 원문 글자는 고치지 않는다 (줄 끝 공백과 줄바꿈 문자만 정리).
자료 id, 조각 id, 상한, 경고는 pipeline.sources 의 몫이다.

조각 나누기:
  - 구역 경계에서는 항상 끊는다. MD 는 `#`~`######` 제목 줄, TXT 는 제목처럼 보이는 줄, PDF 는 쪽, PPTX 는 슬라이드(본문/노트).
  - 구역 안에서는 빈 줄로 문단을 나누고, 순서대로 CHUNK_MAX 자까지 묶는다 (문단 사이는 빈 줄 하나).
  - CHUNK_MAX 자를 넘는 문단은 문장 끝(. ? ! 뒤 공백)에서 자르고, 그래도 긴 문장은 CHUNK_MAX 자에서 자른다.
  - MD·TXT 의 제목 줄은 조각 글에 넣지 않고 heading 에 둔다. PDF·PPTX 는 글을 그대로 두고 heading 은 이름표로만 쓴다.
"""

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

CHUNK_MAX = 800
HEADING_MAX = 40  # TXT·PDF 에서 제목으로 볼 줄의 최대 길이
PDF_TIMEOUT_S = 30

_MD_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^[ \t]*(```|~~~)")
_SENTENCE_END = re.compile(r"(?<=[.?!])\s+")
_NOT_HEADING_END = tuple(".?!,:;…。")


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
        return text.replace("\r\n", "\n").replace("\r", "\n"), enc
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
    pages = r.stdout.decode("utf-8", "replace").replace("\r\n", "\n").split("\f")
    return pages[:last], total


def pdf_sections(pages: list[str]) -> list[Section]:
    out = []
    for no, page in enumerate(pages, start=1):
        paras = [Para(p.text) for p in _paras(_lines(page))]
        if not paras:
            continue
        first = paras[0].text.split("\n", 1)[0].strip()
        out.append(Section({"page": no}, first if _looks_like_heading(first) else None, "body", paras))
    return out


def pptx_sections(slides_data: dict) -> list[Section]:
    """media.pptx_parse 결과(data) 로 슬라이드마다 본문 구역과 노트 구역을 만든다. 표는 행마다 ' | ' 로 잇는다."""
    out = []
    for slide in slides_data["slides"]:
        no = slide["index"]
        texts = [e for e in slide["elements"] if e["type"] == "text"]
        top = min(texts, key=lambda e: (e["box"] is None, e["box"][1] if e["box"] else 0), default=None)
        heading = top["paragraphs"][0]["text"].strip() if top else None
        paras = []
        for e in slide["elements"]:
            if e["type"] == "text":
                paras.append(Para(e["text"]))
            elif e["type"] == "table":
                rows = [" | ".join(c.strip() for c in row) for row in e["rows"]]
                if any(r.strip(" |") for r in rows):
                    paras.append(Para("\n".join(rows)))
        if paras:
            out.append(Section({"slide": no}, heading or None, "body", paras))
        notes = _paras(_lines(slide["notes"]))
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

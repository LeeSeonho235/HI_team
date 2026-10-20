"""슬라이드 -> 씬 입력 변환: python -m pipeline.slides_to_scenes <slides.json> --out <dir>

입력: pipeline.import_ 가 만든 slides.json
출력: <out>/scenes_input.json (pipeline.script_gen 입력 형식) + <out>/plan.json (슬라이드별 처리 기록, 슬라이드 본문 없음)

규칙 기반이 기본이다 (외부 호출 0회). --llm real 은 "후보 번호 고르기"에만 쓴다:
키워드 후보(원문의 부분 문자열)를 규칙이 만들고, 후보가 필요한 개수보다 많은 경우에만 LLM 이 번호를 고른다.
LLM 은 문장을 쓰지 않으므로 원문에 없는 말이 섞일 수 없다.

코드로 강제하는 것:
  - 모든 키워드는 슬라이드 텍스트나 발표자 노트의 부분 문자열이다 (공백 정규화 후). 어기면 그 슬라이드를 건너뛴다.
  - 씬은 script_gen.validate_slides 를 통과해야 한다 (bullets 1~4개, 각 15자 이내). 어기면 그 슬라이드를 건너뛴다.

글머리는 있는 만큼 쓴다 (한 씬 최대 4개, 5개 이상이면 균형 있게 나눈다). 개수를 맞추려고 문장에서 채우거나
앞 씬의 항목을 되풀이하지 않는다. 문단형 슬라이드(글머리가 없는 한 문단)만 문장에서 최대 3개를 고른다.
"""

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel

from core.config import get_settings
from media.images import ALLOWED_EXTS, ImageRefError, copy_into, resolve_in
from media.templates import DEFAULT_TEMPLATE, MAX_ITEMS, MAX_LABEL_CHARS, TEMPLATES
from pipeline.script_gen import (
    DEFAULT_MAX_SCENES,
    MAX_BULLET_CHARS,
    ScriptInputError,
    split_sentences,
    validate_slides,
)
from providers.base import LLMProvider
from providers.factory import get_llm
from providers.llm.claude import LLMError, LLMResponseError

PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "keywords.md"

# 도형(내용 없는 shape)이 이 개수 이상이면 복잡한 도형 슬라이드로 보고 건너뛴다.
# 주의: 샘플 두 개에 맞춘 약한 신호다 (good_deck 정상 슬라이드 최대 8개, bad_deck 5번 11개). 실제 PPT 로 다시 맞출 것.
SKIP_EMPTY_SHAPE_THRESHOLD = 10

# 문단형 슬라이드(글머리 없는 한 문단)에서 문장 후보로 만드는 글머리의 최대 개수
PROSE_MAX_ITEMS = 3
# 쓸 만한 그림의 기준. 주의: 샘플 한 개(ch8)에 맞춘 약한 신호다. 실제 PPT 로 다시 맞출 것.
IMAGE_MIN_SHORT_PX = 120  # 짧은 변이 이보다 작으면 image_too_small_side (가로로 긴 다이어그램을 버리지 않도록 낮춤)
IMAGE_MIN_AREA_RATIO = 0.08  # 슬라이드 면적 대비 표시 면적이 이보다 작으면 image_too_small_area
IMAGE_LOGO_MIN_SLIDES = 3  # 같은 바이트가 이 장수 이상에 나오면 로고로 보고 제외
IMAGE_MAX_CAPTIONS = 3  # image_focus 캡션 최대 개수 (항목이 더 많으면 pick_even 으로 고름)
# 본문·노트가 없는 그림만 있는 씬의 분량 (실호출 결과로 조정할 것)
IMAGE_ONLY_TARGET_CHARS = {"intro": 100, "body": 60, "outro": 100}
IMAGE_TEMPLATE = "image_focus"
# section_title 씬 (표지, title_only 구분 슬라이드). 렌더러의 어두운 템플릿이며 항목이 없다.
DIVIDER_TEMPLATE = "section_title"
COVER_TITLE_MAX_CHARS = 30  # 표지 title 이 이보다 길면 옛 동작(첫 본문 씬 source_text 에 합침)
SECTION_TITLE_TARGET_CHARS = {"first": 100, "other": 60}  # 분량: 첫 씬이면 first, 아니면 other (실호출 결과로 조정할 값)
SECTION_TITLE_SKIP_CODES = ("no_text", "greeting_only", "trailing_divider_skipped", "cover_only")
CANVAS = (1920, 1080)

# 템플릿 선택 (결정적 규칙, LLM 없음). 우선순위: image_focus > steps > cards > title_bullets
STEPS_TITLE_KEYWORDS = ("단계", "순서", "과정", "절차")  # 제목에 있으면 steps 후보 (오탐 가능: 교육과정, 과정 소개 등. 이유 코드로 분리 기록)
CARDS_SHORT_MAX_CHARS = 10  # 줄이지 않은 원문이 이 이하이면 짧은 항목
CARDS_SHORT_MIN_ITEMS = 3
STEPS_MIN_ITEMS, STEPS_MAX_ITEMS = TEMPLATES["steps"].min_items, TEMPLATES["steps"].max_items
SWAPPABLE = ("title_bullets", "cards")  # 연속 방지 후처리가 서로 바꿀 수 있는 템플릿
RUN_LIMIT = 3  # 같은 템플릿이 이만큼 연달아 나오면 안 된다

# 임시 휴리스틱(PR E 의 code 템플릿이 생기면 대체): 코드로 보이는 문단이 많은 슬라이드는 키워드로 줄이면 뜻이 깨지므로 건너뛴다.
# 샘플 PPT 에 코드 슬라이드가 없어 합성 슬라이드로만 검증했다. 기준값은 보수적으로(오탐보다 미탐을 택함) 잡았다.
CODE_MIN_UNITS = 3  # 코드 단위가 이 개수 이상이고
CODE_MIN_RATIO = 0.5  # 본문 전체 단위 중 비율이 이 이상이면 code_slide

TARGET_CHARS = {"intro": 230, "body": 200, "outro": 230}
COVER_MAX_ELEMENTS = 3
COVER_MAX_CHARS = 120
MAX_TITLE_CHARS = 80
LLM_CANDIDATE_LIMIT = 12

# 보조 항목 접두어. 해당 항목이 키워드가 되면 plan.json 에 경고(개수)만 남기고 제외하지는 않는다.
AUX_PREFIXES = ("참고:", "참고)", "※", "예:", "예)", "예시:", "예시)", "주의:", "주:", "Tip:", "Note:", "NOTE:", "cf.")

# 마지막 인사 문장 (짧은 문장만 대상). 해당 문장은 source_text 에서 뺀다.
GREETING_RE = re.compile(r"감사합니다|고맙습니다|질문 ?(있|받)|경청")
GREETING_MAX_CHARS = 30

_LABEL_RE = re.compile(r"^\s*SECTION\s*\d+\s*(?:[·•:\-–—.]\s*(.*))?$", re.IGNORECASE)
_LEADING_NUMBER = re.compile(r"^\d+\s+")
# 번호 목록 접두어: "1." "1)" "①" "Step 1". 구분 기호가 없는 "2026 매출" 같은 숫자는 번호로 보지 않는다.
_NUM_PREFIX = re.compile(r"^\s*(?:\d+\s*[.)]|[①-⑳]|step\s*\d+\s*[.:)]?)\s*", re.IGNORECASE)
_SEG_SPLIT = re.compile(r"[:：(（\[,，;；.。!?！？]")
_PREDICATE_END = ("다", "요", "함", "음", "임", "됨", "죠")
_PARTICLES = ("으로써", "으로", "에서", "에게", "까지", "부터", "보다", "처럼", "마다")
_PLACEHOLDER = re.compile(r"\{\{([A-Z0-9]+)\}\}")
_CODE_PREFIX = ("#include", "#define", "#ifdef", "#ifndef", "#pragma")
_CODE_CALL = re.compile(r"[A-Za-z_]\w*\s*\([^)]*\)\s*[;{]\s*$")  # 함수 호출·정의 모양: name(...) 뒤에 ; 또는 {


class SlidesInputError(ValueError):
    """입력 JSON 이 slides.json 형식이 아님, 또는 변환된 씬이 없음."""


class SectionTitleInvariantError(RuntimeError):
    """section_title 씬이 마지막에 남았다. 변환 규칙의 버그이므로 입력 오류가 아니다."""


class SlidesLimitError(ValueError):
    """LLM 호출 상한 초과. 호출하지 않았다."""


class PicksOut(BaseModel):
    picks: list[int]


# ---------------------------------------------------------------- 텍스트 도구


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def split_aux(text: str) -> tuple[bool, str]:
    """(보조 항목 여부, 접두어를 뗀 나머지)."""
    t = norm(text).replace("：", ":")
    for p in AUX_PREFIXES:
        if t.startswith(p):
            return True, t[len(p) :].strip()
    return False, norm(text)


def shorten(text: str, limit: int = MAX_BULLET_CHARS) -> tuple[str, str]:
    """(키워드, 방법). 키워드는 항상 정규화한 원문의 연속 부분 문자열이다.

    방법: as_is | before_punct | tail_window | hard_cut
    """
    t = norm(text)
    if len(t) <= limit:
        return t, "as_is"
    segs = [s.strip() for s in _SEG_SPLIT.split(t)]
    seg = next((s for s in segs if len(s) >= 2), t)
    if len(seg) <= limit:
        return seg, "before_punct"
    words = seg.split(" ")
    if len(words) > 1 and words[-1].endswith(_PREDICATE_END):
        words = words[:-1]
    last = words[-1]
    for p in _PARTICLES:
        if last.endswith(p) and len(last) - len(p) >= 2:
            words[-1] = last[: -len(p)]
            break
    acc: list[str] = []
    for w in reversed(words):
        if len(" ".join([w, *acc])) > limit:
            break
        acc.insert(0, w)
    out = " ".join(acc)
    if len(out) >= 2:
        return out, "tail_window"
    return words[-1][:limit] if len(words[-1]) >= 2 else t[:limit], "hard_cut"


def sentence_phrase(sentence: str) -> tuple[str, str]:
    return shorten(sentence.strip().rstrip(".!?。！？ "))


def strip_greetings(text: str) -> tuple[str, int]:
    """짧은 인사 문장을 뺀 텍스트와 뺀 문장 수."""
    kept, removed = [], 0
    for s in split_sentences(norm(text)):
        if len(s) <= GREETING_MAX_CHARS and GREETING_RE.search(s):
            removed += 1
        else:
            kept.append(s)
    return " ".join(kept), removed


def section_key(name: str) -> str:
    """섹션 이름 정규화 키: 모든 공백 제거 + NFC + 영문 소문자. 구두점은 지우지 않는다."""
    return unicodedata.normalize("NFC", re.sub(r"\s+", "", name)).lower()


def normalize_sections(scenes: list[dict], owner: list[tuple["SlideOutcome", int]]) -> None:
    """키가 같은 section 은 그 키가 처음 나온 문자열로 통일한다 (convert_deck 이 전체를 분석한 뒤 한 번 호출).

    표지 씬은 제외한다. 직접 쓴 입력 JSON(script_gen, lecture)에는 적용하지 않는다. 바뀐 씬 수는 슬라이드 결과의 section_merged 에 센다.
    """
    shown: dict[str, str] = {}
    for sc, (oc, _) in zip(scenes, owner, strict=True):
        if oc.cover:  # 표지는 자기 제목이 section 이며 정규화 대상이 아니다
            continue
        name = shown.setdefault(section_key(sc["section"]), sc["section"])
        if name != sc["section"]:
            sc["section"] = name
            oc.section_merged += 1


def pick_even(n_pool: int, need: int) -> list[int]:
    if n_pool <= need:
        return list(range(n_pool))
    if need == 1:
        return [0]
    return [round(i * (n_pool - 1) / (need - 1)) for i in range(need)]


def _cluster(values: list[float], tol: float) -> list[int]:
    """값마다 군집 번호를 돌려준다 (정렬 기준 간격이 tol 을 넘으면 새 군집)."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ids = [0] * len(values)
    cid = 0
    for k, i in enumerate(order):
        if k and values[i] - values[order[k - 1]] > tol:
            cid += 1
        ids[i] = cid
    return ids


# ---------------------------------------------------------------- 프롬프트, LLM 후보 고르기


def _load_sections() -> dict[str, str]:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in PROMPT_PATH.read_text(encoding="utf-8").splitlines():
        m = re.fullmatch(r"<!-- (\S+) -->", line.strip())
        if m:
            current = m.group(1)
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    return {k: "\n".join(v).strip() for k, v in sections.items()}


def _fill(template: str, values: dict[str, str]) -> str:
    return _PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), template)


def build_prompts(title: str, phrases: list[str], need: int) -> tuple[str, str]:
    sec = _load_sections()
    vals = {
        "NEED": str(need),
        "COUNT": str(len(phrases)),
        "TITLE": title,
        "CANDIDATES": "\n".join(f"{i}. {p}" for i, p in enumerate(phrases, start=1)),
    }
    return "\n\n".join([sec["system"], _fill(sec["rules"], vals)]), _fill(sec["user"], vals)


class Chooser:
    """후보 어구에서 need 개를 고른다. 규칙(고르게 간격)이 기본, LLM 이 있으면 번호만 고른다.

    후보가 need 개 이하면 고를 것이 없으므로 호출하지 않는다 (eligible 로 세지 않는다).
    dry=True 이면 호출 없이 eligible 만 센다 (호출 상한 검사용).
    """

    def __init__(self, llm: LLMProvider | None = None, dry: bool = False) -> None:
        self.llm, self.dry = llm, dry
        self.eligible = 0
        self.calls = 0

    def choose(self, title: str, phrases: list[str], need: int) -> tuple[list[int], str]:
        rule = pick_even(len(phrases), need)
        if len(phrases) <= need:
            return rule, "rule"
        self.eligible += 1
        if self.llm is None or self.dry:
            return rule, "rule"
        cands = phrases[:LLM_CANDIDATE_LIMIT]
        system, user = build_prompts(title, cands, need)
        self.calls += 1
        try:
            picks = self.llm.generate_json(system, user, PicksOut).picks
        except LLMResponseError:
            return rule, "llm_fallback"
        idx = [p - 1 for p in picks]
        if len(idx) != need or len(set(idx)) != need or any(not 0 <= i < len(cands) for i in idx):
            return rule, "llm_fallback"
        return sorted(idx), "llm"


# ---------------------------------------------------------------- 슬라이드 분석


@dataclass
class Item:
    kw_source: str  # 키워드를 뽑을 원문
    parts: list[str]  # source_text 에 들어갈 원문 조각 (요소·문단 단위, 서로 이어 붙이지 않고 따로 검사한다)
    origin: str = "bullet"  # bullet | para | column | row | prose  (항목이 나온 배치. 템플릿 선택에 쓴다)
    auto_num: bool = False  # PPT 자동 번호 글머리

    @property
    def detail(self) -> str:
        return " ".join(self.parts)


@dataclass
class SlideOutcome:
    index: int
    action: str = "converted"  # converted | skipped | merged_into_intro
    reason: str | None = None
    scenes: list[dict] = field(default_factory=list)  # section,title,bullets,source_text
    reasons: list[str] = field(default_factory=list)  # 씬마다 템플릿 선택 이유 코드 (본문 없음)
    adjust: list[str | None] = field(default_factory=list)  # 씬마다 후처리 조정: swap_run | split_alternate | None
    ordered: bool = False  # 번호·순서 신호가 있는 슬라이드 (후처리가 cards 로 바꾸지 않는다)
    warnings: list[dict] = field(default_factory=list)
    shortened: list[dict] = field(default_factory=list)
    notes_used: bool = False
    cover_text: str = ""
    image: dict | None = None  # 그림 분류 개수 (plan.json 용, 숫자만)
    section_merged: int = 0  # 섹션 이름 정규화로 section 문자열이 바뀐 씬 수 (plan.json 용)
    cover: bool = False  # 표지 section_title 씬 (섹션 정규화와 SECTION 번호에서 제외)
    section_deferred: bool = False  # title_only 구분 씬: section 을 다음 씬의 section 으로 채운다 (자기 제목은 section 이 아니다)

    def skip(self, reason: str, **warn: int) -> "SlideOutcome":
        self.action, self.reason, self.scenes = "skipped", reason, []
        self.reasons, self.adjust = [], []
        if warn:
            self.warnings.append({"code": reason, **warn})
        return self


@dataclass
class _Para:
    text: str
    bullet: bool
    level: int
    kind: str | None = None  # 글머리 종류: char | autonum | blip
    font_pt: float | None = None


@dataclass
class _El:
    x: float
    y: float
    paras: list[_Para]

    @property
    def text(self) -> str:
        return norm(" ".join(p.text for p in self.paras))


def _cover_title_index(paras: list[_Para]) -> int:
    """표지 title 문단: font_pt 가 가장 큰 문단, 크기가 같으면 첫 문단, font_pt 가 None 인 문단은 크기를 아는 문단 뒤."""
    return min(range(len(paras)), key=lambda i: (paras[i].font_pt is None, -(paras[i].font_pt or 0), i))


def _paragraphs(e: dict) -> list[_Para]:
    out = []
    for p in e.get("paragraphs") or []:
        t = norm(p.get("text", ""))
        if t:
            pt = p.get("font_pt")
            out.append(_Para(t, bool(p.get("bullet")), int(p.get("level") or 0), p.get("bullet_kind"),
                             float(pt) if isinstance(pt, (int, float)) and not isinstance(pt, bool) else None))
    if not out and norm(e.get("text", "")):
        out.append(_Para(norm(e["text"]), False, 0))
    return out


def _extract_items(body: list[_El]) -> tuple[list[Item], list[str], bool]:
    """(항목, 항목이 아닌 문장들, 문단형 여부)."""
    if any(p.bullet for el in body for p in el.paras):
        items: list[Item] = []
        extras: list[str] = []
        for el in body:
            for p in el.paras:
                if p.bullet and p.level == 0 or (p.bullet and not items):
                    items.append(Item(p.text, [p.text], "bullet", p.kind == "autonum"))
                elif p.bullet:
                    items[-1].parts.append(p.text)
                else:
                    extras.append(p.text)
        return items, extras, False
    if len(body) == 1:
        paras = body[0].paras
        if len(paras) >= 2:
            return [Item(p.text, [p.text], "para") for p in paras], [], False
        text = paras[0].text
        if len(split_sentences(text)) >= 2:
            return [Item(text, [text], "prose")], [], True
        return [Item(text, [text], "para")], [], False
    xs = _cluster([el.x for el in body], 30)
    if len(set(xs)) >= 3:  # 카드(열) 배치: 열마다 항목 하나, 첫 줄이 제목
        cols: dict[int, list[_El]] = {}
        for el, c in zip(body, xs, strict=True):
            cols.setdefault(c, []).append(el)
        items = []
        for c in sorted(cols, key=lambda c: min(e.x for e in cols[c])):
            els = sorted(cols[c], key=lambda e: e.y)
            items.append(Item(els[0].text, [e.text for e in els], "column"))
        return items, [], False
    ys = _cluster([el.y for el in body], 25)  # 행 배치: 행마다 항목 하나, 왼쪽 요소가 제목
    rows: dict[int, list[_El]] = {}
    for el, r in zip(body, ys, strict=True):
        rows.setdefault(r, []).append(el)
    items = []
    for r in sorted(rows, key=lambda r: min(e.y for e in rows[r])):
        els = sorted(rows[r], key=lambda e: e.x)
        head = next((h for h in (_LEADING_NUMBER.sub("", e.text) for e in els) if h), els[0].text)
        items.append(Item(head, [e.text for e in els], "row"))
    return items, [], False


@dataclass
class PictureReport:
    """슬라이드 그림 분류 결과. 개수만 plan.json 에 남는다."""

    total: int = 0
    unsupported: int = 0  # 허용 형식(png/jpg/jpeg/gif/webp) 밖: emf, wmf, bmp, tiff, svg ...
    missing: int = 0  # 파일이 없거나 크기 정보가 없음
    logo: int = 0  # 같은 바이트가 IMAGE_LOGO_MIN_SLIDES 장 이상에 반복
    small_side: int = 0
    small_area: int = 0
    candidates: list[dict] = field(default_factory=list)  # 쓸 만한 그림: path, area, pixels, order

    @property
    def not_usable(self) -> int:
        return self.missing + self.logo + self.small_side + self.small_area

    @property
    def chosen(self) -> dict | None:
        if not self.candidates:
            return None
        return max(self.candidates, key=lambda c: (c["area"], c["pixels"], -c["order"]))

    def counts(self) -> dict:
        return {
            "pictures": self.total,
            "usable": len(self.candidates),
            "unsupported_image_format": self.unsupported,
            "image_file_missing": self.missing,
            "image_repeated_logo": self.logo,
            "image_too_small_side": self.small_side,
            "image_too_small_area": self.small_area,
        }


def _file_sha(base_dir: Path | None, path: str) -> str | None:
    if base_dir is None:
        return None
    try:
        return hashlib.sha256(resolve_in(base_dir, {"path": path}).read_bytes()).hexdigest()
    except (ImageRefError, OSError):
        return None


def _display_ratio(e: dict, slide_size: dict | None) -> float | None:
    """슬라이드 면적 대비 그림 표시 면적. box(1920x1080 기준)가 없으면 display_size_emu 로 대신한다."""
    ss = slide_size or {}
    cw, ch = (ss.get("canvas") or CANVAS)[:2]
    box = e.get("box")
    if isinstance(box, list) and len(box) == 4:
        return max(box[2], 0) * max(box[3], 0) / (cw * ch)
    disp, w, h = e.get("display_size_emu"), ss.get("width_emu"), ss.get("height_emu")
    if isinstance(disp, list) and len(disp) == 2 and w and h:
        return disp[0] * disp[1] / (w * h)
    return None


def classify_pictures(
    elements: list[dict], *, base_dir: Path | None, repeated: frozenset[str] | set[str], slide_size: dict | None
) -> PictureReport:
    """그림을 쓸 만한 것과 아닌 것으로 나눈다. 사유는 한 그림에 하나만 센다: 형식 -> 파일 -> 로고 -> 짧은 변 -> 면적."""
    rep = PictureReport()
    for order, e in enumerate(el for el in elements if el.get("type") == "image"):
        rep.total += 1
        path = str(e.get("path") or "")
        if Path(path).suffix[1:].lower() not in ALLOWED_EXTS:
            rep.unsupported += 1
            continue
        digest = _file_sha(base_dir, path)
        px = e.get("pixel_size")
        if digest is None or not (isinstance(px, list) and len(px) == 2 and all(isinstance(v, int) and v > 0 for v in px)):
            rep.missing += 1
            continue
        if digest in repeated:
            rep.logo += 1
            continue
        if min(px) < IMAGE_MIN_SHORT_PX:
            rep.small_side += 1
            continue
        area = _display_ratio(e, slide_size)
        if area is None or area < IMAGE_MIN_AREA_RATIO:
            rep.small_area += 1
            continue
        rep.candidates.append({"path": path, "area": area, "pixels": px[0] * px[1], "order": order})
    return rep


def repeated_hashes(data: dict, base_dir: Path | None) -> set[str]:
    """같은 바이트가 IMAGE_LOGO_MIN_SLIDES 장 이상의 슬라이드에 나오는 그림의 해시 (로고)."""
    seen: dict[str, set[int]] = {}
    for slide in data.get("slides") or []:
        for e in slide.get("elements") or []:
            if e.get("type") == "image":
                digest = _file_sha(base_dir, str(e.get("path") or ""))
                if digest:
                    seen.setdefault(digest, set()).add(int(slide.get("index", 0)))
    return {h for h, slides in seen.items() if len(slides) >= IMAGE_LOGO_MIN_SLIDES}


def balanced_sizes(n: int, limit: int = MAX_ITEMS) -> list[int]:
    """n개를 씬당 limit 개 이하로, 크기가 고르게 나눈다 (큰 묶음이 앞). 5 -> [3, 2], 7 -> [4, 3], 9 -> [3, 3, 3]."""
    groups = -(-n // limit)
    base, extra = divmod(n, groups)
    return [base + 1 if i < extra else base for i in range(groups)]


def code_units(text: str) -> int:
    """문단 하나가 코드로 보이는 정도: 0 이면 일반 문장. 줄바꿈이 사라져 한 문단에 합쳐진 코드는 ';' 개수만큼 센다."""
    t = text.strip()
    if t.count(";") >= 2:
        return t.count(";")
    if t.startswith(_CODE_PREFIX) or t.endswith((";", "{", "}")) or t.startswith("}") or _CODE_CALL.search(t):
        return 1
    return 1 if "{" in t and "}" in t else 0


def looks_like_code(paras: list[_Para]) -> tuple[bool, int, int]:
    """(코드 슬라이드로 볼지, 코드 단위 수, 일반 문단 수)."""
    units = [code_units(p.text) for p in paras]
    code = sum(units)
    other = sum(1 for u in units if u == 0)
    total = code + other
    return code >= CODE_MIN_UNITS and total > 0 and code / total >= CODE_MIN_RATIO, code, other


def strip_number_prefix(text: str) -> tuple[str, bool]:
    """번호 접두어("1." "①" "Step 1")를 뗀다. 뗀 결과가 비면 원문 그대로. (결과, 뗐는지)"""
    rest = _NUM_PREFIX.sub("", text, count=1).strip()
    return (rest, True) if rest and rest != text.strip() else (text, False)


def choose_template(title: str, items: list[Item], prose: bool) -> tuple[str, str, bool]:
    """(템플릿, 이유 코드, 순서형 여부). 그림이 없는 슬라이드용 결정적 규칙. 우선순위: steps > cards > title_bullets.

    이유 코드: numbered_auto | numbered_prefix | title_keyword (steps), columns | short_items (cards), default.
    순서형(ordered): 번호·순서 신호가 하나라도 있으면 True. steps 가 되지 못한 순서형은 후처리가 cards 로 바꾸지 않는다.
    """
    n = len(items)
    if prose or n == 0:
        return DEFAULT_TEMPLATE, "default", False
    auto = sum(it.auto_num for it in items) >= 2
    prefix = sum(strip_number_prefix(norm(split_aux(it.kw_source)[1] or it.kw_source))[1] for it in items) >= 2
    keyword = any(k in title for k in STEPS_TITLE_KEYWORDS)
    ordered = auto or prefix or keyword
    if STEPS_MIN_ITEMS <= n <= STEPS_MAX_ITEMS and ordered:
        return "steps", "numbered_auto" if auto else "numbered_prefix" if prefix else "title_keyword", True
    if ordered:
        return DEFAULT_TEMPLATE, "default", True
    if all(it.origin == "column" for it in items) and n >= 2:
        return "cards", "columns", False
    if (
        CARDS_SHORT_MIN_ITEMS <= n <= TEMPLATES["cards"].max_items
        and all(not split_aux(it.kw_source)[0] and len(norm(it.kw_source)) <= CARDS_SHORT_MAX_CHARS for it in items)
    ):
        return "cards", "short_items", False
    return DEFAULT_TEMPLATE, "default", False


def analyze_slide(
    slide: dict,
    *,
    is_first: bool,
    chooser: Chooser,
    base_dir: Path | None = None,
    repeated: frozenset[str] | set[str] = frozenset(),
    slide_size: dict | None = None,
) -> SlideOutcome:
    out = SlideOutcome(index=int(slide["index"]))
    stats = slide.get("stats") or {}
    elements = slide.get("elements") or []
    empty_shapes = int(stats.get("empty_shape_count", 0))
    tables = sum(1 for e in elements if e.get("type") == "table") or int(stats.get("table_count", 0))
    images = sum(1 for e in elements if e.get("type") == "image") or int(stats.get("image_count", 0))
    if empty_shapes >= SKIP_EMPTY_SHAPE_THRESHOLD:
        return out.skip("complex_shapes", empty_shape_count=empty_shapes, threshold=SKIP_EMPTY_SHAPE_THRESHOLD)
    if tables:
        return out.skip("table_slide")

    texts = sorted(
        (e for e in elements if e.get("type") == "text" and norm(e.get("text", ""))),
        key=lambda e: (e["box"][1], e["box"][0]),
    )
    label_name: str | None = None
    rest = []
    for e in texts:
        m = _LABEL_RE.match(norm(e["text"])) if label_name is None else None
        if m and len(_paragraphs(e)) == 1:
            label_name = (m.group(1) or "").strip()
        else:
            rest.append(e)

    # 표지: 첫 슬라이드, 글머리 없고 짧은 텍스트 1~3개 -> section_title 씬 (label 없음, 그림은 쓰지 않는다).
    # title 이 너무 길면 옛 동작: 씬을 만들지 않고 텍스트를 첫 본문 씬의 source_text 앞에 합친다 (merged_into_intro)
    all_paras = [p for e in rest for p in _paragraphs(e)]
    if (
        is_first
        and 1 <= len(rest) <= COVER_MAX_ELEMENTS
        and not any(p.bullet for p in all_paras)
        and sum(len(p.text) for p in all_paras) <= COVER_MAX_CHARS
    ):
        if images:  # 표지는 그림을 무시한다 (표지 그림은 쓰지 않고 개수만 남김)
            out.warnings.append({"code": "cover_image_ignored", "count": images})
        t_i = _cover_title_index(all_paras)
        title = all_paras[t_i].text
        parts = [p.text if p.text[-1] in ".!?。！？" else p.text + "." for p in all_paras]
        if len(title) > COVER_TITLE_MAX_CHARS:
            out.warnings.append({"code": "cover_title_too_long", "chars": len(title)})
            out.action, out.reason = "merged_into_intro", "cover"
            out.cover_text = " ".join(parts)
            return out
        notes_clean, n_removed = strip_greetings(slide.get("notes") or "")
        if n_removed:
            out.warnings.append({"code": "greeting_removed_notes", "count": n_removed})
        notes_sents = split_sentences(notes_clean)
        out.reason, out.cover, out.notes_used = "cover", True, bool(notes_sents)
        out.scenes.append(
            {"section": title, "title": title, "template": DIVIDER_TEMPLATE, "bullets": [],
             "source_text": " ".join([*notes_sents, *(q for i, q in enumerate(parts) if i != t_i)])}
        )  # fmt: skip
        out.reasons.append("cover")
        out.adjust.append(None)
        return out

    # 그림 분류: 쓸 만한 그림이 있으면 image_focus 씬이 된다
    pics = classify_pictures(elements, base_dir=base_dir, repeated=repeated, slide_size=slide_size)
    if pics.total:
        out.image = pics.counts()
        if pics.unsupported:
            out.warnings.append({"code": "unsupported_image_format", "count": pics.unsupported})
        if pics.not_usable:
            out.warnings.append({"code": "image_not_usable", "count": pics.not_usable})
        if len(pics.candidates) > 1:
            out.warnings.append({"code": "extra_images_dropped", "count": len(pics.candidates) - 1})

    title_el = rest[0] if rest else None
    title_paras = _paragraphs(title_el) if title_el else []
    if title_el is None or len(title_paras) != 1 or title_paras[0].bullet or len(title_paras[0].text) > MAX_TITLE_CHARS:
        return out.skip("no_title" if texts else "no_text")
    title = title_paras[0].text

    # 본문: 인사 문장 제거, 장식(2자 이하) 제거
    greetings = 0
    body: list[_El] = []
    for e in rest[1:]:
        paras: list[_Para] = []
        for p in _paragraphs(e):
            if p.bullet:
                if len(p.text) <= GREETING_MAX_CHARS and GREETING_RE.search(p.text):
                    greetings += 1
                    continue
                paras.append(p)
            else:
                cleaned, n = strip_greetings(p.text)
                greetings += n
                if cleaned:
                    paras.append(_Para(cleaned, False, p.level))
        el = _El(e["box"][0], e["box"][1], paras)
        if paras and len(el.text) > 2:
            body.append(el)
    if greetings:
        out.warnings.append({"code": "greeting_removed", "count": greetings})
    divider = not body and pics.chosen is None  # 제목만 있는 슬라이드 -> section_title 구분 씬
    if divider and (greetings or (len(title) <= GREETING_MAX_CHARS and GREETING_RE.search(title))):
        return out.skip("greeting_only")
    is_code, code_n, other_n = looks_like_code([p for e in body for p in e.paras])
    if is_code:
        return out.skip("code_slide", code_units=code_n, other_paragraphs=other_n)

    items, extras, prose = _extract_items(body) if body else ([], [], False)

    # 노트: 발표자 노트는 source_text 에 우선 반영 (분할된 씬에는 문장 단위로 순서대로 나눈다)
    notes_clean, n_removed = strip_greetings(slide.get("notes") or "")
    if n_removed:
        out.warnings.append({"code": "greeting_removed_notes", "count": n_removed})
    notes_sents = split_sentences(notes_clean)

    section = (label_name or "").strip() or title  # 구분 씬의 section 은 convert_deck 이 다음 씬의 것으로 바꾼다 (아래 divider)
    corpus = [norm(e.get("text", "")) for e in elements if e.get("type") == "text"] + [norm(slide.get("notes") or "")]
    if divider:  # source_text 는 노트. label 은 convert_deck 이 붙인다. 뒤따르는 슬라이드의 section 은 바꾸지 않는다
        out.notes_used, out.section_deferred = bool(notes_sents), not (label_name or "").strip()
        out.scenes.append(
            {"section": section, "title": title, "template": DIVIDER_TEMPLATE, "bullets": [],
             "source_text": " ".join(notes_sents)}
        )  # fmt: skip
        out.reasons.append("title_only")
        out.adjust.append(None)
        return _enforce(out, corpus)
    if pics.chosen is not None:
        return _image_scene(
            out, pics.chosen, title=title, section=section, items=items, extras=extras, prose=prose,
            notes_sents=notes_sents, corpus=corpus,
        )  # fmt: skip

    template, reason, out.ordered = choose_template(title, items, prose)

    # 씬 묶음: 문단형은 한 씬, 그 외는 항목 수만큼 (씬당 최대 4개, 넘으면 균형 있게 나눈다)
    if prose:
        groups: list[list[Item]] = [[]]
        sent_source = split_sentences(items[0].parts[0])
    else:
        groups, pos = [], 0
        for size in balanced_sizes(len(items)):
            groups.append(items[pos : pos + size])
            pos += size
        sent_source = []
    n = len(groups)

    aux_count = from_sentences = 0
    selected_by: set[str] = set()
    for gi, group in enumerate(groups):
        chunk = notes_sents[gi * len(notes_sents) // n : (gi + 1) * len(notes_sents) // n]
        kws: list[str] = []
        for it in group:
            is_aux, base = split_aux(it.kw_source)
            base = base or it.kw_source
            numbered = False
            if template == "steps":  # 번호 원이 따로 있으므로 "1." 같은 접두어는 뗀다 (남은 글자는 원문의 부분 문자열)
                base, numbered = strip_number_prefix(base)
            kw, method = shorten(base)
            if is_aux:
                aux_count += 1
                method = "prefix_removed" if method == "as_is" else method
            if numbered and method == "as_is":
                method = "number_prefix_removed"
            kws.append(kw)
            if method != "as_is":
                out.shortened.append(
                    {"scene": len(out.scenes), "bullet": len(kws) - 1, "from_chars": len(norm(it.kw_source)),
                     "to_chars": len(kw), "method": method}
                )
        if prose:  # 글머리가 없는 한 문단: 문장 후보에서 최대 3개를 고른다 (규칙, 또는 LLM 이 번호만 고름)
            pool: list[tuple[str, str, int]] = []  # (어구, 방법, 원문 글자 수)
            for sent in [*sent_source, *chunk]:
                ph, m = sentence_phrase(sent)
                if len(ph) >= 2 and all(ph != q[0] for q in pool):
                    pool.append((ph, m, len(sent.strip().rstrip(".!?。！？ "))))
            if pool:
                need = min(PROSE_MAX_ITEMS, len(pool))
                idx, how = chooser.choose(title, [q[0] for q in pool], need)
                selected_by.add(how)
                from_sentences += need
                for i in idx:
                    kws.append(pool[i][0])
                    if pool[i][1] != "as_is":
                        out.shortened.append(
                            {"scene": len(out.scenes), "bullet": len(kws) - 1, "from_chars": pool[i][2],
                             "to_chars": len(pool[i][0]), "method": pool[i][1]}
                        )
            else:  # 쓸 만한 문장 어구가 없으면 문단 전체를 줄여 항목 1개로
                kw, method = shorten(items[0].kw_source)
                kws.append(kw)
                if method != "as_is":
                    out.shortened.append(
                        {"scene": len(out.scenes), "bullet": 0, "from_chars": len(norm(items[0].kw_source)),
                         "to_chars": len(kw), "method": method}
                    )
        details = " ".join([items[0].detail] if prose else [it.detail for it in group])
        if gi == 0 and extras:
            details = " ".join([*extras, details]).strip()
        source = " ".join(p for p in (" ".join(chunk), details) if p)
        out.scenes.append(
            {"section": section, "title": title, "template": template, "bullets": kws, "source_text": source}
        )
        out.reasons.append(reason)
        out.adjust.append(None)
    out.notes_used = bool(notes_sents)
    if aux_count:
        out.warnings.append({"code": "aux_item_keywords", "count": aux_count})
    if from_sentences:
        out.warnings.append({"code": "keywords_from_sentences", "count": from_sentences,
                             "selected_by": "+".join(sorted(selected_by))})
    if len(groups) > 1:
        out.warnings.append({"code": "split_scenes", "count": len(groups)})

    return _enforce(out, corpus)


def _enforce(out: SlideOutcome, corpus: list[str]) -> SlideOutcome:
    """코드로 강제: 키워드는 원문 부분 문자열, 씬은 script_gen 입력 검증 통과."""
    for sc in out.scenes:
        for kw in sc["bullets"]:
            if not any(norm(kw) in c for c in corpus):
                return out.skip("keyword_not_in_source")
    try:
        validate_slides({"scenes": out.scenes})
    except ScriptInputError:
        return out.skip("validation_failed")
    return out


def _image_scene(
    out: SlideOutcome,
    chosen: dict,
    *,
    title: str,
    section: str,
    items: list[Item],
    extras: list[str],
    prose: bool,
    notes_sents: list[str],
    corpus: list[str],
) -> SlideOutcome:
    """그림이 있는 슬라이드 -> image_focus 씬 1개. e1 = 그림, e2.. = 캡션(0~3개, 원문 부분 문자열).

    항목이 4개 이상이면 pick_even 으로 3개만 캡션으로 쓰고 나머지는 source_text 에만 남긴다 (LLM 사용 없음).
    문단형은 캡션 0개 (문단은 source_text 로). 그림만 있으면 bullets [] 이다.
    """
    captions: list[str] = []
    if items and not prose:
        picked = pick_even(len(items), IMAGE_MAX_CAPTIONS)
        aux_count = 0
        for i in picked:
            it = items[i]
            is_aux, base = split_aux(it.kw_source)
            kw, method = shorten(base or it.kw_source)
            if is_aux:
                aux_count += 1
                method = "prefix_removed" if method == "as_is" else method
            captions.append(kw)
            if method != "as_is":
                out.shortened.append(
                    {"scene": 0, "bullet": len(captions) - 1, "from_chars": len(norm(it.kw_source)),
                     "to_chars": len(kw), "method": method}
                )  # fmt: skip
        if aux_count:
            out.warnings.append({"code": "aux_item_keywords", "count": aux_count})
        if len(items) > len(picked):
            out.warnings.append({"code": "captions_trimmed", "count": len(items) - len(picked)})
    details = " ".join(p for p in [*extras, *(it.detail for it in items)] if p)
    source = " ".join(p for p in (" ".join(notes_sents), details) if p)
    if not items and not notes_sents:
        out.warnings.append({"code": "image_without_text"})
    out.notes_used = bool(notes_sents)
    out.scenes.append(
        {"section": section, "title": title, "template": IMAGE_TEMPLATE, "bullets": captions,
         "image": {"path": chosen["path"]}, "source_text": source}
    )  # fmt: skip
    out.reasons.append("image")
    out.adjust.append(None)
    return _enforce(out, corpus)


# ---------------------------------------------------------------- 템플릿 다양화 (연속 방지)


def _other(template: str) -> str:
    return "cards" if template == "title_bullets" else "title_bullets"


def _can_be(scene: dict, template: str) -> bool:
    spec = TEMPLATES[template]
    return spec.min_items <= len(scene["bullets"]) <= spec.max_items


def _makes_run(templates: list[str], i: int, value: str) -> bool:
    """i 번째를 value 로 바꾸면 i 를 포함한 RUN_LIMIT 개 창이 모두 같아지는가."""
    trial = [*templates[:i], value, *templates[i + 1 :]]
    return any(
        len(set(trial[s : s + RUN_LIMIT])) == 1 and len(trial[s : s + RUN_LIMIT]) == RUN_LIMIT
        for s in range(max(0, i - RUN_LIMIT + 1), min(i, len(trial) - RUN_LIMIT) + 1)
    )


def diversify(outcomes: list["SlideOutcome"], scenes: list[dict], owner: list[tuple["SlideOutcome", int]]) -> None:
    """같은 템플릿이 RUN_LIMIT 번 연속 나오지 않게 순서 없는 title_bullets 와 cards 만 서로 바꾼다 (결정적).

    1) 한 슬라이드에서 나뉜 씬: 모두 바꿀 수 있으면 첫 씬을 기준으로 번갈아 배정 (split_alternate).
    2) 왼쪽부터 훑어 RUN_LIMIT 연속이 생기면 그 마지막 씬, 안 되면 바로 앞 씬을 바꾼다 (swap_run). 새 연속이 생기면 바꾸지 않는다.
    image_focus, steps, 순서형 슬라이드의 씬은 바꾸지 않는다. 바꿀 수 없으면 그대로 두고 build_plan 이 template_run 경고를 남긴다.
    """

    def swappable(i: int) -> bool:
        oc, _ = owner[i]
        return scenes[i]["template"] in SWAPPABLE and not oc.ordered and not scenes[i].get("image")

    def apply(i: int, value: str, how: str) -> None:
        scenes[i]["template"] = value
        oc, j = owner[i]
        oc.adjust[j] = how

    for oc in outcomes:  # 1) 나뉜 씬 번갈아 배정
        idxs = [i for i, (o, _) in enumerate(owner) if o is oc]
        if len(idxs) < 2 or not all(swappable(i) for i in idxs):
            continue
        base = scenes[idxs[0]]["template"]
        for k, i in enumerate(idxs):
            want = base if k % 2 == 0 else _other(base)
            if scenes[i]["template"] != want and _can_be(scenes[i], want):
                apply(i, want, "split_alternate")

    for i in range(RUN_LIMIT - 1, len(scenes)):  # 2) 연속 방지
        templates = [s["template"] for s in scenes]
        if len(set(templates[i - RUN_LIMIT + 1 : i + 1])) != 1:
            continue
        for c in (i, i - 1):
            if swappable(c) and _can_be(scenes[c], _other(templates[c])) and not _makes_run(templates, c, _other(templates[c])):
                apply(c, _other(templates[c]), "swap_run")
                break


def template_runs(scenes: list[dict]) -> list[dict]:
    """RUN_LIMIT 개 이상 연속된 같은 템플릿 구간 (section_title 은 제외). 씬 번호는 0부터."""
    out, start = [], 0
    for i in range(1, len(scenes) + 1):
        if i == len(scenes) or scenes[i]["template"] != scenes[start]["template"]:
            if i - start >= RUN_LIMIT and scenes[start]["template"] != "section_title":
                out.append({"code": "template_run", "template": scenes[start]["template"], "scenes": [start, i - 1],
                            "count": i - start})
            start = i
    return out


# ---------------------------------------------------------------- 덱 변환


def convert_deck(
    data: object, chooser: Chooser, base_dir: Path | None = None
) -> tuple[list[SlideOutcome], list[dict]]:
    """(슬라이드별 결과, 역할·분량이 채워진 씬 목록)."""
    if not isinstance(data, dict) or not isinstance(data.get("slides"), list) or not data["slides"]:
        raise SlidesInputError("입력은 비어 있지 않은 'slides' 배열을 가진 slides.json 이어야 합니다")
    outcomes: list[SlideOutcome] = []
    repeated = repeated_hashes(data, base_dir)
    slide_size = data.get("slide_size") if isinstance(data.get("slide_size"), dict) else None
    for k, slide in enumerate(data["slides"]):
        outcomes.append(
            analyze_slide(
                slide, is_first=k == 0, chooser=chooser, base_dir=base_dir, repeated=repeated, slide_size=slide_size
            )
        )

    scenes: list[dict] = []
    owner: list[tuple[SlideOutcome, int]] = []  # 씬 -> (슬라이드 결과, 그 안의 순번)
    for oc in outcomes:
        scenes.extend(dict(s) for s in oc.scenes)
        owner.extend((oc, j) for j in range(len(oc.scenes)))
    drop_trailing_dividers(scenes, owner)
    resolve_divider_sections(scenes, owner)
    diversify(outcomes, scenes, owner)
    normalize_sections(scenes, owner)
    label_dividers(scenes, owner)
    for oc in outcomes:
        if oc.cover_text:  # 표지 title 이 너무 길어 씬이 되지 못한 경우: 첫 씬 source_text 앞에 합친다
            if scenes:
                scenes[0]["source_text"] = " ".join([oc.cover_text, scenes[0]["source_text"]]).strip()
            else:
                oc.action, oc.reason = "skipped", "cover_only"
    for i, sc in enumerate(scenes):
        role = "intro" if i == 0 else "outro" if i == len(scenes) - 1 else "body"
        no_text = sc.get("image") and not sc["bullets"] and not sc["source_text"].strip()  # 표지가 합쳐진 뒤 기준
        if sc["template"] == DIVIDER_TEMPLATE:
            target = SECTION_TITLE_TARGET_CHARS["first" if i == 0 else "other"]
        else:
            target = (IMAGE_ONLY_TARGET_CHARS if no_text else TARGET_CHARS)[role]
        sc["role"], sc["target_chars"] = role, target
    if scenes and scenes[-1]["template"] == DIVIDER_TEMPLATE:  # 불변식: 구분 씬 뒤에는 항상 본문이 온다
        raise SectionTitleInvariantError("마지막 씬이 section_title 입니다 (끝 구분 씬 제거가 동작하지 않음)")
    return outcomes, scenes


def drop_trailing_dividers(scenes: list[dict], owner: list[tuple[SlideOutcome, int]]) -> None:
    """끝에 오는 section_title 씬을 모두 뺀다 (뒤따르는 본문이 없는 구분 슬라이드는 말할 내용이 없다).

    구분 씬은 trailing_divider_skipped(개수 1)로 건너뛴다. 표지만 마지막이 되면 씬이 하나도 남지 않는 옛 cover_only 동작이다.
    """
    while scenes and scenes[-1]["template"] == DIVIDER_TEMPLATE:
        oc, _ = owner[-1]
        if oc.cover:
            oc.skip("cover_only")
            oc.cover = False
        else:
            oc.skip("trailing_divider_skipped", count=1)
        scenes.pop()
        owner.pop()


def resolve_divider_sections(scenes: list[dict], owner: list[tuple[SlideOutcome, int]]) -> None:
    """label 이 없는 title_only 구분 씬의 section 을 다음 씬의 section 으로 정한다 (자기 제목은 section 이 아니다)."""
    for i in range(len(scenes) - 2, -1, -1):
        oc, _ = owner[i]
        if oc.section_deferred:
            scenes[i]["section"] = scenes[i + 1]["section"]


def label_dividers(scenes: list[dict], owner: list[tuple[SlideOutcome, int]]) -> None:
    """구분 씬에 label "SECTION n · 이름"을 붙인다 (표지는 label 이 없다).

    n = 정규화된 섹션 이름의 첫 등장 순번 (1부터, 표지 제외, 떨어져서 다시 나와도 같은 n). 이름은 정규화 뒤의 section.
    접두사까지 포함해 MAX_LABEL_CHARS 를 넘으면 "SECTION n" 만 쓴다.
    """
    numbers: dict[str, int] = {}
    for sc, (oc, _) in zip(scenes, owner, strict=True):
        if oc.cover:
            continue
        n = numbers.setdefault(section_key(sc["section"]), len(numbers) + 1)
        if sc["template"] == DIVIDER_TEMPLATE:
            label = f"SECTION {n} · {sc['section']}"
            sc["label"] = label if len(label) <= MAX_LABEL_CHARS else f"SECTION {n}"


def build_plan(outcomes: list[SlideOutcome], scenes: list[dict], llm_info: dict) -> dict:
    slides = []
    cursor = 0
    for oc in outcomes:
        n = len(oc.scenes)
        idxs = list(range(cursor, cursor + n))
        cursor += n
        entry: dict = {"index": oc.index, "action": oc.action}
        if oc.reason:
            entry["reason"] = oc.reason
        entry["scenes"] = n
        if idxs:
            entry["scene_indexes"] = idxs
            entry["roles"] = [scenes[i]["role"] for i in idxs]
            entry["templates"] = [scenes[i]["template"] for i in idxs]
            entry["template_reasons"] = oc.reasons
            entry["template_adjust"] = oc.adjust
            entry["notes_used"] = oc.notes_used
        if oc.image:
            entry["image"] = oc.image
        entry["warnings"] = oc.warnings
        entry["shortened_keywords"] = oc.shortened
        slides.append(entry)
    warnings = []
    if len(scenes) > DEFAULT_MAX_SCENES:
        warnings.append({"code": "exceeds_script_gen_default_max", "scenes": len(scenes), "max": DEFAULT_MAX_SCENES})
    if len(scenes) == 1:
        warnings.append({"code": "single_scene_is_intro_only"})
    trailing = sum(1 for o in outcomes if o.reason == "trailing_divider_skipped")
    if trailing:
        warnings.append({"code": "trailing_divider_skipped", "count": trailing})
    warnings.extend(template_runs(scenes))
    return {
        "constants": {
            "skip_empty_shape_threshold": SKIP_EMPTY_SHAPE_THRESHOLD,
            "max_bullets_per_scene": MAX_ITEMS,
            "max_prose_bullets": PROSE_MAX_ITEMS,
            "code_slide": {"min_units": CODE_MIN_UNITS, "min_ratio": CODE_MIN_RATIO, "temporary": True},
            "image": {
                "min_short_px": IMAGE_MIN_SHORT_PX,
                "min_area_ratio": IMAGE_MIN_AREA_RATIO,
                "logo_min_slides": IMAGE_LOGO_MIN_SLIDES,
                "max_captions": IMAGE_MAX_CAPTIONS,
                "image_only_target_chars": IMAGE_ONLY_TARGET_CHARS,
                "weak_criteria": True,  # 샘플 한 개에 맞춘 약한 기준
            },
            "template_selection": {
                "steps_title_keywords": len(STEPS_TITLE_KEYWORDS),
                "cards_short_max_chars": CARDS_SHORT_MAX_CHARS,
                "cards_short_min_items": CARDS_SHORT_MIN_ITEMS,
                "run_limit": RUN_LIMIT,
            },
            "section_title": {  # 표지와 title_only 구분 슬라이드. label 과 제목 글자는 plan 에 남기지 않는다
                "cover_title_max_chars": COVER_TITLE_MAX_CHARS,
                "label_max_chars": MAX_LABEL_CHARS,
                "target_chars": SECTION_TITLE_TARGET_CHARS,
                "warning_codes": ["cover_title_too_long", "trailing_divider_skipped", *SECTION_TITLE_SKIP_CODES[:2]],
            },
            "max_keyword_chars": MAX_BULLET_CHARS,
            "target_chars": TARGET_CHARS,
            "aux_prefix_count": len(AUX_PREFIXES),
        },
        "llm": llm_info,
        "summary": {
            "slides": len(outcomes),
            "converted": sum(1 for o in outcomes if o.action == "converted"),
            "merged": sum(1 for o in outcomes if o.action == "merged_into_intro"),
            "skipped": sum(1 for o in outcomes if o.action == "skipped"),
            "scenes": len(scenes),
            "image_scenes": sum(1 for s in scenes if s.get("image")),
        },
        "section_merged_count": sum(o.section_merged for o in outcomes),
        "template_counts": {name: sum(1 for s in scenes if s["template"] == name) for name in TEMPLATES
                            if any(s["template"] == name for s in scenes)},
        "warnings": warnings,
        "slides": slides,
    }


def run_slides_to_scenes(
    input_path: Path,
    out_dir: Path,
    *,
    llm: LLMProvider | None,
    model_label: str,
    max_calls: int | None = DEFAULT_MAX_SCENES,
    say: Callable[[str], None] = print,
) -> dict:
    """llm=None 이면 규칙 기반만 (외부 호출 0회). max_calls: LLM 후보 고르기 호출 상한 (슬라이드 수 기준)."""
    try:
        data = json.loads(Path(input_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SlidesInputError(f"입력 파일을 읽을 수 없습니다: {type(e).__name__}") from None

    base_dir = Path(input_path).parent  # 그림(media/...)은 slides.json 옆에 있다
    dry = Chooser(dry=True)
    convert_deck(data, dry, base_dir)  # 호출 없이 LLM 이 필요한 슬라이드 수만 센다
    n_slides = len(data["slides"])
    if llm is None:
        say(f"슬라이드 {n_slides}장, 모델 mock(규칙 기반), 외부 호출 0회")
    else:
        if max_calls is not None and dry.eligible > max_calls:
            raise SlidesLimitError(
                f"LLM 후보 고르기 {dry.eligible}회가 상한 {max_calls}회를 넘어 호출하지 않았습니다 (--max-scenes로 변경)"
            )
        say(f"슬라이드 {n_slides}장, 모델 {model_label}, 후보 고르기 예상 호출 {dry.eligible}회")

    chooser = Chooser(llm)
    outcomes, scenes = convert_deck(data, chooser, base_dir)
    for oc in outcomes:
        extra = ""
        if oc.reason == "complex_shapes":
            w = oc.warnings[0]
            extra = f" (경고: 도형 {w['empty_shape_count']}개 >= 기준 {w['threshold']}개)"
        if oc.action == "skipped":
            say(f"슬라이드 {oc.index} 건너뜀: {oc.reason}{extra}")
        elif oc.action == "merged_into_intro":
            say(f"슬라이드 {oc.index}: 표지, 첫 씬 source_text 에 합침")
        elif oc.warnings:
            say(f"슬라이드 {oc.index} 경고: " + ", ".join(w["code"] for w in oc.warnings))
    if not scenes:
        raise SlidesInputError("변환된 씬이 없습니다 (모든 슬라이드를 건너뜀)")

    plan = build_plan(outcomes, scenes, {"model": model_label, "calls": chooser.calls, "eligible": chooser.eligible})
    out_dir.mkdir(parents=True, exist_ok=True)
    for sc in scenes:  # 그림은 이 단계의 <out>/media/ 로 복사하고 JSON 에는 상대경로만 둔다
        if sc.get("image"):
            sc["image"] = copy_into(base_dir, sc["image"], out_dir)
    (out_dir / "scenes_input.json").write_text(
        json.dumps({"scenes": scenes}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    validate_slides({"scenes": scenes})  # script_gen 입력 검증 (실패하면 예외)
    return plan


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline.slides_to_scenes", description="slides.json -> scenes_input.json")
    ap.add_argument("input", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--llm", choices=["mock", "real"], default="mock", help="real 은 실제 API 호출(비용)")
    ap.add_argument("--model", help="모델 ID (기본: 설정 LLM_MODEL)")
    ap.add_argument(
        "--max-scenes", type=int, default=DEFAULT_MAX_SCENES, help="real 모드 LLM 후보 고르기 호출 상한 (기본 10)"
    )
    args = ap.parse_args(argv)
    try:
        if args.llm == "real":
            settings = get_settings().model_copy(update={"provider_mode": "real"})
            if args.model:
                settings = settings.model_copy(update={"llm_model": args.model})
            llm: LLMProvider | None = get_llm(settings)
            label, limit = settings.llm_model, args.max_scenes
        else:
            llm, label, limit = None, "mock", None
        run_slides_to_scenes(args.input, args.out, llm=llm, model_label=label, max_calls=limit)
    except (SlidesInputError, SlidesLimitError, ScriptInputError, LLMError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"wrote {args.out / 'scenes_input.json'}, {args.out / 'plan.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

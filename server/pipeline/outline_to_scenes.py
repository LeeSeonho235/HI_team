"""승인된 목차 -> 설명형 장면: python -m pipeline.outline_to_scenes --outline <outline.json> [--sources <sources.json>] --out <dir> [--llm mock|real]

목차는 outline_md.load_approved_outline 으로만 읽는다 (확인 안 됨, 승인 뒤 내용 변경, 다른 sources.json 이면 거절).
출력 <out>/scenes_input.json (pipeline.script_gen 입력 그대로) + <out>/plan.json (장면 ↔ 핵심 내용 id ↔ 조각 id, 고른 방식, 경고).
실패하면 <out>/errors.json 만 쓴다.

장면 구성 (Architecture.md 11-9):
  - 도입(intro): 섹션 목록 미리 보기. 섹션 2~4개이고 한도에 맞으면 explain_fanout(hub = 주제), 아니면 explain_lines.
  - 본문(body): 핵심 내용 하나 = 장면 하나. real 은 같은 섹션의 이웃한 핵심 내용 2~3개를 한 장면으로 묶을 수 있다.
  - 정리(outro): 학습 목표(없거나 안 맞으면 섹션 제목)를 explain_lines 로.
  - 섹션 구분 장면(section_title)은 만들지 않는다 (흰 화면과 어두운 화면 사이 컷, 옆으로 밀기 전환이 끊김). 섹션은 section 필드로만 남아 강의 나누기에 쓰인다.
  - theme 은 모두 navy, 전환(slideIn·slideOut)은 pipeline.lecture 가 정한다.

mock(결정적): 경고·금지 낱말이 있으면 explain_callout(주의), 아니면 explain_lines [핵심 내용 글]. 아이콘은 media/icon_pick.rule_icon.
real: 덱 하나에 한 번 호출(prompts/scenes_from_outline.md). 문제 있는 장면만 모아 한 번 더 부른다. 응답이 형식에 안 맞으면 최대 3회까지 다시 부른다.
  바로 이웃한 LLM 장면의 템플릿이 같으면 뒤 장면(3연속이면 가운데)도 함께 다시 요청한다.
  배분 상한(어느 템플릿이든 40%, explain_lines 1/3, 내림)을 넘으면 넘친 개수만큼 본문 장면도 함께 다시 요청한다 (mark_overuse).
템플릿 배분 (mock·real 공통, finalize): 그래도 남은 이웃 반복·배분 초과는 balance_templates 가 글을 바꾸지 않는 바꿔 끼우기(SWAPS)로 줄이고
  plan 에 template_from 과 template_swapped 경고를 남긴다. 그래도 남으면 경고(template_adjacent, template_overuse)만.
검증: 계약(media/explainer.check_explainer, 가장 작은 글자 단계로 들어가는지), 화면 글의 숫자·따옴표 낱말·영문이 근거 글에 있는지
  (pipeline.outline.grounding_check, 공백 무시). 재요청 뒤에도 남으면 그 장면만 explain_lines [핵심 내용 글]로 대신하고 경고.
  근거 글 = 그 장면이 인용한 조각 + 승인된 목차 글(핵심 내용, 섹션 제목). 도입·정리는 인용된 모든 조각 + 목차 전체.
대본 근거: 장면마다 인용 조각 글을 source_text 로 넘긴다 (상한 SOURCE_TEXT_MAX_CHARS, 넘으면 문장 경계에서 자르고 경고).
"""

import argparse
import json
import logging
import os
import re
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, Field, model_validator

from core import proc
from core.config import Settings, get_settings
from media import icon_pick, v4_shape
from media import text_budget as tb
from media.explainer import check_explainer
from media.templates import EXPLAINER_DEFAULT_THEME, EXPLAINER_FIELDS, LAYOUT_VERSION_DOC, MAX_LABEL_CHARS, TEMPLATES
from pipeline.outline import (
    TOKENS_PER_CHAR,
    Sources,
    grounding_check,
    key_words,
    load_sources,
    squash_markdown,
)
from pipeline.outline_md import OutlineNotApproved, load_approved_outline
from providers.base import LLMProvider
from providers.llm.claude import PRICE_NOTES, PRICE_PER_MTOK, ClaudeLLM, LLMError, LLMResponseError, estimate_cost

PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "scenes_from_outline.md"
SCHEMA_VERSION = 1

# 장면 하나를 진짜 음성 약 25초로 (180자 x 0.135초 + 여백 0.8초). 목차 분량 계산(outline.SCENE_SECONDS=25)과 맞춘다.
# 예전 값 intro 160, body 140, outro 170(약 22·19·23초)은 고른 분량의 약 80% 영상이 나왔다.
# 도입은 재료(제목·학습 목표·섹션 제목)가 적어 더 짧게: 목표가 재료보다 크면 같은 말을 되풀이하거나, 되풀이 금지(script.md role:intro)와 부딪혀
# 정해진 문장 수를 못 채워 대본 단계가 실패할 수 있다. 섹션 수에 따라 (첫 문장 + 섹션마다 한 문장이 들어갈 만큼): INTRO_TARGET_CHARS (2026-11-26, PR #202 첫 버전 값)
TARGET_CHARS = {"intro": 100, "body": 180, "outro": 180}
INTRO_TARGET_CHARS = {2: 100, 3: 115, 4: 130}  # 섹션 수(2 이하는 2, 4 이상은 4로 본다) -> 도입 목표 글자 수
MERGED_CHARS_PER_POINT = 90  # 핵심 내용 여러 개를 묶은 장면: 핵심 내용당 90자
MAX_TARGET_CHARS = 230
MAX_POINTS_PER_SCENE = 3
SOURCE_TEXT_MAX_CHARS = 1200  # 대본 프롬프트(약 1.9천 자) + 재요청분이 전체 상한 LLM_MAX_INPUT_CHARS(4천) 안에 들어가게
REPEAT_LIMIT = 3  # 같은 템플릿이 이만큼 이어지면 경고만
# 템플릿 배분 (prompts/scenes_from_outline.md "템플릿 배분" 과 같은 숫자, 내림): 어느 템플릿이든 전체 장면의 40% 이하, explain_lines 는 1/3 이하.
# 도입·정리 장면도 센다. real 은 넘친 장면을 재요청에 넣고, 그래도 남으면(mock 포함) balance_templates 가 바꿀 수 있는 것만 바꾸고 나머지는 경고.
SHARE_NUM, SHARE_DEN = 2, 5
LINES_SHARE_DEN = 3
SWAP_BADGE = "핵심"  # explain_lines -> explain_callout 으로 바꿀 때 경고 문장이 아니면 붙이는 라벨 (BADGE_WORDS 의 일반 낱말, 마지막 수단)
WEAK_RATIO = 0.5
THEME = EXPLAINER_DEFAULT_THEME
EXPLAINER_NAMES = tuple(name for name, s in TEMPLATES.items() if s.explainer)
SCREEN_FIELDS = ("hub", "columns", "cells", "texts", "badge", "tone", "tones", "icons", "marks", "labels")
# explain_table 열 이름이 이런 수치어인데 칸이 체크 표시뿐이면 숫자가 화면에서 빠졌을 수 있다 (거절하지 않고 경고만: 오탐이 있을 수 있다)
TABLE_NUMBER_WORDS = ("최대", "최소", "단위", "한도", "수량", "개수", "횟수", "크기", "용량", "기간", "금액", "값")

# mock: 경고·금지를 뜻하는 낱말이 있으면 강조(주의) 장면
WARN_PATTERN = re.compile(r"않는다|않습니다|말고|말아야|금지|잠긴다|잠깁니다|의심|주의|경고")
WARN_BADGE = "주의"
BADGE_WORDS = frozenset({"주의", "중요", "핵심", "경고", "참고"})  # 강조 라벨로 쓰는 일반 낱말 (근거 점검에서 뺀다)
INTRO_MAX_ITEMS = 4  # 도입 항목 상한 (explain_fanout·explain_lines 최대 항목 수)
OUTRO_TITLE = "오늘의 정리"  # 정리 장면 제목 (사실이 아닌 화면 이름표)
_SUBJECT_SKIP = ("있는", "없는", "하는", "되는", "않는")  # "~는" 으로 끝나도 주제어가 아닌 낱말
_SENTENCE_SPLIT = re.compile(r"(?<=[.?!。])\s+")
_PLACEHOLDER = re.compile(r"\{\{([A-Z0-9_]+)\}\}")
MAX_FORMAT_ATTEMPTS = 3  # 응답이 형식(JSON·스키마)에 안 맞을 때 같은 요청을 다시 보내는 최대 횟수 (첫 호출 포함)
RAW_KEEP_CHARS = 4000  # 형식 실패 응답 원문을 오류 기록에 남기는 앞부분 글자 수
OUTPUT_CHARS_PER_SCENE = 420  # 예상 출력: 장면 JSON 하나 (필드 이름 포함)


log = logging.getLogger(__name__)


class ScenesInputError(ValueError):
    pass


class ScenesLimitError(ValueError):
    pass


class ScenesAborted(RuntimeError):
    pass


class ScenesGenError(RuntimeError):
    reason: str = ""  # 로그용 한 줄 사유 (글 내용 없이 개수·필드 경로만). api 가 로그에 남긴다
    attempts: list  # 시도별 {"attempt", "detail", "raw"}. raw 는 응답 원문 앞부분이라 작업 폴더 오류 기록(errors.json)에만 쓴다. 로그·화면에는 싣지 않는다


class ScenesResponseError(ScenesGenError):
    """Claude 응답이 두 번 다 형식(JSON·스키마)에 맞지 않았다. 목차 글 문제가 아니라 다시 만들면 될 수 있다."""


# ---------------------------------------------------------------- LLM 응답 스키마


class SceneOut(BaseModel):
    role: str = "body"
    points: list[str] = Field(default_factory=list)
    template: str
    title: str
    bullets: list[str]
    hub: str | None = None
    columns: list[str] | None = None
    cells: list[list[str]] | None = None
    texts: list[list[str]] | None = None  # explain_table 글 칸 표 (cells 대신. 없으면 _raw 가 키를 뺀다)
    badge: str | None = None
    tone: str | None = None
    tones: list[str] | None = None
    icons: list[str | None] | None = None
    marks: list[str | None] | None = None
    labels: list[str] | None = None  # explain_contrast 칸 라벨 (없으면 _raw 가 키를 빼서 다른 장면의 재요청 글은 예전과 같다)


def reshape_table_cells(data: object) -> object:
    """explain_table 의 cells(또는 texts)가 문자열 평평한 목록이고 길이가 행 수(bullets) x 열 수(columns) 와 정확히 같으면 열 수 단위로 잘라 중첩 목록으로 바꾼다.
    값은 바꾸지 않는다. 그 밖의 모양(길이가 안 맞음, 문자열이 아닌 값이 섞임, 이미 중첩, 비어 있음)은 건드리지 않아 검증이 지금처럼 오류로 처리한다.
    받은 data 는 고치지 않고 (바뀔 때만) 복사본을 돌려준다."""
    if not isinstance(data, dict) or not isinstance(data.get("scenes"), list):
        return data
    scenes: list | None = None
    for i, sc in enumerate(data["scenes"]):
        if not (isinstance(sc, dict) and sc.get("template") == "explain_table"):
            continue
        cols, rows = sc.get("columns"), sc.get("bullets")
        if not (isinstance(cols, list) and cols and isinstance(rows, list) and rows):
            continue
        n = len(cols)
        for key in ("cells", "texts"):
            flat = sc.get(key)
            if not (isinstance(flat, list) and flat and all(isinstance(c, str) for c in flat) and len(flat) == len(rows) * n):
                continue
            scenes = list(data["scenes"]) if scenes is None else scenes
            scenes[i] = {**scenes[i], key: [flat[k:k + n] for k in range(0, len(flat), n)]}
            log.info("job %s scene %d: explain_table %s reshaped (flat list -> %d rows x %d cols)", (proc.bound_token() or "-")[:8], i + 1, key, len(rows), n)
    return data if scenes is None else {**data, "scenes": scenes}


class ScenesOut(BaseModel):
    scenes: list[SceneOut] = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def _reshape_cells(cls, data: object) -> object:
        return reshape_table_cells(data)


# ---------------------------------------------------------------- 입력 (승인된 목차 + 자료)


@dataclass
class Point:
    id: str
    section: int  # 0부터
    section_title: str
    text: str
    sources: list[str]


@dataclass
class Context:
    outline: dict
    sources: Sources | None
    points: list[Point]
    section_titles: list[str]

    @property
    def grounded(self) -> bool:
        return self.sources is not None and self.sources.grounded

    def chunk_text(self, cid: str) -> str:
        if not self.grounded or cid not in self.sources.chunks:  # type: ignore[union-attr]
            return ""
        return " ".join(squash_markdown(self.sources.chunks[cid].text).split())  # type: ignore[union-attr]

    def cited_ids(self, points: list[Point] | None = None) -> list[str]:
        ids = [cid for p in (self.points if points is None else points) for cid in p.sources]
        return [cid for cid in dict.fromkeys(ids) if self.chunk_text(cid)]

    def outline_text(self) -> str:
        o = self.outline
        return "\n".join([o.get("topic") or "", o.get("title") or "", *o.get("objectives", []), *self.section_titles,
                          *(p.text for p in self.points)])  # fmt: skip


def load_context(outline_path: Path, sources_path: Path | None) -> Context:
    """승인된 목차만 받는다. 자료로 만든 목차는 같은 sources.json 이 있어야 한다 (대본 근거 글이 필요)."""
    outline = load_approved_outline(Path(outline_path), Path(sources_path) if sources_path else None)
    if outline.get("grounding") == "sources" and sources_path is None:
        raise ScenesInputError("자료로 만든 목차입니다. 승인할 때 쓴 sources.json 을 --sources 로 주세요")
    sources = None
    if sources_path is not None:
        try:
            sources = load_sources(Path(sources_path))
        except ValueError as e:
            raise ScenesInputError(str(e)) from None
    points: list[Point] = []
    titles: list[str] = []
    for si, sec in enumerate(outline.get("sections", [])):
        titles.append(sec["title"].strip())
        for p in sec["points"]:
            points.append(Point(p["id"], si, sec["title"].strip(), p["text"].strip(), list(p.get("sources", []))))
    if not points:
        raise ScenesInputError("목차에 핵심 내용이 없습니다")
    return Context(outline, sources, points, titles)


# ---------------------------------------------------------------- 근거 글 (대본 source_text, 화면 글 점검)


def cap_source(parts: list[str], cap: int = SOURCE_TEXT_MAX_CHARS) -> tuple[str, bool]:
    """조각 글을 순서대로 이어 붙인다. 상한을 넘으면 마지막 조각을 문장 경계에서 자른다. (글, 잘렸는지)."""
    out: list[str] = []
    total = 0
    for part in parts:
        sep = 1 if out else 0
        if total + sep + len(part) <= cap:
            out.append(part)
            total += sep + len(part)
            continue
        room = cap - total - sep
        taken: list[str] = []
        used = 0
        for s in _SENTENCE_SPLIT.split(part):
            add = len(s) + (1 if taken else 0)
            if used + add > room:
                break
            taken.append(s)
            used += add
        if not taken and not out and room > 0:  # 첫 문장 하나가 상한보다 길면 띄어쓰기에서 자른다
            head = part[:room]
            taken = [head[: head.rfind(" ")] if " " in head else head]
        if taken:
            out.append(" ".join(taken))
        return "\n".join(out), True
    return "\n".join(out), False


def body_source(ctx: Context, points: list[Point]) -> tuple[str, bool]:
    return cap_source([ctx.chunk_text(c) for c in ctx.cited_ids(points)])


def intro_source(ctx: Context) -> tuple[str, bool]:
    o = ctx.outline
    lines = [o.get("title") or o.get("topic") or ""]
    lines += [f"학습 목표: {t}" for t in o.get("objectives", [])]
    lines += [f"섹션 {i}: {t}" for i, t in enumerate(ctx.section_titles, 1)]
    return cap_source([ln for ln in lines if ln])


def outro_source(ctx: Context) -> tuple[str, bool]:
    lines = [f"학습 목표: {t}" for t in ctx.outline.get("objectives", [])]
    for si, title in enumerate(ctx.section_titles):
        lines.append(f"{title}: " + " ".join(p.text for p in ctx.points if p.section == si))
    return cap_source(lines)


def hay_for(ctx: Context, role: str, points: list[Point]) -> str:
    """화면 글 점검의 근거 글 (승인된 목차 글 포함)."""
    if role == "body":
        parts = [ctx.chunk_text(c) for c in ctx.cited_ids(points)] + [p.text for p in points] + [points[0].section_title]
    else:
        parts = [ctx.chunk_text(c) for c in ctx.cited_ids()] + [ctx.outline_text()]
    return "\n".join(parts)


# ---------------------------------------------------------------- 장면 검사


@dataclass
class Checked:
    scene: dict | None  # title, template, bullets, <정리된 추가 필드>
    violations: list[dict] = field(default_factory=list)  # {"code": "contract"|"ungrounded", ...} -> 재요청 대상
    warnings: list[dict] = field(default_factory=list)  # icon_unknown, mark_dropped, mark_snapped, field_dropped, weak_grounding


def screen_text(scene: dict) -> str:
    parts = [scene.get("title") or "", *scene.get("bullets", [])]
    if scene.get("hub"):
        parts.append(scene["hub"])
    parts += scene.get("columns") or []
    parts += [v for r in scene.get("texts") or [] for v in r]  # 글 칸 표의 숫자도 근거 글 그대로인지 본다
    if scene.get("badge") and scene["badge"].strip() not in BADGE_WORDS:
        parts.append(scene["badge"])
    return "\n".join(p for p in parts if isinstance(p, str))


def table_problems(scene: dict) -> list[str]:
    """문서 흐름에서만 쓰는 표 검사 (공용 계약 check_explainer 는 그대로라 기존 영상의 수정·재렌더에는 영향이 없다).
    체크 표(cells)의 모든 칸이 같은 표시면 아무것도 비교하지 않는 표라 계약 위반으로 돌려 기존 재요청 경로를 탄다."""
    if scene.get("template") != "explain_table" or scene.get("texts"):
        return []
    flat = [v for r in scene.get("cells") or [] for v in r]
    if flat and all(v in tb.CELL_VALUES for v in flat) and len(set(flat)) == 1:
        return ["explain_table 의 모든 칸이 같은 값입니다. 숫자·수량이 있으면 cells 대신 texts 로 칸에 그 값을 글로 쓰고, 비교할 것이 없으면 explain_lines 를 쓰세요"]
    return []


def table_warnings(scene: dict) -> list[dict]:
    """열 이름이 수치어(최대, 단위 등)인데 칸이 체크 표시뿐이면 숫자가 빠졌을 수 있다. 오탐이 있을 수 있어 경고만."""
    if scene.get("template") != "explain_table" or scene.get("texts"):
        return []
    hit = [c for c in scene.get("columns") or [] if any(w in c for w in TABLE_NUMBER_WORDS)]
    return [{"code": "table_number_columns", "columns": hit}] if hit else []


def check_scene(raw: dict, hay: str) -> Checked:
    """LLM·mock 장면 하나: 템플릿, 항목 수, 계약(check_explainer), 근거. 템플릿이 받지 않는 필드는 빼고 경고."""
    t = raw.get("template")
    if t not in EXPLAINER_NAMES:
        return Checked(None, [{"code": "contract", "detail": f"설명형 템플릿이 아닙니다 ({t})"}])
    title = raw.get("title")
    bullets = raw.get("bullets")
    if not isinstance(title, str) or not title.strip():
        return Checked(None, [{"code": "contract", "detail": "title 이 비었습니다"}])
    if not isinstance(bullets, list) or not all(isinstance(b, str) and b.strip() for b in bullets):
        return Checked(None, [{"code": "contract", "detail": "bullets 는 비어 있지 않은 문자열 목록이어야 합니다"}])
    spec = TEMPLATES[t]
    if not spec.min_items <= len(bullets) <= spec.max_items:
        return Checked(None, [{"code": "contract", "detail": f"{t} 항목은 {spec.min_items}~{spec.max_items}개입니다 (현재 {len(bullets)}개)"}])
    allowed = EXPLAINER_FIELDS[t]
    warnings = [{"code": "field_dropped", "field": k} for k in SCREEN_FIELDS if k not in allowed and raw.get(k) is not None]
    data = {"title": title.strip(), "bullets": [b.strip() for b in bullets]}
    data.update({k: raw[k] for k in allowed if raw.get(k) is not None})
    if "texts" in data and "cells" in data:  # 글 칸 표에 표시까지 함께 오면 글을 쓴다 (둘 다는 계약 위반, scene_assist 와 같은 처리)
        del data["cells"]
        warnings.append({"code": "field_dropped", "field": "cells"})
    chk = check_explainer(t, data, snap_marks=True)
    if chk.error:
        return Checked(None, [{"code": "contract", "detail": chk.error}], warnings)
    scene = {"title": data["title"], "template": t, "bullets": data["bullets"], **chk.fields}
    if problems := table_problems(scene):
        return Checked(None, [{"code": "contract", "detail": problems[0]}], warnings)
    warnings += chk.warnings + table_warnings(scene)
    missing, ratio = grounding_check(screen_text(scene), hay)
    violations = [{"code": "ungrounded", "words": missing}] if missing else []
    if ratio is not None and ratio < WEAK_RATIO:
        warnings.append({"code": "weak_grounding", "ratio": round(ratio, 2)})
    return Checked(scene, violations, warnings)


# ---------------------------------------------------------------- mock (결정적) 과 대신 쓰는 장면


def subject_title(text: str, fallback: str) -> str:
    """핵심 내용의 주제어("외부 USB는 ..." -> "외부 USB"). 앞 네 낱말 안에 없으면 fallback (섹션 제목)."""
    toks = text.split()
    for k, tok in enumerate(toks[:4]):
        if len(tok) >= 2 and tok.endswith(("은", "는")) and not tok.endswith(_SUBJECT_SKIP):
            title = " ".join([*toks[:k], tok[:-1]])
            if len(title) >= 2 and tb.title_fits(title):
                return title
            break
    return fallback if tb.title_fits(fallback) else fallback[:20]


def _mark(text: str) -> str | None:
    """밑줄 핵심어: 첫 따옴표 낱말·숫자·영문(2자 이상) 중 그 문장 안에 그대로 있고 12자 이하인 것."""
    for w in key_words(text)[0]:
        if len(w) < 2:  # 한 글자("B")는 밑줄이 잘 보이지 않는다
            continue
        ok = tb.valid_mark(text, w)
        if ok:
            return ok
    return None


def _split_half(text: str) -> list[str]:
    """한 문장을 가운데에 가까운 띄어쓰기에서 둘로 (글자는 바꾸지 않는다)."""
    spaces = [i for i, ch in enumerate(text) if ch == " "]
    if not spaces:
        return [text]
    at = min(spaces, key=lambda i: (abs(i - len(text) / 2), i))
    return [text[:at].strip(), text[at + 1 :].strip()]


def lines_scene(title: str, texts: list[str]) -> dict:
    return {"template": "explain_lines", "title": title, "bullets": list(texts),
            "icons": [icon_pick.rule_icon(t) for t in texts], "marks": [_mark(t) for t in texts]}  # fmt: skip


def mock_body(p: Point) -> dict:
    title = subject_title(p.text, p.section_title)
    if WARN_PATTERN.search(p.text):
        sc = {"template": "explain_callout", "title": title, "bullets": [p.text], "badge": WARN_BADGE, "tone": "warn",
              "marks": [_mark(p.text)]}  # fmt: skip
        if check_explainer("explain_callout", sc).error is None:
            return sc
    return lines_scene(title, [p.text])


def fallback_body(points: list[Point]) -> list[tuple[list[Point], dict]]:
    """explain_lines [핵심 내용 글]. 안 맞으면 핵심 내용마다 한 장면, 그래도 안 맞으면 한 문장을 둘로 나눈다."""
    title = subject_title(points[0].text, points[0].section_title)
    sc = lines_scene(title, [p.text for p in points])
    if check_explainer("explain_lines", sc).error is None:
        return [(points, sc)]
    if len(points) > 1:
        return [item for p in points for item in fallback_body([p])]
    sc = lines_scene(title, _split_half(points[0].text))
    if check_explainer("explain_lines", sc).error is None:
        return [(points, sc)]
    raise ScenesGenError(f"{points[0].id}: 핵심 내용 글이 explain_lines 한도(문장당 2줄)에 들어가지 않습니다. outline.md 에서 줄여 다시 승인하세요")


def point_subject(text: str) -> str | None:
    """핵심 내용의 주제어 ("외부 USB는 ..." -> "외부 USB"). 앞 네 낱말 안에 "~은/~는" 주제어가 없으면 None (자르거나 지어내지 않는다)."""
    toks = text.split()
    for k, tok in enumerate(toks[:4]):
        if len(tok) >= 2 and tok.endswith(("은", "는")) and not tok.endswith(_SUBJECT_SKIP):
            if k + 1 < len(toks) and toks[k + 1].startswith("것"):
                return None  # "줄이는 것만큼" 같은 꾸밈말
            if any(t.endswith(("을", "를")) for t in toks[:k]):
                return None  # 목적어가 앞에 있으면 동사구 ("회의를 짧게 줄이는")
            subject = " ".join([*toks[:k], tok[:-1]])
            return subject if len(subject) >= 2 else None
    return None


def _intro_title(ctx: Context, prefer: dict | None = None) -> str:
    o = ctx.outline
    for t in ((prefer or {}).get("title"), o.get("title"), o.get("topic")):
        if isinstance(t, str) and t.strip() and tb.title_fits(t.strip()):
            return t.strip()
    return ctx.section_titles[0]


def points_intro(ctx: Context, prefer: dict | None = None) -> dict | None:
    """섹션이 1개인 강의의 도입: 그 섹션 핵심 내용 2~4개의 주제어 (승인된 목차에서 코드로 만든다, 호출 없음).

    핵심 내용이 1개거나 INTRO_MAX_ITEMS 보다 많거나, 주제어가 없거나 겹치거나, 템플릿 한도(가장 작은 글자 단계)를 넘으면 None
    (잘라내지 않고 지금 방식으로 대신한다). prefer: LLM 도입 장면이 있으면 그 제목·중심 개념(hub)을 먼저 쓴다 (근거 점검을 통과한 글)."""
    if len(ctx.section_titles) != 1 or not 2 <= len(ctx.points) <= INTRO_MAX_ITEMS:
        return None
    subjects = [point_subject(p.text) for p in ctx.points]
    if any(s is None for s in subjects) or len(set(subjects)) != len(subjects):
        return None
    texts = [s for s in subjects if s is not None]
    title = _intro_title(ctx, prefer)
    o = ctx.outline
    for hub in ((prefer or {}).get("hub"), o.get("topic"), o.get("title")):
        if isinstance(hub, str) and hub.strip():
            sc = {"template": "explain_fanout", "title": title, "bullets": texts, "hub": hub.strip(),
                  "icons": [icon_pick.rule_icon(t) for t in texts]}  # fmt: skip
            if check_explainer("explain_fanout", sc).error is None:
                return sc
    sc = lines_scene(title, texts)
    return sc if check_explainer("explain_lines", sc).error is None else None


def mock_intro(ctx: Context) -> dict:
    if (sc := points_intro(ctx)) is not None:
        return sc
    o = ctx.outline
    title = o.get("title") or o.get("topic") or ctx.section_titles[0]
    if not tb.title_fits(title):
        title = ctx.section_titles[0]
    secs = ctx.section_titles
    if 2 <= len(secs) <= 4:
        for hub in (o.get("topic"), o.get("title")):
            if hub:
                sc = {"template": "explain_fanout", "title": title, "bullets": list(secs), "hub": hub.strip(),
                      "icons": [icon_pick.rule_icon(s) for s in secs]}  # fmt: skip
                if check_explainer("explain_fanout", sc).error is None:
                    return sc
    for texts in (secs[:4], o.get("objectives", [])[:4]):
        if texts:
            sc = lines_scene(title, texts)
            if check_explainer("explain_lines", sc).error is None:
                return sc
    return lines_scene(title, [title])


def mock_outro(ctx: Context) -> dict:
    for texts in (ctx.outline.get("objectives", [])[:4], ctx.section_titles[:4]):
        if texts:
            sc = lines_scene(OUTRO_TITLE, texts)
            if check_explainer("explain_lines", sc).error is None:
                return sc
    return lines_scene(OUTRO_TITLE, [ctx.section_titles[0]])


# ---------------------------------------------------------------- 장면 칸 (slot) 과 최종 장면


@dataclass
class Slot:
    role: str
    points: list[Point]
    raw: dict | None = None  # LLM 응답 장면 (dict). None 이면 규칙으로 채운다
    scene: dict | None = None
    origin: str = "rule"  # rule | rule_fill | rule_intro | llm | llm_retry | fallback
    violations: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)
    split_from: int | None = None  # 핵심 내용이 너무 많은 장면을 나눈 칸: 원래 핵심 내용 수 (재요청에 "둘로 나눌 것" 을 넣는다)
    repeat: dict | None = None  # 이웃과 같은 템플릿 {"template", "neighbors"} -> 재요청에 함께 넣는다 (violations 와 달리 장면은 버리지 않음)
    overuse: dict | None = None  # 배분 상한을 넘은 템플릿 {"template", "count", "max", "total", "neighbors"} -> 재요청에 함께 넣는다 (장면은 버리지 않음)


def mock_slots(ctx: Context) -> list[Slot]:
    return [Slot("intro", []), *(Slot("body", [p]) for p in ctx.points), Slot("outro", [])]


def rule_scene(ctx: Context, slot: Slot) -> dict:
    if slot.role == "intro":
        return mock_intro(ctx)
    if slot.role == "outro":
        return mock_outro(ctx)
    return mock_body(slot.points[0])


def intro_items(ctx: Context, scene: dict) -> int:
    """도입 목표 글자 수를 정하는 항목 수: 섹션 수 (섹션 1개 강의의 핵심 내용 주제어 도입이면 그 항목 수). 대본이 항목마다 한 문장을 쓸 만큼."""
    if len(ctx.section_titles) == 1:
        return len(scene["bullets"])
    return len(ctx.section_titles)


def target_chars(role: str, n_points: int, n_sections: int = 0) -> int:
    if role == "intro":
        return INTRO_TARGET_CHARS[min(4, max(2, n_sections))]
    if role != "body" or n_points <= 1:
        return TARGET_CHARS[role]
    return min(MAX_TARGET_CHARS, MERGED_CHARS_PER_POINT * n_points)


def finalize(ctx: Context, slots: list[Slot], fit_info: dict | None = None) -> tuple[list[dict], list[dict], list[dict]]:
    """(scenes_input 장면들, plan 장면 기록들, 덱 경고들). 대신 쓰는 장면이 핵심 내용마다 나뉘면 칸 하나가 장면 여럿이 된다.
    fit_info 를 주면(진짜 Claude 실행만) 장면 목표 글자의 예상 길이 합이 고른 분량의 한도를 넘을 때 한도의 92% 이내로 줄이고(length_fit.fit_targets) 줄였으면 fit_info 를 채운다.
    주지 않으면(mock) 목표는 예전 그대로다: mock 대본은 문장이 고정이라 목표를 줄이면 ±10% 검사에 걸린다."""
    scenes: list[dict] = []
    rows: list[dict] = []
    warnings: list[dict] = []
    for slot in slots:
        pieces: list[tuple[list[Point], dict, str]] = []
        if slot.scene is not None:
            pieces = [(slot.points, slot.scene, slot.origin)]
            if slot.role == "body":
                first = check_scene(slot.scene, hay_for(ctx, slot.role, slot.points))
                if first.scene is None:  # 규칙 장면이 한도에 안 맞으면 대신 쓰는 장면 (분할 포함) 으로 한 번 바꾼다. 사유는 slot.violations
                    slot.violations = [*slot.violations, first.violations[0]]
                    pieces = [(pts, sc, "fallback") for pts, sc in fallback_body(slot.points)]
        elif slot.role == "body":
            pieces = [(pts, sc, "fallback") for pts, sc in fallback_body(slot.points)]
        else:
            pieces = [(slot.points, rule_scene(ctx, slot), "fallback")]
        for pts, sc, origin in pieces:
            chk = check_scene(sc, hay_for(ctx, slot.role, pts))
            if chk.scene is None:  # 규칙·대신 쓰는 장면도 계약에 맞아야 한다
                raise ScenesGenError(f"{slot.role} 장면을 만들지 못했습니다: {chk.violations[0].get('detail')}")
            if origin in ("fallback", "rule", "rule_fill", "rule_intro") and chk.violations:  # 승인된 목차 글이라 근거 점검은 경고만
                chk.warnings.append({"code": "ungrounded_kept", "words": chk.violations[0]["words"]})
            if slot.role == "body":
                source, truncated = body_source(ctx, pts)
                section = pts[0].section_title
            else:
                source, truncated = intro_source(ctx) if slot.role == "intro" else outro_source(ctx)
                section = ctx.section_titles[0] if slot.role == "intro" else ctx.section_titles[-1]
            # LLM 장면의 경고는 응답 그대로 검사한 것(slot.warnings)이 전부다 (정리된 장면을 다시 검사하면 아이콘 경고 등이 사라짐)
            scene_warnings = slot.warnings if origin in ("llm", "llm_retry") else chk.warnings
            fields = {k: chk.scene[k] for k in EXPLAINER_FIELDS[chk.scene["template"]] if k in chk.scene}
            scenes.append({"section": section, "title": chk.scene["title"], "template": chk.scene["template"],
                           "bullets": chk.scene["bullets"], **fields, "theme": THEME, "role": slot.role,
                           "target_chars": target_chars(slot.role, len(pts), intro_items(ctx, chk.scene) if slot.role == "intro" else 0),
                           "source_text": source, "layout_version": LAYOUT_VERSION_DOC})  # fmt: skip
            if slot.role == "body" and (label := section_label(pts[0].section, section)) is not None:
                scenes[-1]["label"] = label
            add_guide(scenes[-1], ctx.section_titles)
            codes = [w["code"] for w in scene_warnings]
            if truncated:
                codes.append("source_text_truncated")
            if origin == "fallback" and slot.violations:
                codes.append("fallback_" + slot.violations[0]["code"])
            rows.append({"scene": len(scenes), "role": slot.role, "template": chk.scene["template"], "origin": origin,
                         "points": [p.id for p in pts], "sources": ctx.cited_ids(pts) if slot.role == "body" else [],
                         "icons": chk.scene.get("icons"), "source_chars": len(source), "warnings": codes})  # fmt: skip
            for w in scene_warnings:
                warnings.append({"scene": len(scenes), **w})
            if truncated:
                warnings.append({"scene": len(scenes), "code": "source_text_truncated", "chars": SOURCE_TEXT_MAX_CHARS})
    from pipeline.length_fit import fit_targets  # length_fit 이 이 모듈을 가져오므로 여기서 가져온다

    if fit_info is not None:
        fitted, info = fit_targets([sc["role"] for sc in scenes], [sc["target_chars"] for sc in scenes], ctx.outline.get("minutes"))
        if info is not None:
            for sc, t in zip(scenes, fitted, strict=True):
                sc["target_chars"] = t
            fit_info.update(info)
    balance_templates(ctx, scenes, rows, warnings)
    # v4 모양: 이웃과 같은 모양이 이어지지 않게 장면마다 정한다 (배치 버전 4 만, media/v4_shape.py). 피할 수 없으면 경고만
    for r in v4_shape.assign_shapes(scenes):
        warnings.append({"scene": r["scene"], "code": "v4_shape_repeat", "shape": r["shape"]})
    for sc, row in zip(scenes, rows, strict=True):
        if v4_shape.FIELD in sc:
            row[v4_shape.FIELD] = dict(sc[v4_shape.FIELD])
    templates = [sc["template"] for sc in scenes]
    for i in range(len(templates) - REPEAT_LIMIT + 1):  # mock·real 공통 (경고만)
        if len(set(templates[i : i + REPEAT_LIMIT])) == 1 and (i == 0 or templates[i - 1] != templates[i]):
            run = REPEAT_LIMIT
            while i + run < len(templates) and templates[i + run] == templates[i]:
                run += 1
            warnings.append({"scene": i + 1, "code": "template_repeat", "template": templates[i], "count": run})
    return scenes, rows, warnings


# ---------------------------------------------------------------- 템플릿 배분: 바꿔 끼우기 (재요청 뒤에도 남은 것, mock 포함)

ADJACENT_COST = 100  # 이웃 반복 한 곳의 비용 (바꾸기 비용보다 훨씬 커서 이웃 반복을 먼저 없앤다)
SWAP_COST = 1
LAST_RESORT_COST = 2  # explain_lines -> explain_callout(SWAP_BADGE): 다른 바꾸기로 안 될 때만
# 바꿔 끼울 수 있는 템플릿 (원래 -> 후보). 글(title, bullets)은 그대로이고 추가 필드만 옮긴다. 역할·항목 수 조건은 swap_candidate.
# fanout·table·contrast·flow 는 hub·칸·라벨·순서가 사라져 바꾸지 않는다. 도입은 fix_intro 결과라 바꾸지 않는다.
SWAPS = {
    "explain_lines": ("explain_callout", "explain_checklist"),
    "explain_callout": ("explain_lines",),
    "explain_checklist": ("explain_lines",),
}


def swap_candidate(scene: dict, to: str) -> tuple[dict, int] | None:
    """최종 장면 scene 을 to 템플릿으로 바꾼 화면 후보 {template, title, bullets, 추가 필드}와 비용. 바꿀 수 없으면 None.

    - explain_lines -> explain_callout: 본문, 항목 1~2개. marks 그대로. tones 에 warn 이 있으면 badge "주의"·tone warn,
      없으면 badge SWAP_BADGE·tone info (마지막 수단, 비용 LAST_RESORT_COST). icons·tones 는 버린다.
    - explain_callout -> explain_lines: 본문. marks 그대로, tone warn 이면 tones 를 모두 warn. badge 는 버린다.
    - explain_lines -> explain_checklist: 정리(recap) 장면만 (본문 문장을 점검 항목으로 보이게 하지 않는다). 추가 필드는 버린다.
    - explain_checklist -> explain_lines: 본문·정리. 추가 필드 없음.
    항목 수 범위와 글 한도는 여기서 보지 않고 check_scene 이 본다."""
    frm, role, n = scene["template"], scene.get("role"), len(scene["bullets"])
    if to not in SWAPS.get(frm, ()):
        return None
    out: dict = {"template": to, "title": scene["title"], "bullets": list(scene["bullets"])}
    cost = SWAP_COST
    if frm == "explain_lines" and to == "explain_callout":
        if role != "body" or n > 2:
            return None
        warn = "warn" in (scene.get("tones") or [])
        out.update(badge=WARN_BADGE if warn else SWAP_BADGE, tone="warn" if warn else "info")
        cost = SWAP_COST if warn else LAST_RESORT_COST
        if scene.get("marks") is not None:
            out["marks"] = list(scene["marks"])
    elif frm == "explain_callout":
        if role != "body":
            return None
        if scene.get("marks") is not None:
            out["marks"] = list(scene["marks"])
        if scene.get("tone") == "warn":
            out["tones"] = ["warn"] * n
    elif frm == "explain_lines" and to == "explain_checklist":
        if role != "outro":
            return None
    elif role not in ("body", "outro"):  # explain_checklist -> explain_lines
        return None
    return out, cost


def _swapped_scene(scene: dict, screen: dict) -> dict:
    """scene 의 키 순서를 지키며 템플릿과 그 추가 필드만 screen(check_scene 이 정리한 화면) 것으로 바꾼다. preview 는 add_guide 가 다시 정한다."""
    old = set(EXPLAINER_FIELDS[scene["template"]]) | {"preview"}
    out: dict = {}
    for k, v in scene.items():
        if k == "template":
            out[k] = screen["template"]
        elif k == "bullets":
            out[k] = screen["bullets"]
            out.update({f: screen[f] for f in EXPLAINER_FIELDS[screen["template"]] if f in screen})
        elif k not in old:
            out[k] = v
    return out


def balance_templates(ctx: Context, scenes: list[dict], rows: list[dict], warnings: list[dict]) -> None:
    """최종 장면의 이웃 반복과 배분 초과를 바꿔 끼우기(SWAPS)로 줄인다 (제자리에서 고친다, 외부 호출 없음, 결정적).

    1) 장면마다 [원래 템플릿, 바꿀 수 있는 후보(check_scene 통과)] 중에서 (이웃 반복 수, 바꾸기 비용) 합이 가장 작은 조합을 고른다 (동적 계획법, 같으면 앞 후보).
    2) 그래도 상한(template_cap)을 넘은 템플릿은 뒤쪽 장면부터, 새 이웃 반복과 다른 템플릿의 상한 초과를 만들지 않는 후보로 바꾼다.
    바꾼 장면은 plan 행에 template_from(원래 템플릿)을 남기고 template_swapped 경고 {from, to, reason: adjacent|overuse|lines_share} 를 남긴다.
    남은 이웃 반복·초과는 make_scenes 가 template_adjacent·template_overuse 경고로 남긴다."""
    if not scenes:
        return
    by_id = {p.id: p for p in ctx.points}
    opts: list[list[tuple[str, dict, int]]] = []
    for sc, row in zip(scenes, rows, strict=True):
        options = [(sc["template"], sc, 0)]
        hay = None
        for to in SWAPS.get(sc["template"], ()):
            cand = swap_candidate(sc, to)
            if cand is None:
                continue
            if hay is None:
                hay = hay_for(ctx, sc["role"], [by_id[pid] for pid in row["points"] if pid in by_id])
            chk = check_scene(cand[0], hay)
            if chk.scene is not None:
                options.append((to, _swapped_scene(sc, chk.scene), cand[1]))
        opts.append(options)
    # 1) 이웃 반복 최소 (비용 같으면 앞 후보: 원래 템플릿 우선)
    table: list[list[tuple[int, int]]] = [[(c, -1) for _, _, c in opts[0]]]
    for i in range(1, len(opts)):
        row_costs = []
        for t, _, c in opts[i]:
            best: tuple[int, int] | None = None
            for k, (pt, _, _) in enumerate(opts[i - 1]):
                cost = table[i - 1][k][0] + c + (ADJACENT_COST if pt == t else 0)
                if best is None or cost < best[0]:
                    best = (cost, k)
            row_costs.append(best)  # type: ignore[arg-type]
        table.append(row_costs)
    pick = [0] * len(opts)
    pick[-1] = min(range(len(opts[-1])), key=lambda k: (table[-1][k][0], k))
    for i in range(len(opts) - 1, 0, -1):
        pick[i - 1] = table[i][pick[i]][1]
    reasons = {i: "adjacent" for i, k in enumerate(pick) if k != 0}
    # 2) 배분 초과 (뒤쪽 장면부터, 한 번에 하나씩)
    total = len(opts)
    for _ in range(total):
        chosen = [opts[i][k][0] for i, k in enumerate(pick)]
        counts = Counter(chosen)
        over = {t for t, c in counts.items() if c > template_cap(t, total)}
        moved = False
        for i in range(total - 1, -1, -1):
            if chosen[i] not in over:
                continue
            near = {chosen[j] for j in (i - 1, i + 1) if 0 <= j < total}
            alts = sorted((c, k) for k, (t, _, c) in enumerate(opts[i]) if k != pick[i] and t not in near
                          and counts[t] + 1 <= template_cap(t, total))  # fmt: skip
            if alts:
                pick[i] = alts[0][1]
                reasons[i] = "lines_share" if chosen[i] == "explain_lines" else "overuse"
                moved = True
                break
        if not moved:
            break
    for i, k in enumerate(pick):
        if k == 0:
            continue
        frm, (to, new, _) = scenes[i]["template"], opts[i][k]
        add_guide(new, ctx.section_titles)
        scenes[i] = new
        rows[i]["template"], rows[i]["icons"], rows[i]["template_from"] = to, new.get("icons"), frm
        rows[i]["warnings"] = [*rows[i]["warnings"], "template_swapped"]
        warnings.append({"scene": i + 1, "code": "template_swapped", "from": frm, "to": to, "reason": reasons[i]})


def section_label(index: int, title: str, version: int | None = None) -> str | None:
    """본문 장면 제목 위 섹션 라벨 "02 · 사용 제한" (배치 버전 3 부터, renderer explainer/v3.tsx SectionLabel). index 는 0부터.

    기존 scene 필드 label 을 쓴다 (새 필드 아님, 대본 프롬프트에 쓰지 않음). MAX_LABEL_CHARS 를 넘으면 넣지 않는다.
    배치 버전이 3 보다 작으면(되돌리기: LAYOUT_VERSION_DOC = 2) 넣지 않아 장면 입력이 예전과 같다. 도입·정리 장면은 부르지 않는다.
    """
    if (LAYOUT_VERSION_DOC if version is None else version) < 3:
        return None
    label = f"{index + 1:02d} · {title.strip()}"
    return label if title.strip() and len(label) <= MAX_LABEL_CHARS else None


def add_guide(scene: dict, section_titles: list[str]) -> bool:
    """대본 지시(script_gen guide): 도입이 섹션 목록이면 preview, 정리는 recap. 바뀌었으면 True.

    도입 대본이 "본론으로 이어 갑니다"(role:intro)를 따라 첫 섹션을 자세히 풀다 마커를 빠뜨린 실호출 결과(2026-10-23) 때문이다.
    """
    want = None
    if scene["role"] == "intro" and all(b in section_titles for b in scene["bullets"]):
        want = "preview"
    elif scene["role"] == "outro":
        want = "recap"
    # 렌더 표시: 목차 미리 보기 도입(explain_lines)은 섹션 이름을 처음부터 다 보여 준다 (renderer ExplainLines preview). 아니면 키를 뺀다
    show = want == "preview" and scene.get("template") == "explain_lines"
    preview_ok = scene.get("preview") is True if show else "preview" not in scene
    if scene.get("guide") == want and preview_ok:
        return False
    if want is None:
        scene.pop("guide", None)
    else:
        scene["guide"] = want
    if show:
        scene["preview"] = True
    else:
        scene.pop("preview", None)
    return True


MARKER_KINDS = frozenset({"marker_set", "marker_order", "marker_duplicate", "marker_format"})


def simplify_scene(ctx: Context, scene: dict, stage: int = 0) -> dict | None:
    """대본 마커 위반으로 실패한 도입·정리 장면을 explain_lines 로 단순하게 (단계마다 한 번 더 시도). 더 할 것이 없으면 None.

    도입: 1단계 = 섹션 제목 explain_lines (섹션 2개 이상, 한도 안, guide preview. 지금 장면과 같으면 건너뜀), 2단계 = 주제 항목 1개.
    정리: 1단계 = 강의 제목 항목 1개. stage 는 이 장면을 이미 단순화한 횟수 (0부터)."""
    o = ctx.outline
    options: list[dict] = []
    if scene["role"] == "intro":
        secs = ctx.section_titles[:INTRO_MAX_ITEMS]
        if len(secs) >= 2:
            options.append(lines_scene(scene["title"], secs))
        text = (o.get("topic") or o.get("title") or "").strip()
    elif scene["role"] == "outro":
        text = (o.get("title") or o.get("topic") or "").strip()
    else:
        return None
    if text:
        options.append(lines_scene(scene["title"], [text]))
    keep = {k: scene[k] for k in ("theme", "role", "target_chars", "source_text", "layout_version", "label") if k in scene}
    for new in options[stage:]:
        if check_explainer("explain_lines", new).error is not None:
            continue
        if scene.get("template") == "explain_lines" and scene.get("bullets") == new["bullets"]:
            continue  # 지금 장면과 같으면 다시 시도해도 같다
        out = {"section": scene["section"], "title": new["title"], "template": "explain_lines", "bullets": new["bullets"],
               "icons": new["icons"], "marks": new["marks"], **keep}  # fmt: skip
        if out["role"] == "intro":  # 섹션 제목 목록이면 preview (정리는 예전처럼 지시 없이)
            add_guide(out, ctx.section_titles)
        return out
    return None


def build_mock(ctx: Context) -> list[Slot]:
    slots = mock_slots(ctx)
    for s in slots:
        s.scene, s.origin = rule_scene(ctx, s), "rule"
    return slots


# ---------------------------------------------------------------- 프롬프트


def load_prompt_sections() -> dict[str, str]:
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


def _system(sec: dict[str, str]) -> str:
    catalog = "\n".join(f"{name} {', '.join(kos)}" for name, kos in icon_pick.catalog())
    return "\n\n".join([sec["system"], _fill(sec["rules"], {"CATALOG": catalog})])


def _chunks_block(ctx: Context, ids: list[str]) -> str:
    return "\n\n".join(f"[{cid}]\n{ctx.chunk_text(cid)}" for cid in ids)


FIELD_PATH = re.compile(r"scenes\.\d+\.[a-z_]+")


def failed_paths(detail: str | None) -> list[str]:
    """형식 오류 설명(LLMResponseError.detail)에서 어느 필드가 틀렸는지 경로만 (예: scenes.2.cells). 글 내용은 detail 에 없다."""
    return list(dict.fromkeys(FIELD_PATH.findall(detail or "")))[:4]


def build_prompts(ctx: Context, invalid_json: bool = False, field_paths: list[str] | None = None) -> tuple[str, str]:
    sec = load_prompt_sections()
    o = ctx.outline
    sources = (sec["sources:list"] + "\n" + _chunks_block(ctx, ctx.cited_ids())) if ctx.grounded else sec["sources:none"]
    user = _fill(sec["user"], {
        "TITLE": o.get("title") or o.get("topic") or "",
        "OBJECTIVES": "\n".join(f"- {t}" for t in o.get("objectives", [])) or "- (없음)",
        "SECTION_COUNT": str(len(ctx.section_titles)),
        "SECTIONS": "\n".join(f"{i}. {t}" for i, t in enumerate(ctx.section_titles, 1)),
        "POINT_COUNT": str(len(ctx.points)),
        "POINTS": "\n".join(f"{p.id} | {p.section_title} | {p.text} | {', '.join(p.sources) or '-'}" for p in ctx.points),
        "SOURCES": sources,
    })  # fmt: skip
    if invalid_json:
        user += "\n\n" + sec["violation:invalid_json"]
        if field_paths:  # 어느 필드가 틀렸는지 경로만 알려 준다 (응답 원문은 붙이지 않는다)
            user += "\n" + _fill(sec["violation:invalid_fields"], {"PATHS": ", ".join(field_paths)})
            if any(path.endswith((".cells", ".texts")) for path in field_paths):
                user += "\n" + sec["violation:invalid_cells"]
    return _system(sec), user


def _describe(sec: dict[str, str], v: dict) -> str:
    if v["code"] == "too_many_points":
        return _fill(sec["violation:too_many_points"], {"TOTAL": str(v["total"]), "MAX": str(MAX_POINTS_PER_SCENE)})
    if v["code"] == "contract":
        return _fill(sec["violation:contract"], {"DETAIL": v["detail"]})
    return _fill(sec["violation:ungrounded"], {"WORDS": ", ".join(f"'{w}'" for w in v["words"])})


def _describe_repeat(sec: dict[str, str], slot: Slot) -> list[str]:
    out = []
    if slot.repeat is not None:
        out.append(_fill(sec["violation:repeat"], {"TEMPLATE": slot.repeat["template"], "NEIGHBORS": ", ".join(slot.repeat["neighbors"])}))
    if slot.overuse is not None:
        o = slot.overuse
        out.append(_fill(sec["violation:overuse"], {"TEMPLATE": o["template"], "TOTAL": str(o["total"]), "COUNT": str(o["count"]),
                                                    "MAX": str(o["max"]), "NEIGHBORS": ", ".join(o["neighbors"]) or "-"}))  # fmt: skip
    return out


def build_retry_prompts(ctx: Context, problems: list[tuple[int, Slot]]) -> tuple[str, str]:
    sec = load_prompt_sections()
    blocks = []
    for idx, slot in problems:
        if slot.role == "body":
            pts = "\n".join(f"- {p.id}: {p.text}" for p in slot.points)
            src = _chunks_block(ctx, ctx.cited_ids(slot.points)) or "(없음)"
        else:
            pts = "(없음: 도입·정리 장면)"
            src = (intro_source(ctx) if slot.role == "intro" else outro_source(ctx))[0]
        blocks.append(_fill(sec["problem"], {
            "INDEX": str(idx), "ROLE": slot.role, "POINTS": pts, "SOURCES": src,
            "VIOLATIONS": "\n".join([*(_describe(sec, v) for v in slot.violations), *_describe_repeat(sec, slot)]),
            "PREVIOUS": json.dumps(slot.raw, ensure_ascii=False),
        }))  # fmt: skip
    user = _fill(sec["retry"], {"COUNT": str(len(problems)), "PROBLEMS": "\n\n".join(blocks)})
    return _system(sec), user


# ---------------------------------------------------------------- real: 응답 정리, 검증, 재요청


def _raw(sc: SceneOut) -> dict:
    raw = sc.model_dump()
    for k in ("labels", "texts"):  # 새로 생긴 선택 필드는 없으면 키를 빼서, 쓰지 않는 장면의 재요청 글이 예전과 같게
        if raw.get(k) is None:
            del raw[k]
    return raw


def arrange(ctx: Context, out: ScenesOut) -> tuple[list[Slot], list[dict]]:
    """응답을 도입 / 본문(목차 순서, 핵심 내용마다 정확히 한 번) / 정리 칸으로 맞춘다.

    순서가 틀리거나 겹치거나 섹션을 넘는 장면은 버리고, 빠진 핵심 내용은 규칙 장면으로 채운다 (경고).
    핵심 내용이 3개를 넘는 장면(순서·섹션은 맞음)은 버리지 않고 ≤3개씩 균등하게 나눈 칸들로 만든다 (scene_split 경고).
    나눈 칸은 원래 응답(raw)을 그대로 갖고 generate 가 too_many_points 위반으로 재요청한다 (목차 전체를 다시 부르지 않는다).
    """
    warnings: list[dict] = []
    items = list(out.scenes)
    intro = items.pop(0) if items and items[0].role == "intro" else None
    outro = items.pop() if items and items[-1].role == "outro" else None
    if intro is None:
        warnings.append({"code": "intro_missing"})
    if outro is None:
        warnings.append({"code": "outro_missing"})
    order = [p.id for p in ctx.points]
    by_id = {p.id: p for p in ctx.points}
    pos = {pid: i for i, pid in enumerate(order)}
    slots: list[Slot] = [Slot("intro", [], _raw(intro) if intro else None, origin="llm" if intro else "rule_fill")]
    nxt = 0
    for k, sc in enumerate(items):
        ids = list(sc.points)
        ok = (sc.role == "body" and ids and all(i in pos for i in ids) and pos[ids[0]] >= nxt
              and ids == order[pos[ids[0]] : pos[ids[0]] + len(ids)]
              and len({by_id[i].section for i in ids}) == 1)  # fmt: skip
        if not ok:
            warnings.append({"code": "scene_dropped", "index": k + 1, "points": [i for i in ids if isinstance(i, str)]})
            continue
        while nxt < pos[ids[0]]:
            warnings.append({"code": "point_missing", "point": order[nxt]})
            slots.append(Slot("body", [by_id[order[nxt]]], origin="rule_fill"))
            nxt += 1
        if len(ids) > MAX_POINTS_PER_SCENE:
            parts = -(-len(ids) // MAX_POINTS_PER_SCENE)  # 올림: 균등하게 (4개 -> 2+2, 7개 -> 3+2+2)
            warnings.append({"code": "scene_split", "index": k + 1, "points": ids, "parts": parts})
            at = 0
            for j in range(parts):
                size = len(ids) // parts + (1 if j < len(ids) % parts else 0)
                chunk = ids[at : at + size]
                slots.append(Slot("body", [by_id[i] for i in chunk], _raw(sc), origin="llm", split_from=len(ids)))
                at += size
        else:
            slots.append(Slot("body", [by_id[i] for i in ids], _raw(sc), origin="llm"))
        nxt = pos[ids[0]] + len(ids)
    while nxt < len(order):
        warnings.append({"code": "point_missing", "point": order[nxt]})
        slots.append(Slot("body", [by_id[order[nxt]]], origin="rule_fill"))
        nxt += 1
    slots.append(Slot("outro", [], _raw(outro) if outro else None, origin="llm" if outro else "rule_fill"))
    return slots, warnings


def fix_intro(ctx: Context, slot: Slot, warnings: list[dict]) -> None:
    """도입 항목 수를 코드로 보장한다 (다시 부르지 않는다).

    - 섹션이 1개이고 핵심 내용 주제어 도입(points_intro)을 만들 수 있으면 그것을 쓴다.
    - 섹션이 2~4개인데 LLM 도입의 항목 수가 섹션 수와 다르면 규칙 도입(mock_intro, 섹션 제목 그대로)으로 바꾸고 intro_count_fixed 경고.
    - 섹션이 5개 이상이면 템플릿 한도(최대 4개) 때문에 그대로 둔다. 장면이 없는(계약·근거 위반) 도입은 finalize 가 규칙 도입으로 채운다."""
    if slot.role != "intro":
        return
    if (sc := points_intro(ctx, slot.scene)) is not None:
        slot.scene, slot.origin, slot.violations, slot.warnings = sc, "rule_intro", [], []
        return
    n = len(ctx.section_titles)
    if slot.scene is not None and 2 <= n <= INTRO_MAX_ITEMS and len(slot.scene["bullets"]) != n:
        warnings.append({"code": "intro_count_fixed", "items": len(slot.scene["bullets"]), "sections": n})
        slot.scene, slot.origin, slot.violations, slot.warnings = mock_intro(ctx), "rule_intro", [], []


def validate_slot(ctx: Context, slot: Slot) -> None:
    chk = check_scene(slot.raw or {}, hay_for(ctx, slot.role, slot.points))
    slot.violations, slot.warnings = chk.violations, chk.warnings
    slot.scene = chk.scene if not chk.violations else None


def _template_of(slot: Slot) -> str | None:
    if slot.scene is not None:
        return slot.scene["template"]
    return (slot.raw or {}).get("template")


def mark_adjacent(slots: list[Slot]) -> None:
    """검사를 통과한 LLM 장면 둘이 바로 이웃하고 템플릿이 같으면 뒤 칸에 repeat 표시 (재요청 대상).

    표시한 칸 바로 다음 쌍은 건너뛴다: 3연속이면 가운데만, 4연속이면 2·4번째 (표시한 칸이 바뀌면 모두 풀린다).
    규칙으로 채운 칸(rule_fill)이 낀 이웃은 LLM 이 고칠 수 없어 표시하지 않는다 (마지막 경고만).
    """
    skip = False
    for i in range(1, len(slots)):
        a, b = slots[i - 1], slots[i]
        same = all(s.origin == "llm" and s.scene is not None for s in (a, b)) and a.scene["template"] == b.scene["template"]  # type: ignore[index]
        if same and not skip:
            near = [_template_of(s) for s in slots[i - 1 : i + 2] if s is not b]
            b.repeat = {"template": b.scene["template"], "neighbors": list(dict.fromkeys(t for t in near if t))}  # type: ignore[index]
            skip = True
        else:
            skip = False


def template_cap(template: str, total: int) -> int:
    """장면 total 개짜리 덱에서 template 을 쓸 수 있는 최대 개수 (내림). explain_lines 는 1/3, 나머지는 40%."""
    return total // LINES_SHARE_DEN if template == "explain_lines" else total * SHARE_NUM // SHARE_DEN


def mark_overuse(slots: list[Slot]) -> None:
    """배분 상한(template_cap)을 넘은 템플릿마다 넘친 개수만큼 LLM 본문 칸에 overuse 표시 (재요청 대상).

    고르는 순서: 이웃 반복 표시가 이미 있는 칸(어차피 재요청) 먼저, 그다음 뒤쪽 칸부터. 도입·정리와 규칙으로 채운 칸은 표시하지 않는다.
    장면 수는 칸 수로 센다 (finalize 에서 대신 쓰는 장면이 나뉘면 달라질 수 있어 최종 검사는 balance_templates 가 다시 한다)."""
    templates = [_template_of(s) for s in slots]
    total = len(slots)
    for t, count in Counter(x for x in templates if x).items():
        cap = template_cap(t, total)
        if count <= cap:
            continue
        cands = [i for i, s in enumerate(slots) if s.role == "body" and s.origin == "llm" and s.scene is not None and templates[i] == t]
        cands.sort(key=lambda i: (slots[i].repeat is None, -i))
        for i in cands[: count - cap]:
            near = [templates[j] for j in (i - 1, i + 1) if 0 <= j < total]
            slots[i].overuse = {"template": t, "count": count, "max": cap, "total": total,
                                "neighbors": list(dict.fromkeys(x for x in near if x))}  # fmt: skip


def adjacent_warnings(scenes: list[dict]) -> list[dict]:
    """최종 장면에서 바로 이웃한 두 장면의 템플릿이 같은 곳 (mock·real, 경고만 남기고 통과)."""
    return [{"scene": i + 1, "code": "template_adjacent", "template": scenes[i]["template"]}
            for i in range(1, len(scenes)) if scenes[i]["template"] == scenes[i - 1]["template"]]  # fmt: skip


def overuse_warnings(scenes: list[dict]) -> list[dict]:
    """최종 장면에서 배분 상한(template_cap)을 넘은 템플릿마다 template_overuse 경고 하나 (mock·real, 경고만)."""
    total = len(scenes)
    out = []
    for t, count in sorted(Counter(sc["template"] for sc in scenes).items()):
        cap = template_cap(t, total)
        if count > cap:
            out.append({"code": "template_overuse", "template": t, "count": count, "max": cap, "total": total})
    return out


@dataclass
class GenResult:
    slots: list[Slot]
    calls: int
    warnings: list[dict]


def generate(llm: LLMProvider, ctx: Context) -> GenResult:
    """덱 하나에 한 번 호출. 응답이 형식에 안 맞으면 틀린 필드 경로를 알려 주며 최대 MAX_FORMAT_ATTEMPTS 회까지 다시 부른다.
    그래도 안 맞으면 ScenesGenError. 형식이 맞은 뒤 문제 있는 장면만 모아 한 번 더 부르는 재요청은 첫 호출이 통과했을 때만 (총 호출 최대 3회). LLMError 는 그대로."""
    calls = 0
    out: ScenesOut | None = None
    details: list[str] = []
    attempts: list[dict] = []
    paths: list[str] = []
    for attempt in range(1, MAX_FORMAT_ATTEMPTS + 1):
        system, user = build_prompts(ctx, invalid_json=attempt > 1, field_paths=paths)
        calls += 1
        try:
            out = llm.generate_json(system, user, ScenesOut)
            break
        except LLMResponseError as e:
            details.append(f"[{attempt}] {e.detail or 'invalid'}")
            attempts.append({"attempt": attempt, "detail": e.detail or "invalid", "raw": getattr(e, "raw", None)})
            paths = failed_paths(e.detail)
            continue
    if out is None:
        err = ScenesResponseError("invalid_json")
        err.attempts = attempts
        err.reason = f"invalid_json x{calls}: {'; '.join(details)} (핵심 내용 {len(ctx.points)}개, 섹션 {len(ctx.section_titles)}개, {ctx.outline.get('minutes')}분)"
        raise err
    slots, warnings = arrange(ctx, out)
    if calls > 1:
        warnings.append({"code": "retry_invalid_json"})
    for s in slots:
        if s.raw is None:
            s.scene, s.origin = rule_scene(ctx, s), "rule_fill"
        else:
            validate_slot(ctx, s)
            if s.split_from:  # 나눈 칸의 글은 원래 장면 전체 글이라 그대로 쓰지 않고 재요청한다
                s.violations = [{"code": "too_many_points", "total": s.split_from}, *s.violations]
                s.scene = None
    mark_adjacent(slots)
    mark_overuse(slots)
    problems = [(i + 1, s) for i, s in enumerate(slots) if s.raw is not None and (s.violations or s.repeat or s.overuse)]
    if problems and calls < 2:
        system, user = build_retry_prompts(ctx, problems)
        calls += 1
        try:
            again = llm.generate_json(system, user, ScenesOut).scenes
        except LLMResponseError:
            again = []
            warnings.append({"code": "retry_invalid_json"})
        for k, (_, slot) in enumerate(problems):
            new = again[k] if k < len(again) else None
            if new is None or [p for p in new.points] != [p.id for p in slot.points]:
                if new is not None:
                    warnings.append({"code": "retry_points_changed", "points": [p.id for p in slot.points]})
                continue
            first = slot.violations
            kept = (slot.raw, slot.scene, slot.warnings)
            slot.raw = _raw(new)
            validate_slot(ctx, slot)
            if slot.scene is not None:
                slot.origin = "llm_retry"
            elif not first:  # 이웃 반복·배분 초과만 있던 멀쩡한 장면: 새 응답이 안 맞으면 원래 장면을 그대로 쓴다
                slot.raw, slot.scene, slot.warnings = kept
                slot.violations = []
            elif not slot.violations:
                slot.violations = first
    fix_intro(ctx, slots[0], warnings)
    for s in slots:
        if s.raw is not None and s.scene is None:
            s.origin = "fallback"  # finalize 가 explain_lines [핵심 내용 글] 로 대신한다
    return GenResult(slots, calls, warnings)


# ---------------------------------------------------------------- 예상 (dry-run, real 확인)


def estimate(ctx: Context, model: str, max_tokens: int, max_input_chars: int) -> dict:
    system, user = build_prompts(ctx)
    chars = len(system) + len(user)
    n_scenes = len(ctx.points) + 2
    out_chars = OUTPUT_CHARS_PER_SCENE * n_scenes
    lo_t, hi_t = TOKENS_PER_CHAR
    in_tok = (round(chars * lo_t), round(chars * hi_t))
    out_tok = (round(out_chars * lo_t), min(max_tokens, round(out_chars * hi_t)))
    retry_chars = len(system) + out_chars + 3000  # 재요청: 문제 장면 + 근거 글 + 이전 응답 (전부 문제일 때의 근사)
    costs = {}
    for m in PRICE_PER_MTOK:
        lo = estimate_cost(in_tok[0], out_tok[0], m)
        hi = estimate_cost(in_tok[1], max_tokens, m) + estimate_cost(round(retry_chars * hi_t), max_tokens, m)
        costs[m] = {"min_usd": round(lo, 5), "max_usd": round(hi, 5), "price_note": PRICE_NOTES.get(m)}
    return {"input_chars": chars, "max_input_chars": max_input_chars, "exceeded": chars > max_input_chars,
            "retry_input_chars": retry_chars, "input_tokens": list(in_tok), "output_tokens": list(out_tok),
            "max_tokens": max_tokens, "calls": 1, "calls_max": MAX_FORMAT_ATTEMPTS, "model": model, "costs": costs,
            "tokens_per_char": list(TOKENS_PER_CHAR)}  # fmt: skip


def format_estimate(est: dict) -> list[str]:
    lines = [
        f"장면 구성 프롬프트 {est['input_chars']:,}자 / 상한 {est['max_input_chars']:,}자"
        + (" → 상한 초과, 호출하지 않음" if est["exceeded"] else "") + f" (재요청 때 약 {est['retry_input_chars']:,}자)",
        f"예상 토큰 (추정, 글자당 {est['tokens_per_char'][0]}~{est['tokens_per_char'][1]}토큰): 입력 {est['input_tokens'][0]:,}~"
        f"{est['input_tokens'][1]:,}, 출력 {est['output_tokens'][0]:,}~{est['output_tokens'][1]:,} (max_tokens {est['max_tokens']:,})",
        f"Claude 장면 구성 호출 {est['calls']}회 (재요청 포함 최대 {est['calls_max']}회), 모델 {est['model']}",
    ]  # fmt: skip
    for m, c in est["costs"].items():
        note = f", {c['price_note']}" if c["price_note"] else ""
        mark = " ← 사용" if m == est["model"] else ""
        lines.append(f"  {m}: 약 ${c['min_usd']}~${c['max_usd']} (추정{note}){mark}")
    return lines


def cli_confirm() -> bool:
    if not sys.stdin or not sys.stdin.isatty():
        raise ScenesAborted("비대화형이라 확인할 수 없습니다. 실행하려면 --yes 를 붙이세요 (호출 0회)")
    try:
        answer = input("계속할까요? [y/N] ")
    except EOFError:
        return False
    return answer.strip().lower() in ("y", "yes")


def make_scenes_llm(settings: Settings, model: str, *, http_post=None, cost_log_path: Path | None = None) -> ClaudeLLM:
    """이 단계에서만 입력·출력 상한을 올린 ClaudeLLM. 전체 설정(LLM_MAX_INPUT_CHARS 등)은 그대로."""
    key = settings.anthropic_api_key if http_post is None else "replay-no-key"
    return ClaudeLLM(key, model=model, max_tokens=settings.llm_scenes_max_tokens,
                     max_input_chars=settings.llm_scenes_max_input_chars,
                     http_post=http_post, cost_log_path=cost_log_path)  # fmt: skip


# ---------------------------------------------------------------- 실행


def scene_rows_text(scenes: list[dict], rows: list[dict]) -> list[str]:
    """터미널 표 (화면 글은 앞부분만)."""
    out = []
    for sc, r in zip(scenes, rows, strict=True):
        head = sc.get("hub") or sc.get("badge")
        text = " / ".join(sc["bullets"])
        text = (f"[{head}] " if head else "") + (text if len(text) <= 40 else text[:39] + "…")
        out.append(f"  {r['scene']:2d}. {sc['template']:<15} {r['origin']:<9} {','.join(r['points']) or r['role']:<14} {text}")
    return out


def build_plan(ctx: Context, scenes: list[dict], rows: list[dict], warnings: list[dict], llm_info: dict) -> dict:
    o = ctx.outline
    return {
        "version": SCHEMA_VERSION,
        "outline": {"title": o.get("title"), "content_sha256": o["review"]["content_sha256"], "grounding": o.get("grounding")},
        "sources_sha256": ctx.sources.sha256 if ctx.sources else None,
        "llm": llm_info,
        "constants": {"target_chars": TARGET_CHARS, "merged_chars_per_point": MERGED_CHARS_PER_POINT,
                      "max_target_chars": MAX_TARGET_CHARS, "source_text_max_chars": SOURCE_TEXT_MAX_CHARS, "theme": THEME},
        "scenes": rows,
        "warnings": warnings,
        "summary": {"scenes": len(scenes), "points": len(ctx.points), "sections": len(ctx.section_titles),
                    "templates": dict(sorted(Counter(sc["template"] for sc in scenes).items())),
                    "origins": dict(sorted(Counter(r["origin"] for r in rows).items())),
                    "warnings": dict(sorted(Counter(w["code"] for w in warnings).items()))},
    }  # fmt: skip


def write_outputs(out_dir: Path, scenes: list[dict], plan: dict) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    stale = out_dir / "errors.json"
    if stale.exists():
        stale.unlink()
    (out_dir / "scenes_input.json").write_text(json.dumps({"scenes": scenes}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def format_failure_record(e: ScenesGenError) -> dict:
    """형식 실패의 오류 기록 (작업 폴더 errors.json). 시도별 틀린 필드 설명과 응답 원문 앞 RAW_KEEP_CHARS 자. 키·헤더는 없다."""
    attempts = [{"attempt": a["attempt"], "detail": a["detail"], "raw": (a.get("raw") or "")[:RAW_KEEP_CHARS]} for a in getattr(e, "attempts", [])]
    return {"code": "invalid_json", "reason": getattr(e, "reason", ""), "attempts": attempts}


def write_format_failure(out_dir: Path, e: ScenesGenError) -> None:
    """형식 실패 응답 원문을 out_dir/errors.json 에 남긴다. 다음에 새 모양이 나오면 이 파일을 본다 (사용자 화면·api.log 에는 원문이 없다)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "errors.json").write_text(json.dumps(format_failure_record(e), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def make_scenes(ctx: Context, llm: LLMProvider | None, model_label: str = "mock") -> tuple[list[dict], dict]:
    """(scenes_input 장면들, plan dict). 파일을 쓰지 않는다. llm=None 이면 mock."""
    if llm is None:
        slots, gen_warnings, llm_info = build_mock(ctx), [], {"mode": "mock", "model": "mock", "calls": 0}
    else:
        gen = generate(llm, ctx)
        slots, gen_warnings, llm_info = gen.slots, gen.warnings, {"mode": "real", "model": model_label, "calls": gen.calls}
    fit_info: dict | None = {} if llm is not None else None  # 목표 줄이기는 진짜 실행만 (mock 결과는 그대로)
    scenes, rows, warnings = finalize(ctx, slots, fit_info)
    warnings += adjacent_warnings(scenes) + overuse_warnings(scenes)  # balance_templates 뒤에도 남은 것 (mock·real 공통, 경고만)
    plan = build_plan(ctx, scenes, rows, gen_warnings + warnings, llm_info)
    if fit_info:  # 목표를 줄인 때만 (그렇지 않으면 plan 은 예전과 같다)
        plan["target_fit"] = fit_info
    return scenes, plan


def run_outline_to_scenes(
    *,
    outline_path: Path,
    out_dir: Path,
    sources_path: Path | None = None,
    llm: LLMProvider | None = None,
    model_label: str = "mock",
    max_input_chars: int | None = None,
    max_tokens: int | None = None,
    confirm: Callable[[], bool] | None = None,
    yes: bool = False,
    dry_run: bool = False,
    say: Callable[[str], None] = print,
) -> dict:
    """llm=None 이면 mock. 성공하면 plan dict (dry_run 이면 예상 dict, 파일 안 씀)."""
    ctx = load_context(outline_path, sources_path)
    settings = get_settings()
    max_input_chars = max_input_chars or settings.llm_scenes_max_input_chars
    max_tokens = max_tokens or settings.llm_scenes_max_tokens
    est_model = model_label if model_label in PRICE_PER_MTOK else settings.llm_model
    est = estimate(ctx, est_model, max_tokens, max_input_chars)
    if dry_run:
        scenes, plan = make_scenes(ctx, None)
        say(f"[dry-run] 외부 호출 0회, 파일 안 씀. 핵심 내용 {len(ctx.points)}개 → mock 장면 {len(scenes)}개")
        for line in scene_rows_text(scenes, plan["scenes"]):
            say(f"[dry-run] {line}")
        for line in format_estimate(est):
            say(f"[dry-run] {line}")
        return {"dry_run": True, "scenes": len(scenes), "estimate": est}
    out_dir = Path(out_dir)
    if llm is not None:
        for line in format_estimate(est):
            say(line)
        if est["exceeded"]:
            raise ScenesLimitError(f"프롬프트 {est['input_chars']:,}자가 상한 {max_input_chars:,}자를 넘어 호출하지 않았습니다 "
                                   "(LLM_SCENES_MAX_INPUT_CHARS 또는 --max-input-chars)")  # fmt: skip
        if not yes and not (confirm or cli_confirm)():
            raise ScenesAborted("사용자가 취소했습니다 (호출 0회)")
    try:
        scenes, plan = make_scenes(ctx, llm, model_label)
    except (ScenesGenError, LLMError) as e:
        out_dir.mkdir(parents=True, exist_ok=True)
        err = {"code": "llm_error" if isinstance(e, LLMError) else ("invalid_json" if str(e) == "invalid_json" else "scene_failed")}
        if isinstance(e, ScenesResponseError) and getattr(e, "attempts", None):
            err = format_failure_record(e)  # 시도별 틀린 필드와 응답 원문 앞부분 (code 는 그대로 invalid_json)
        if isinstance(e, LLMError):
            err.update({k: getattr(e, k) for k in ("status", "error_type", "request_id") if getattr(e, k, None)})
        (out_dir / "errors.json").write_text(json.dumps(err, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if isinstance(e, LLMError):
            raise ScenesGenError(f"Claude 호출 실패로 중단했습니다 (errors.json): {type(e).__name__}") from e
        if str(e) == "invalid_json":
            new = ScenesResponseError("두 번 모두 JSON 형식이 아니어서 장면을 만들지 못했습니다 (errors.json)")
            new.reason = getattr(e, "reason", "")  # 새로 던져도 로그용 사유는 이어 준다
            new.attempts = getattr(e, "attempts", [])
            raise new from None
        raise
    write_outputs(out_dir, scenes, plan)
    return plan


def _replay_post(url: str, headers: dict, body: bytes) -> tuple[int, bytes]:
    raise LLMError("캐시 없음: --replay 는 호출하지 않습니다. 목차·자료·모델·상한이 처음과 같아야 캐시를 찾습니다")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline.outline_to_scenes", description="승인된 outline.json -> scenes_input.json (설명형)")
    ap.add_argument("--outline", type=Path, required=True, help="승인된 outline.json (pipeline.outline_md apply --approve)")
    ap.add_argument("--sources", type=Path, help="목차를 승인할 때 쓴 sources.json (자료로 만든 목차면 필수)")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--llm", choices=["mock", "real"], default="mock", help="real 은 실제 API 호출(비용)")
    ap.add_argument("--model", help="모델 ID (기본: 설정 LLM_MODEL)")
    ap.add_argument("--max-input-chars", type=int, help="프롬프트 글자 수 상한 (기본: LLM_SCENES_MAX_INPUT_CHARS, 2만)")
    ap.add_argument("--dry-run", action="store_true", help="mock 장면 목록과 예상 호출·비용만 (외부 호출 0회, 파일 안 씀)")
    ap.add_argument("--yes", action="store_true", help="real 확인 프롬프트를 건너뜀 (비대화형 실행에 필요)")
    ap.add_argument("--replay", action="store_true", help="캐시된 응답만 사용 (호출 불가, 키 불필요)")
    args = ap.parse_args(argv)
    settings = get_settings()
    model = args.model or settings.llm_model
    llm: LLMProvider | None = None
    label = "mock"
    try:
        if args.replay:
            llm, label = make_scenes_llm(settings, model, http_post=_replay_post, cost_log_path=Path(os.devnull)), model
        elif args.llm == "real" and not args.dry_run:
            llm, label = make_scenes_llm(settings, model), model
        plan = run_outline_to_scenes(outline_path=args.outline, out_dir=args.out, sources_path=args.sources, llm=llm,
                                     model_label=label if not args.dry_run else model, max_input_chars=args.max_input_chars,
                                     yes=args.yes or args.replay, dry_run=args.dry_run)  # fmt: skip
    except (OutlineNotApproved, ScenesInputError, ScenesLimitError, ScenesAborted, ScenesGenError, LLMError) as e:
        if isinstance(e.__cause__, LLMError):
            print(f"error: {e.__cause__}", file=sys.stderr)
        print(f"error: {e}", file=sys.stderr)
        return 1
    if args.dry_run:
        return 0
    s = plan["summary"]
    print(f"핵심 내용 {s['points']}개 → 장면 {s['scenes']}개, 호출 {plan['llm']['calls']}회, 경고 {len(plan['warnings'])}개")
    print("템플릿: " + ", ".join(f"{k} {v}" for k, v in s["templates"].items()))
    for w in plan["warnings"]:
        print(f"⚠ 장면 {w.get('scene', '-')} {w['code']}")
    print(f"wrote {args.out / 'scenes_input.json'}, {args.out / 'plan.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

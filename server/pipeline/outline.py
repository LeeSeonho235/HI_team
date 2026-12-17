"""강의 목차 만들기 (OUTLINE): python -m pipeline.outline --topic "..." [--sources sources.json] [--audience "..."] [--minutes N] --out <dir> [--llm mock|real]

주제와 참고 자료 조각(pipeline.sources 의 sources.json)으로 강의 목차를 만든다.
출력 <out>/outline.json (기준 데이터) + <out>/outline.md (사람이 읽고 고치는 파일, pipeline.outline_md apply 로 되돌림).
실패하면 <out>/errors.json 만 쓴다.

분량 (설명형 장면 하나 약 25초, 핵심 내용 하나 = 장면 하나):
  핵심 내용 P = round(분 x 60 / 25) - 2 (도입·정리 장면 몫), 섹션 S = ceil(P / 4) 를 2~5 로 자름, 섹션마다 2~5개, 전체 P±1.

검증 (Architecture.md 11-8):
  - JSON·스키마 오류: 1회 재요청, 그래도 JSON 이 하나도 없으면 중단 (errors.json).
  - 없는 조각 id, 출처 없는 핵심 내용(자료가 있을 때), 분량, 인용 조각에 없는 숫자·따옴표 낱말·영문(point_ungrounded):
    1회 재요청. 남으면 중단하지 않고 outline.json 의 warnings 와 outline.md 의 ⚠ 줄로 남긴다 (없는 id 는 빼고 경고).
  - 한글 낱말이 조각에 있는 비율이 낮음(point_weak_grounding), 한 문장 60자 초과(point_too_long): 재요청 없이 경고만.
  비교는 공백을 모두 지우고 한다 (한글 PDF 는 pdftotext 가 "규정이다 ."처럼 공백을 넣는다).
  CLAUDE.md 5번(재요청 뒤에도 실패하면 에러)과 다르게 JSON 오류만 중단한다. 사람이 outline.md 를 보고 고치는 단계라서다.

real 안전장치: 프롬프트 글자 수가 llm_outline_max_input_chars(기본 6만, 이 단계에서만) 이하인지 먼저 보고,
예상 토큰·비용을 보여 준 뒤 y/N 확인 (--yes 가 없고 터미널이 아니면 호출 0회). 캐시는 ClaudeLLM 의 tmp/llm_cache.
"""

import argparse
import hashlib
import json
import math
import os
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, Field

from core.config import Settings, get_settings
from providers.base import LLMProvider
from providers.llm.claude import PRICE_NOTES, PRICE_PER_MTOK, ClaudeLLM, LLMError, LLMResponseError, estimate_cost

PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "outline.md"
SCHEMA_VERSION = 1

SCENE_SECONDS = 25  # 설명형 장면 하나의 실측 길이 (약)
FIXED_SCENES = 2  # 도입·정리 장면
POINTS_PER_SECTION = 4  # 섹션 수 = ceil(P / 4)
MIN_SECTIONS, MAX_SECTIONS = 2, 5
MIN_PER_SECTION, MAX_PER_SECTION = 2, 5
POINT_TOLERANCE = 1  # 전체 핵심 내용 수 허용 폭 (±)
MIN_MINUTES, MAX_MINUTES = 2, 10
DEFAULT_MINUTES = 4
POINT_MAX_CHARS = 60  # 핵심 내용 한 문장 상한 (다음 단계 화면 문장: 한 줄 약 30자, 최대 2줄)
TITLE_MAX_CHARS = 20  # AI 목차의 강의 제목 상한 (공백 포함, prompts/outline.md 와 api/doc_flow.TITLE_MAX_CHARS 와 같은 숫자). 넘으면 한 번 다시 짓게 한다
WEAK_RATIO = 0.5  # 한글 낱말이 인용 조각에 있는 비율이 이보다 낮으면 경고만
NO_SOURCE_LABEL = "출처 없음(AI 지식)"
NO_TOPIC_HINT = "(사용자가 정하지 않음: 참고 자료를 읽고 강의 주제와 추천 제목을 스스로 정하세요. 자료의 첫 제목이나 파일 이름을 제목으로 그대로 쓰지 마세요)"

# 재요청하는 위반. 나머지(point_weak_grounding, point_too_long)는 경고만 한다.
RETRY_KINDS = frozenset({"invalid_json", "unknown_source_id", "point_no_source", "point_ungrounded",
                         "budget_points", "budget_sections", "budget_per_section", "title_too_long",
                         "source_uncovered"})  # fmt: skip

# 예상 토큰: 한국어 글자당 토큰 수는 아직 실측하지 않았다 (11-2). 범위로만 보여 준다.
TOKENS_PER_CHAR = (0.7, 1.0)
OUTPUT_CHARS_PER_POINT = 110  # 핵심 내용 60자 + 조각 id + JSON 기호
OUTPUT_CHARS_FIXED = 500  # 제목, 대상, 학습 목표, 섹션 제목

_PLACEHOLDER = re.compile(r"\{\{([A-Z0-9_]+)\}\}")
_SENTENCE_SPLIT = re.compile(r"(?<=[.?!。])\s+")
_QUOTED = re.compile(r"'([^'\n]{1,20})'|\"([^\"\n]{1,20})\"|‘([^’\n]{1,20})’|“([^”\n]{1,20})”")
# 숫자는 바로 뒤 단위 한 글자까지 본다 ("3분" ≠ "5분"). 조사는 붙이지 않는다 ("7700으로" -> "7700")
_NUMBER = re.compile(r"\d+(?:[.,:]\d+)*[일분시초개번자층쪽년월주명회차판장줄%]?")
_LATIN = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[-_.@][A-Za-z0-9]+)*")
_HANGUL = re.compile(r"[가-힣]+")
_STRIP_FOR_MATCH = re.compile(r"[\s*`]+")  # 공백과 Markdown 강조 기호는 비교에서 뺀다
# 낱말 끝 조사 (긴 것부터). 떼고 남는 글자가 2자 이상일 때만 뗀다.
_PARTICLES = ("으로서", "에서는", "에게는", "으로는", "까지", "부터", "에서", "에게", "으로", "처럼", "보다",
              "이나", "이며", "은", "는", "이", "가", "을", "를", "에", "의", "로", "와", "과", "도", "만")  # fmt: skip


class OutlineInputError(ValueError):
    """입력(sources.json, 옵션)이 규칙에 맞지 않음. 호출하지 않았다."""


class OutlineLimitError(ValueError):
    """입력 글자 수 상한 초과. 호출하지 않았다."""


class OutlineAborted(RuntimeError):
    """사용자가 거절했거나 확인할 수 없어 호출하지 않았다."""


class OutlineGenError(RuntimeError):
    """목차를 만들지 못함 (JSON 오류가 남음, API 오류). errors.json 에 기록했다."""


# ---------------------------------------------------------------- 모델 응답 스키마


class PointOut(BaseModel):
    text: str = Field(min_length=1)
    sources: list[str] = Field(default_factory=list)


class SectionOut(BaseModel):
    title: str = Field(min_length=1)
    points: list[PointOut] = Field(min_length=1)


class OutlineOut(BaseModel):
    title: str = Field(min_length=1)
    audience: str = ""
    objectives: list[str] = Field(min_length=1)
    sections: list[SectionOut] = Field(min_length=1)
    # AI 목차: 어떤 핵심 내용에도 인용하지 않은 조각 중 학습 내용이 없어 일부러 뺀 것 (표지·목차·인사말 등). outline.json 에는 넣지 않는다
    skipped: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class Violation:
    kind: str
    where: str = "outline"  # "S1.P2", "S1", "outline"
    detail: dict = field(default_factory=dict)


# ---------------------------------------------------------------- 분량


@dataclass(frozen=True)
class Budget:
    minutes: int
    points: int
    sections: int

    @property
    def points_range(self) -> tuple[int, int]:
        return max(1, self.points - POINT_TOLERANCE), self.points + POINT_TOLERANCE

    @property
    def sections_range(self) -> tuple[int, int]:
        return max(MIN_SECTIONS, self.sections - 1), min(MAX_SECTIONS, self.sections + 1)

    def as_dict(self) -> dict:
        return {"minutes": self.minutes, "points": self.points, "points_range": list(self.points_range),
                "sections": self.sections, "sections_range": list(self.sections_range),
                "per_section": [MIN_PER_SECTION, MAX_PER_SECTION], "point_max_chars": POINT_MAX_CHARS}  # fmt: skip


def budget(minutes: int) -> Budget:
    if not MIN_MINUTES <= minutes <= MAX_MINUTES:
        raise OutlineInputError(f"--minutes 는 {MIN_MINUTES}~{MAX_MINUTES} 사이여야 합니다 (받은 값 {minutes})")
    points = math.floor(minutes * 60 / SCENE_SECONDS + 0.5) - FIXED_SCENES  # .5 는 올림
    sections = min(MAX_SECTIONS, max(MIN_SECTIONS, math.ceil(points / POINTS_PER_SECTION)))
    return Budget(minutes, points, sections)


def cover_all_limits() -> tuple[int, int]:
    """AI 목차가 자료의 모든 주제를 넣느라 분량 목표를 넘을 때의 상한: (핵심 내용, 섹션). 10분 한도에 드는 개수까지."""
    from pipeline.length_fit import max_points_at  # 순환 import 방지

    return min(MAX_SECTIONS * MAX_PER_SECTION, max_points_at(MAX_MINUTES)), MAX_SECTIONS


# ---------------------------------------------------------------- 자료


@dataclass
class Chunk:
    id: str
    file: str
    loc: dict
    heading: str | None
    origin: str
    text: str


@dataclass
class Sources:
    path: Path | None
    sha256: str | None
    chunks: dict[str, Chunk]  # id -> 조각 (원문 순서 유지)

    @property
    def grounded(self) -> bool:
        return bool(self.chunks)


def load_sources(path: Path | None) -> Sources:
    if path is None:
        return Sources(None, None, {})
    try:
        raw = Path(path).read_bytes()
        data = json.loads(raw)
    except (OSError, ValueError) as e:
        raise OutlineInputError(f"sources.json 을 읽을 수 없습니다: {type(e).__name__}") from None
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("sources"), list):
        raise OutlineInputError("sources.json 형식이 아닙니다 (pipeline.sources 의 version 1 출력이어야 함)")
    chunks: dict[str, Chunk] = {}
    for s in data["sources"]:
        for c in s.get("chunks", []):
            chunks[c["id"]] = Chunk(c["id"], s["file"], c["loc"], c.get("heading"), c.get("origin", "body"), c["text"])
    if not chunks:
        raise OutlineInputError("sources.json 에 조각이 없습니다 (자료 없이 만들려면 --sources 를 빼세요)")
    return Sources(Path(path), hashlib.sha256(raw).hexdigest(), chunks)


def loc_label(chunk: Chunk) -> str:
    (key, val), = chunk.loc.items()
    label = {"line": f"{val}줄", "page": f"{val}쪽", "slide": f"슬라이드 {val}"}[key]
    return f"{chunk.file} {label}" + (" (노트)" if chunk.origin == "notes" else "")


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


def _sources_block(sec: dict[str, str], sources: Sources) -> str:
    if not sources.grounded:
        return ""
    parts = [sec["sources:list"]]
    for c in sources.chunks.values():
        head = f"[{c.id}] ({loc_label(c)}" + (f" · {c.heading}" if c.heading else "") + ")"
        parts.append(head + "\n" + c.text)
    return "\n\n".join(parts)


def build_prompts(
    topic: str,
    audience: str | None,
    b: Budget,
    sources: Sources,
    violations: list[Violation] | None = None,
    previous: OutlineOut | None = None,
    topic_given: bool = True,
) -> tuple[str, str]:
    """topic_given=False: 사용자가 주제 칸을 비웠다. topic 은 자료에서 임시로 뽑은 글이라 Claude 에게는 주제로 보여 주지 않고 (자료의 첫 제목을 베끼지 않게) 스스로 정하게 한다."""
    sec = load_prompt_sections()
    lo, hi = b.points_range
    points_max, sections_max = cover_all_limits()
    values = {
        "TOPIC": topic if topic_given else NO_TOPIC_HINT,
        "AUDIENCE": audience or "(지정 없음: 주제와 자료에 맞게 정해 audience 에 적으세요)",
        "MINUTES": str(b.minutes), "POINTS": str(b.points), "POINTS_LO": str(lo), "POINTS_HI": str(hi),
        "SECTIONS": str(b.sections), "PER_MIN": str(MIN_PER_SECTION), "PER_MAX": str(MAX_PER_SECTION),
        "POINT_MAX_CHARS": str(POINT_MAX_CHARS), "POINTS_MAX": str(points_max), "SECTIONS_MAX": str(sections_max),
        "SOURCES": _sources_block(sec, sources),
    }  # fmt: skip
    values["GROUNDING_RULES"] = _fill(sec["grounding:sources" if sources.grounded else "grounding:none"], values)
    user = _fill(sec["user"], values).strip()
    if violations:
        lines = [_describe(sec, v, b) for v in violations if v.kind in RETRY_KINDS]
        prev = previous.model_dump_json(indent=1) if previous is not None else "(JSON 이 아니어서 보여 줄 수 없음)"
        user += "\n\n" + _fill(sec["retry"], {"VIOLATIONS": "\n".join(lines), "PREVIOUS": prev})
    return sec["system"], user


def _where_text(where: str) -> str:
    m = re.fullmatch(r"S(\d+)(?:\.P(\d+))?", where)
    if not m:
        return "목차"
    return f"섹션 {m.group(1)}" + (f"의 {m.group(2)}번째 핵심 내용" if m.group(2) else "")


def _describe(sec: dict[str, str], v: Violation, b: Budget) -> str:
    d = v.detail
    values = {"WHERE": _where_text(v.where), "IDS": ", ".join(d.get("ids", [])),
              "WORDS": ", ".join(f"'{w}'" for w in d.get("missing", [])),
              "FOUND": str(d.get("found", "")), "LO": str(d.get("lo", "")), "HI": str(d.get("hi", "")),
              "TARGET": str(d.get("target", ""))}  # fmt: skip
    return _fill(sec[f"violation:{v.kind}"], values)


# ---------------------------------------------------------------- 검증


def squash(text: str) -> str:
    """비교용: 공백과 Markdown 강조 기호를 모두 지운다."""
    return _STRIP_FOR_MATCH.sub("", text)


def _strip_particle(word: str) -> str:
    for p in _PARTICLES:
        if word.endswith(p) and len(word) - len(p) >= 2:
            return word[: -len(p)]
    return word


def key_words(text: str) -> tuple[list[str], list[str]]:
    """(강한 낱말, 약한 낱말). 강한 것 = 숫자, 따옴표 안 낱말, 영문 표기. 약한 것 = 나머지 한글 낱말(조사 뗌, 2자 이상)."""
    strong: list[str] = []
    for m in _QUOTED.finditer(text):
        strong.append(next(g for g in m.groups() if g))
    strong += _NUMBER.findall(text)
    strong += _LATIN.findall(text)
    weak = []
    for tok in text.split():
        for m in _HANGUL.finditer(tok):
            if m.start() > 0 and (tok[m.start() - 1].isdigit() or tok[m.start() - 1] in "'\"’”"):
                continue  # 숫자·따옴표 뒤의 단위·조사 ("90일마다", "'모래톡'으로")
            w = _strip_particle(m.group())
            if len(w) >= 2:
                weak.append(w)
    return list(dict.fromkeys(strong)), list(dict.fromkeys(weak))


NUMBER_ONLY_SUFFIXES = "번호"  # 번호를 뜻하는 접미사: 숫자만 비교한다 ("7700번" = 원문 "내선 7700(보안 데스크)")
_NUMBER_ONLY = re.compile(rf"(\d+(?:[.,:]\d+)*)[{NUMBER_ONLY_SUFFIXES}]")


def has_word(word: str, hay: str) -> bool:
    """강한 낱말이 hay(이미 squash 한 글)에 있는지. 공백·대소문자 무시.

    번호 접미사(번, 호)가 붙은 숫자는 숫자만, 앞뒤가 다른 숫자에 붙지 않은 자리에서 찾는다 ("3번" 은 "30분" 으로 통과하지 않는다).
    """
    m = _NUMBER_ONLY.fullmatch(squash(word))
    if m:
        return re.search(rf"(?<!\d)(?<!\d[.,:]){re.escape(m.group(1))}(?!\d|[.,:]\d)", hay) is not None
    return squash(word).lower() in hay.lower()


def grounding_check(text: str, cited: str) -> tuple[list[str], float | None]:
    """(조각에 없는 강한 낱말, 약한 낱말이 조각에 있는 비율 또는 None). 공백을 무시하고 비교한다."""
    hay = squash(cited)
    strong, weak = key_words(text)
    missing = [w for w in strong if not has_word(w, hay)]
    ratio = None
    if weak:
        ratio = sum(1 for w in weak if w in hay) / len(weak)
    return missing, ratio


def count_sentences(text: str) -> int:
    return len([s for s in _SENTENCE_SPLIT.split(text.strip()) if s])


def validate_outline(out: OutlineOut, b: Budget, sources: Sources, cover_all: bool = False) -> list[Violation]:
    """cover_all (AI 목차, 자료 있을 때): 자료의 모든 주제를 넣어야 하므로 분량 목표의 상한 대신 cover_all_limits 까지 받고,
    어떤 핵심 내용에도 인용되지 않았고 skipped 에도 없는 조각을 source_uncovered 로 알린다."""
    vs: list[Violation] = []
    cover_all = cover_all and sources.grounded
    total = sum(len(s.points) for s in out.sections)
    lo, hi = b.points_range
    slo, shi = b.sections_range
    if cover_all:
        hi, shi = max(hi, cover_all_limits()[0]), max(shi, cover_all_limits()[1])
    if not lo <= total <= hi:
        vs.append(Violation("budget_points", detail={"found": total, "lo": lo, "hi": hi, "target": b.points}))
    if not slo <= len(out.sections) <= shi:
        vs.append(Violation("budget_sections", detail={"found": len(out.sections), "lo": slo, "hi": shi, "target": b.sections}))
    for si, sec in enumerate(out.sections, start=1):
        n = len(sec.points)
        if not MIN_PER_SECTION <= n <= MAX_PER_SECTION:
            vs.append(Violation("budget_per_section", f"S{si}", {"found": n, "lo": MIN_PER_SECTION, "hi": MAX_PER_SECTION}))
        for pi, p in enumerate(sec.points, start=1):
            where = f"S{si}.P{pi}"
            chars, sents = len(p.text.strip()), count_sentences(p.text)
            if chars > POINT_MAX_CHARS or sents > 1:
                vs.append(Violation("point_too_long", where, {"chars": chars, "max": POINT_MAX_CHARS, "sentences": sents}))
            unknown = [i for i in p.sources if i not in sources.chunks]
            if unknown:
                vs.append(Violation("unknown_source_id", where, {"ids": unknown}))
            known = [i for i in p.sources if i in sources.chunks]
            if not sources.grounded:
                continue
            if not known:
                if not unknown:
                    vs.append(Violation("point_no_source", where))
                continue
            missing, ratio = grounding_check(p.text, "\n".join(sources.chunks[i].text for i in known))
            if missing:
                vs.append(Violation("point_ungrounded", where, {"missing": missing}))
            if ratio is not None and ratio < WEAK_RATIO:
                vs.append(Violation("point_weak_grounding", where, {"ratio": round(ratio, 2), "min": WEAK_RATIO}))
    if cover_all:
        cited = {i for sec in out.sections for p in sec.points for i in p.sources} | set(out.skipped)
        missing = [c for c in sources.chunks.values() if c.id not in cited]
        if missing:
            vs.append(Violation("source_uncovered", detail={"ids": [c.id for c in missing], "labels": [loc_label(c) for c in missing]}))
    return vs


def warning_entry(v: Violation) -> dict:
    d = v.detail
    detail = {
        "unknown_source_id": lambda: f"자료에 없는 조각 id를 뺐습니다: {', '.join(d['ids'])}",
        "point_no_source": lambda: "출처 조각 id가 없습니다",
        "point_ungrounded": lambda: "인용한 조각 글에 없는 낱말: " + ", ".join(f"'{w}'" for w in d["missing"]),
        "point_weak_grounding": lambda: f"한글 낱말 중 인용 조각에 있는 비율 {d['ratio']:.0%} (기준 {d['min']:.0%})",
        "point_too_long": lambda: f"{d['chars']}자, {d['sentences']}문장 (한 문장 {d['max']}자 이하)",
        "budget_points": lambda: f"핵심 내용 {d['found']}개 (허용 {d['lo']}~{d['hi']}개, 목표 {d['target']}개)",
        "budget_sections": lambda: f"섹션 {d['found']}개 (허용 {d['lo']}~{d['hi']}개, 목표 {d['target']}개)",
        "budget_per_section": lambda: f"핵심 내용 {d['found']}개 (섹션마다 {d['lo']}~{d['hi']}개)",
        "title_too_long": lambda: f"강의 제목 {d['found']}자 (공백 포함 {d['hi']}자 이하)",
        "source_uncovered": lambda: "목차에 들어가지 않은 자료: " + ", ".join(d["labels"]),
        "retry_invalid_json": lambda: "재요청 응답이 JSON 형식이 아니어서 1차 응답을 썼습니다",
        "heading_dropped": lambda: "분량 때문에 목차에 넣지 못한 제목: " + ", ".join(f"'{t}'" for t in d["titles"]),
        "pair_dropped": lambda: "분량 상한 때문에 짝 문단(나쁜 예/좋은 예 등)을 함께 넣지 못한 섹션: "
        + ", ".join(f"'{t}'" for t in d["titles"]),
    }[v.kind]()
    return {"code": v.kind, "where": v.where, "detail": detail}


# ---------------------------------------------------------------- outline.json


def content_of(outline: dict) -> dict:
    """승인 해시에 들어가는 내용 (warnings, review, llm 은 빼고)."""
    keys = ("topic", "title", "audience", "minutes", "grounding", "sources_ref", "objectives", "sections")
    return {k: outline.get(k) for k in keys}


def content_sha256(outline: dict) -> str:
    payload = json.dumps(content_of(outline), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def assemble(
    out: OutlineOut,
    *,
    topic: str,
    audience: str | None,
    b: Budget,
    sources: Sources,
    warnings: list[Violation],
    llm_info: dict | None,
    headings_dropped: list[str] | None = None,
) -> dict:
    """모델 응답(또는 사람이 고친 목차)을 outline.json dict 로. id 는 위치 순서로 다시 매기고, 없는 조각 id 는 뺀다.

    headings_dropped: 제목 순서 mock(heading_outline)이 분량 때문에 넣지 못한 제목. 있을 때만 맨 뒤 칸으로 남긴다
    (승인 해시 content_of 에는 들어가지 않는다).
    """
    sections = []
    for si, sec in enumerate(out.sections, start=1):
        points = []
        for pi, p in enumerate(sec.points, start=1):
            ids = list(dict.fromkeys(i for i in p.sources if i in sources.chunks))
            points.append({"id": f"S{si}.P{pi}", "text": p.text.strip(), "sources": ids})
        sections.append({"id": f"S{si}", "title": sec.title.strip(), "points": points})
    sources_ref = None
    if sources.grounded:
        sources_ref = {"file": sources.path.name, "sha256": sources.sha256}
    outline = {
        "version": SCHEMA_VERSION,
        "topic": topic,
        "title": out.title.strip(),
        "audience": (audience or out.audience).strip(),
        "minutes": b.minutes,
        "grounding": "sources" if sources.grounded else "ai_knowledge",
        "sources_ref": sources_ref,
        "budget": b.as_dict(),
        "objectives": [o.strip() for o in out.objectives],
        "sections": sections,
        "warnings": [warning_entry(v) for v in warnings],
        "review": {"status": "draft", "content_sha256": None, "by": None},
        "llm": llm_info,
    }
    if headings_dropped:
        outline["headings_dropped"] = list(headings_dropped)
    return outline


def outline_to_out(outline: dict) -> OutlineOut:
    return OutlineOut(
        title=outline["title"],
        audience=outline.get("audience", ""),
        objectives=outline["objectives"],
        sections=[SectionOut(title=s["title"], points=[PointOut(text=p["text"], sources=p["sources"]) for p in s["points"]])
                  for s in outline["sections"]],
    )  # fmt: skip


# ---------------------------------------------------------------- mock (결정적)


def _first_sentences(text: str) -> list[str]:
    flat = " ".join(squash_markdown(text).split())
    return [s for s in _SENTENCE_SPLIT.split(flat) if s]


def squash_markdown(text: str) -> str:
    lines = [re.sub(r"^\s*>\s?", "", ln) for ln in text.splitlines()]
    return "\n".join(lines).replace("**", "").replace("`", "")


def _cut(sentence: str, limit: int = POINT_MAX_CHARS) -> str:
    if len(sentence) <= limit:
        return sentence
    head = sentence[:limit]
    return head[: head.rfind(" ")] if " " in head else head


SECTION_TOPIC_MAX_CHARS = 20  # 제목 없는 자료의 섹션 제목 "주제 N부"에 주제를 넣는 길이 상한
_HAS_LETTER = re.compile(r"[가-힣A-Za-z]")
_PART_ONLY = re.compile(r"\d+부")


def _section_title(chunk: Chunk) -> str | None:
    """조각의 제목으로 섹션 제목. 제목이 없으면 파일 이름(확장자 뺌)이고, 웹이 저장한 이름("01.txt")처럼 숫자뿐이면 None (부르는 쪽이 "주제 N부")."""
    if chunk.heading:
        parts = [p.strip() for p in chunk.heading.split(" > ")]
        title = re.sub(r"^\d+(?:\.\d+)*\.?\s+", "", parts[1] if len(parts) > 1 else parts[0])  # "6. 사고 신고" -> "사고 신고"
        return title[:30]
    stem = Path(chunk.file).stem.strip()
    return None if not stem or stem.isdigit() else stem[:30]


def mock_outline(topic: str, audience: str | None, b: Budget, sources: Sources) -> OutlineOut:
    """같은 입력이면 같은 목차. 자료가 있으면 조각 문장을 고르게 뽑아 원문 그대로(60자까지) 핵심 내용으로 쓴다."""
    if sources.grounded:
        # 10자 미만 조각(번호 "1." 같은 것)은 문장으로 보지 않는다
        cands = [(c, s) for c in sources.chunks.values() for s in _first_sentences(c.text) if len(squash(s)) >= 10]
        if not cands:  # 짧은 문장뿐인 자료("회의 일정. 장소 확인."): 길이 하한 없이 글자(한글·영어)가 든 문장을 고른다 (예전에는 빈 목록이라 IndexError, 2026-11-26)
            cands = [(c, s) for c in sources.chunks.values() for s in _first_sentences(c.text) if _HAS_LETTER.search(s)]
        if not cands:  # 글자가 하나도 없는 자료(숫자·기호뿐)도 멈추지 않게 아무 조각이나
            cands = [(c, s) for c in sources.chunks.values() for s in _first_sentences(c.text) if squash(s)]
        n = len(cands)
        if n >= b.points:
            idx = [math.floor(i * (n - 1) / max(1, b.points - 1) + 0.5) for i in range(b.points)]
        else:
            idx = list(range(n))
        picked = [cands[i] for i in idx]
    else:
        picked = [(None, f"{topic}의 핵심 내용 {k}") for k in range(1, b.points + 1)]
    s = min(b.sections, max(1, len(picked) // MIN_PER_SECTION))
    sections, start = [], 0
    for si in range(s):
        size = len(picked) // s + (1 if si < len(picked) % s else 0)
        group = picked[start : start + size]
        start += size
        first = group[0][0] if group else None
        if first:  # 제목 없는 자료(웹이 저장한 "01.txt")는 "주제 N부". 주제가 길면(제목 없는 글의 첫 문장 등) 화면 한 줄에 안 들어가 "N부"
            title = _section_title(first) or (f"{topic} {si + 1}부" if len(topic) <= SECTION_TOPIC_MAX_CHARS else f"{si + 1}부")
        else:
            title = f"{topic} {si + 1}부"
        points = [PointOut(text=_cut(t), sources=[c.id] if c else []) for c, t in group]
        sections.append(SectionOut(title=title, points=points))
    # 제목이 같은 섹션(파일 1개를 나눈 경우)은 같은 문장을 한 번만. 제목이 번호뿐("1부")이면 "1부의 핵심 내용"이 어색해 "이 자료의 핵심 내용"
    objectives = list(dict.fromkeys(
        "이 자료의 핵심 내용을 말할 수 있다" if _PART_ONLY.fullmatch(sec.title) else f"{sec.title}의 핵심 내용을 말할 수 있다" for sec in sections))
    return OutlineOut(title=topic, audience=audience or "입문자", objectives=objectives, sections=sections)


MARKDOWN_SUFFIXES = (".md", ".markdown")


def _heading_groups(sources: Sources) -> list[tuple[str, list[list[tuple[Chunk, str]]]]] | None:
    """Markdown 조각을 첫 단계 제목(문서 제목 # 아래면 ##)별로 원문 순서대로 묶는다: [(제목, [덩어리=문단의 문장들])].

    Markdown 이 아닌 자료가 섞였거나 묶음이 2개 미만이면 None. 문서 제목 바로 아래 머리글(## 전 글)은 쓰지 않는다.
    """
    groups = _heading_groups_with_items(sources)
    return None if groups is None else [(title, blocks) for title, blocks, _ in groups]


# 짝 표현 (묶음 -> (A쪽, B쪽)). 이웃한 두 단위가 같은 묶음의 반대쪽이면 한 덩어리로 넣는다 (heading_outline).
PAIR_WORDS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "example": (("나쁜 예", "잘못된 예", "틀린 예"), ("좋은 예", "올바른 예", "바른 예")),
    "before_after": (("바꾸기 전", "고치기 전", "전"), ("바꾼 뒤", "바꾼 후", "고친 뒤", "고친 후", "후")),
    "do_dont": (("하지 말 것", "하지 말아야 할 것"), ("할 것", "해야 할 것")),
    "forbid_allow": (("금지",), ("허용",)),
}
_PAIR_SHORT = frozenset({"전", "후", "금지", "허용"})  # 문단 첫머리에서는 라벨 모양("전:", "[금지]")일 때만
_PAIR_INDEX = sorted(((w, fam, side) for fam, sides in PAIR_WORDS.items() for side, ws in enumerate(sides) for w in ws),
                     key=lambda x: -len(x[0]))  # fmt: skip
_PAIR_LEAD = re.compile(r"^[\s\-*•\[(【「'\"‘“]+")
_PAIR_TAIL = re.compile(r"[\s:：)\]」】'\"’”]+$")
_AFTER_LONG = frozenset(" :：)]」】,은는로으")
_AFTER_SHORT = frozenset(":：)]」】")


def pair_label(text: str) -> tuple[str, int] | None:
    """짝 표현만 있는 글("### 나쁜 예", "**좋은 예**", "좋은 예:", "[금지]")이면 (묶음, 쪽 0=A·1=B). 완전히 같을 때만."""
    s = _PAIR_TAIL.sub("", _PAIR_LEAD.sub("", text.replace("**", "")))
    return next(((fam, side) for w, fam, side in _PAIR_INDEX if s == w), None)


def pair_lead(text: str) -> tuple[str, int] | None:
    """문단 첫머리가 짝 표현이면 (묶음, 쪽). 긴 표현은 뒤가 띄어쓰기·조사·문장부호, 짧은 표현(전, 후, 금지, 허용)은 라벨 모양만."""
    s = _PAIR_LEAD.sub("", text.replace("**", ""))
    for w, fam, side in _PAIR_INDEX:
        if s.startswith(w):
            rest = s[len(w):]
            if not rest or rest[0] in (_AFTER_SHORT if w in _PAIR_SHORT else _AFTER_LONG):
                return fam, side
    return None


# 섹션 안 넣을 덩어리: (문장들, 짝 덩어리인가)
Item = tuple[list[tuple[Chunk, str]], bool]


def _pair_items(units: list[tuple[list[list[tuple[Chunk, str]]], tuple[str, int] | None]]) -> list[Item]:
    """단위(문단 하나 또는 짝 제목 ### 구역 하나)를 이웃한 반대쪽 짝끼리 한 덩어리로. 나머지는 문단 하나씩 그대로."""
    items: list[Item] = []
    i = 0
    while i < len(units):
        blocks, side = units[i]
        nxt = units[i + 1] if i + 1 < len(units) else None
        if side and nxt and nxt[1] and nxt[1][0] == side[0] and nxt[1][1] != side[1]:
            items.append(([s for b in blocks + nxt[0] for s in b], True))
            i += 2
            continue
        items += [(b, False) for b in blocks]
        i += 1
    return items


def _heading_groups_with_items(sources: Sources) -> list[tuple[str, list[list[tuple[Chunk, str]]], list[Item]]] | None:
    """_heading_groups 의 묶음에 짝 덩어리 표시를 더한다: [(제목, [덩어리], [넣을 덩어리])].

    짝 판정 단위 3가지: ① 문단 첫머리가 짝 표현 ② ## 아래 작은 제목(heading 경로 마지막 단계)이 짝 표현이면 그 구역 전체
    ③ 짝 표현만 있는 한 줄 문단은 문장으로 세지 않고(10자 미만이라 원래도 세지 않음) 같은 구역의 바로 다음 문단 쪽을 정한다.
    짝이 하나도 없으면 [넣을 덩어리] 는 [(덩어리, False)] 로 덩어리와 같다.
    """
    chunks = list(sources.chunks.values())
    if not chunks or any(Path(c.file).suffix.lower() not in MARKDOWN_SUFFIXES for c in chunks):
        return None
    level: dict[str, int] = {}  # 파일마다: 0 = 첫 단계가 섹션, 1 = 첫 단계는 문서 제목이고 둘째 단계가 섹션
    for f in dict.fromkeys(c.file for c in chunks):
        heads = [c.heading.split(" > ") for c in chunks if c.file == f and c.heading]
        level[f] = int(bool(heads) and len({h[0] for h in heads}) == 1 and any(len(h) > 1 for h in heads))
    # 묶음마다 단위 목록: (구역 열쇠, 구역 짝, [(덩어리, 문단 짝)])
    groups: list[tuple[tuple[str, str], list[list[tuple[Chunk, str]]], list[list]]] = []
    pending: tuple[str, int] | None = None
    region_key: tuple | None = None
    for c in chunks:
        parts = c.heading.split(" > ") if c.heading else []
        if len(parts) <= level[c.file]:
            continue
        key = (c.file, parts[level[c.file]].strip())
        if not groups or groups[-1][0] != key:
            groups.append((key, [], []))
        rkey = (c.file, c.heading)
        if rkey != region_key:  # 새 구역: 머리말 줄은 구역을 넘지 않는다
            region_key, pending = rkey, None
            region_side = pair_label(parts[-1]) if len(parts) > level[c.file] + 1 else None
            groups[-1][2].append([rkey, region_side, []])
        unit = groups[-1][2][-1]
        for para in c.text.split("\n\n"):
            block = [(c, s) for s in _first_sentences(para) if len(squash(s)) >= 10]
            flat = " ".join(squash_markdown(para).split())
            if "\n" not in para.strip() and pair_label(flat):
                pending = pair_label(flat)
                continue
            if block:
                groups[-1][1].append(block)
                unit[2].append((block, pair_lead(flat) or pending))
            pending = None
    out = []
    for key, blocks, regions in groups:
        if not blocks:
            continue
        units: list[tuple[list[list[tuple[Chunk, str]]], tuple[str, int] | None]] = []
        for _, region_side, paras in regions:
            if not paras:
                continue
            if region_side:
                units.append(([b for b, _ in paras], region_side))
            else:
                units += [([b], side) for b, side in paras]
        out.append((key, blocks, _pair_items(units)))
    if len(out) < 2:
        return None
    return [(re.sub(r"^\d+(?:\.\d+)*\.?\s+", "", title)[:30], blocks, items) for (_, title), blocks, items in out]  # _section_title 과 같은 규칙


def _share_blocks(blocks: list[list[tuple[Chunk, str]]], share: int) -> list[tuple[Chunk, str]]:
    """앞에서부터 덩어리(문단)를 통째로 share 개를 넘지 않게. 첫 덩어리가 share 보다 크면 그 덩어리만 통째로 (섹션 상한 5개까지)."""
    out: list[tuple[Chunk, str]] = []
    for block in blocks:
        if out and len(out) + len(block) > share:
            break
        out += block
    return out[:MAX_PER_SECTION]


def _share_items(items: list[Item], share: int) -> tuple[list[tuple[Chunk, str]], bool]:
    """_share_blocks 와 같되 짝 덩어리는 몫 대신 섹션 상한(5)까지 통째로. 자르지 않는다. (문장들, 짝 덩어리를 넣었나)."""
    out: list[tuple[Chunk, str]] = []
    has_pair = False
    for sents, is_pair in items:
        if out and len(out) + len(sents) > (MAX_PER_SECTION if is_pair else share):
            break
        out += sents
        has_pair = has_pair or is_pair
    return out, has_pair


def _heading_outline(topic: str, audience: str | None, b: Budget, sources: Sources) -> tuple[OutlineOut, list[str], list[str]] | None:
    """heading_outline + 짝을 함께 넣지 못한 섹션 제목들 (pair_dropped 경고)."""
    groups = _heading_groups_with_items(sources) if sources.grounded else None
    if groups is None:
        return None
    max_points, max_sections = b.points_range[1], b.sections_range[1]
    share = max(MIN_PER_SECTION, max_points // max_sections)
    sections: list[SectionOut] = []
    used = 0
    dropped: list[str] = []
    pairs_dropped: list[str] = []
    for i, (heading, blocks, items) in enumerate(groups):
        picked = _share_blocks(blocks, share)
        if not sections:
            picked = picked[:max_points]  # 첫 섹션 한 문단이 핵심 내용 상한보다 큰 드문 경우만 자른다 (섹션 1개는 남긴다)
        pair_lost = False
        if any(is_pair for _, is_pair in items):
            cand, has_pair = _share_items(items, share)
            if has_pair:
                # 짝을 통째로 넣을 수 있으면 넣고, 아니면 이 섹션만 예전 결과(picked)로 되돌리고 경고
                fits = len(cand) <= min(MAX_PER_SECTION, max_points) and used + len(cand) <= max_points
                if fits:
                    picked = cand
                else:
                    pair_lost = True
        if len(sections) >= max_sections or used + len(picked) > max_points:
            dropped = [h for h, _, _ in groups[i:]]
            break
        used += len(picked)
        if pair_lost:
            pairs_dropped.append(heading)
        sections.append(SectionOut(title=heading, points=[PointOut(text=_cut(t), sources=[c.id]) for c, t in picked]))
    objectives = list(dict.fromkeys(f"{sec.title}의 핵심 내용을 말할 수 있다" for sec in sections))  # 제목이 같은 섹션(파일 1개를 나눈 경우)은 같은 문장을 한 번만
    out = OutlineOut(title=topic, audience=audience or "입문자", objectives=objectives, sections=sections)
    return out, dropped, pairs_dropped


def heading_outline(topic: str, audience: str | None, b: Budget, sources: Sources) -> tuple[OutlineOut, list[str]] | None:
    """Markdown ## 제목 순서대로 섹션을 만든다 (웹 문서 흐름의 mock). 쓸 수 없으면 None (mock_outline 을 쓴다).

    분량 우선 + 앞에서 자르기: 핵심 내용은 허용 상한(P+1), 섹션은 허용 상한까지.
    섹션 몫 = 핵심 내용 상한 // 섹션 상한 (최소 2). 섹션마다 문단 단위로 몫을 넘지 않게 앞에서부터 넣는다
    (짝·단계 문단은 쪼개지 않고, 한 문단이 몫보다 크면 그 문단만 통째로). 제목 순서대로 채우다가
    섹션 상한에 닿거나 다음 섹션이 핵심 내용 상한을 넘기면 거기서 멈춘다.
    이웃한 짝 단위(나쁜 예/좋은 예, 전/후 등: PAIR_WORDS)는 한 덩어리로 몫을 넘어도 섹션 상한(5)까지 통째로 넣는다.
    통째로 못 넣으면(5 초과, 핵심 내용 상한 초과) 그 섹션만 예전처럼 넣고 pair_dropped 경고 (_heading_outline).
    돌려주는 두 번째 값은 넣지 못한 제목들 (heading_dropped 경고).
    """
    res = _heading_outline(topic, audience, b, sources)
    return None if res is None else (res[0], res[1])


def heading_dropped_violations(previous: dict | None, out: OutlineOut) -> tuple[list[Violation], list[str] | None]:
    """목차를 다시 쓸 때(웹 저장·승인) 처음 만들 때 빠진 제목 기록(outline.json 의 headings_dropped)을 이어받는다.

    (경고, 이어 쓸 기록). 기록이 없으면 ([], None) — 명령줄 mock·LLM 목차는 늘 이쪽이라 결과가 예전과 같다.
    사람이 그 제목의 섹션을 넣으면 그 제목은 경고에서 빠진다 (기록은 그대로 둔다).
    """
    record = (previous or {}).get("headings_dropped")
    if not record:
        return [], None
    have = {s.title.strip() for s in out.sections}
    missing = [t for t in record if t not in have]
    return ([Violation("heading_dropped", "outline", {"titles": missing})] if missing else []), list(record)


# ---------------------------------------------------------------- 생성 + 재요청


@dataclass
class GenResult:
    out: OutlineOut
    calls: int
    warnings: list[Violation]


def title_violations(out: OutlineOut) -> list[Violation]:
    """AI 가 지은 강의 제목이 TITLE_MAX_CHARS 를 넘으면 재요청 (자르지 않고 처음부터 짧게 다시 짓게). AI 목차(generate)에서만 본다:
    규칙 목차(mock)의 제목은 문서에서 가져온 주제라 재요청할 곳이 없다 (웹은 doc_flow.cap_title 이 마지막 안전장치)."""
    n = len(out.title.strip())
    return [Violation("title_too_long", "outline", {"found": n, "hi": TITLE_MAX_CHARS})] if n > TITLE_MAX_CHARS else []


def generate(
    llm: LLMProvider, topic: str, audience: str | None, b: Budget, sources: Sources, topic_given: bool = True
) -> GenResult:
    """1회 재요청까지. JSON 이 하나도 없으면 OutlineGenError(invalid_json). LLMError 는 그대로 전파."""
    attempts: list[tuple[OutlineOut | None, list[Violation]]] = []
    violations: list[Violation] = []
    previous: OutlineOut | None = None
    for attempt in (1, 2):
        system, user = build_prompts(topic, audience, b, sources, violations or None, previous, topic_given)
        try:
            out = llm.generate_json(system, user, OutlineOut)
        except LLMResponseError:
            attempts.append((None, [Violation("invalid_json")]))
            violations = [Violation("invalid_json")]
            continue
        vs = validate_outline(out, b, sources, cover_all=True) + title_violations(out)
        attempts.append((out, vs))
        previous = out
        violations = [v for v in vs if v.kind in RETRY_KINDS]
        if not violations:
            return GenResult(out, attempt, vs)
    last_out, last_vs = attempts[-1]
    if last_out is not None:
        return GenResult(last_out, 2, last_vs)
    first_out, first_vs = attempts[0]
    if first_out is not None:
        return GenResult(first_out, 2, [*first_vs, Violation("retry_invalid_json")])
    raise OutlineGenError("invalid_json")


# ---------------------------------------------------------------- 예상 (dry-run, real 확인)


def estimate(system: str, user: str, b: Budget, model: str, max_tokens: int, max_input_chars: int) -> dict:
    chars = len(system) + len(user)
    out_chars = OUTPUT_CHARS_FIXED + OUTPUT_CHARS_PER_POINT * b.points
    lo_t, hi_t = TOKENS_PER_CHAR
    in_tok = (round(chars * lo_t), round(chars * hi_t))
    out_tok = (round(out_chars * lo_t), min(max_tokens, round(out_chars * hi_t)))
    retry_chars = chars + out_chars + 1500  # 재요청: 이전 응답 + 위반 안내
    retry_in_hi = round(retry_chars * hi_t)
    costs = {}
    for m in PRICE_PER_MTOK:
        lo = estimate_cost(in_tok[0], out_tok[0], m)
        hi = estimate_cost(in_tok[1], max_tokens, m) + estimate_cost(retry_in_hi, max_tokens, m)
        costs[m] = {"min_usd": round(lo, 5), "max_usd": round(hi, 5), "price_note": PRICE_NOTES.get(m)}
    return {"input_chars": chars, "max_input_chars": max_input_chars, "exceeded": chars > max_input_chars,
            "retry_input_chars": retry_chars, "input_tokens": list(in_tok), "output_tokens": list(out_tok),
            "max_tokens": max_tokens, "calls": 1, "calls_max": 2, "model": model, "costs": costs,
            "tokens_per_char": list(TOKENS_PER_CHAR)}  # fmt: skip


def format_estimate(est: dict, sources: Sources, b: Budget) -> list[str]:
    n_src = len({c.file for c in sources.chunks.values()})
    lines = [
        f"자료 {n_src}개, 조각 {len(sources.chunks)}개 ({sum(len(c.text) for c in sources.chunks.values()):,}자)"
        if sources.grounded else f"자료 없음: {NO_SOURCE_LABEL}로 만듦",
        f"분량 {b.minutes}분 → 핵심 내용 {b.points}개(허용 {b.points_range[0]}~{b.points_range[1]}), 섹션 {b.sections}개",
        f"프롬프트 {est['input_chars']:,}자 / 상한 {est['max_input_chars']:,}자"
        + (" → 상한 초과, 호출하지 않음" if est["exceeded"] else "")
        + f" (재요청 때 약 {est['retry_input_chars']:,}자)",
        f"예상 토큰 (추정, 글자당 {est['tokens_per_char'][0]}~{est['tokens_per_char'][1]}토큰, 한국어 실측 전): "
        f"입력 {est['input_tokens'][0]:,}~{est['input_tokens'][1]:,}, 출력 {est['output_tokens'][0]:,}~{est['output_tokens'][1]:,} "
        f"(max_tokens {est['max_tokens']:,})",
        f"Claude 호출 {est['calls']}회 (재요청 포함 최대 {est['calls_max']}회), 모델 {est['model']}",
    ]
    for m, c in est["costs"].items():
        note = f", {c['price_note']}" if c["price_note"] else ""
        mark = " ← 사용" if m == est["model"] else ""
        lines.append(f"  {m}: 약 ${c['min_usd']}~${c['max_usd']} (추정{note}){mark}")
    return lines


def cli_confirm() -> bool:
    """터미널에서 y/N. 터미널이 아니면 OutlineAborted (호출 0회)."""
    if not sys.stdin or not sys.stdin.isatty():
        raise OutlineAborted("비대화형이라 확인할 수 없습니다. 실행하려면 --yes 를 붙이세요 (호출 0회)")
    try:
        answer = input("계속할까요? [y/N] ")
    except EOFError:
        return False
    return answer.strip().lower() in ("y", "yes")


def make_outline_llm(settings: Settings, model: str, *, http_post=None, cost_log_path: Path | None = None) -> ClaudeLLM:
    """이 단계에서만 입력·출력 상한을 올린 ClaudeLLM. 전체 설정(LLM_MAX_INPUT_CHARS 등)은 그대로."""
    key = settings.anthropic_api_key if http_post is None else "replay-no-key"
    return ClaudeLLM(key, model=model, max_tokens=settings.llm_outline_max_tokens,
                     max_input_chars=settings.llm_outline_max_input_chars,
                     http_post=http_post, cost_log_path=cost_log_path)  # fmt: skip


# ---------------------------------------------------------------- 실행


def run_outline(
    *,
    topic: str,
    out_dir: Path,
    sources_path: Path | None = None,
    audience: str | None = None,
    minutes: int = DEFAULT_MINUTES,
    llm: LLMProvider | None = None,
    model_label: str = "mock",
    max_input_chars: int | None = None,
    max_tokens: int | None = None,
    confirm: Callable[[], bool] | None = None,
    yes: bool = False,
    dry_run: bool = False,
    force: bool = False,
    say: Callable[[str], None] = print,
    follow_headings: bool = False,
    topic_given: bool = True,
) -> dict:
    """llm=None 이면 mock. 성공하면 outline dict (dry_run 이면 예상 dict, 파일 안 씀).

    follow_headings: mock 일 때 Markdown ## 제목 순서로 섹션을 만든다 (heading_outline, 웹 문서 흐름만 켠다).
    """
    topic = topic.strip()
    if not topic:
        raise OutlineInputError("--topic 이 비었습니다")
    b = budget(minutes)
    sources = load_sources(sources_path)
    settings = get_settings()
    max_input_chars = max_input_chars or settings.llm_outline_max_input_chars
    max_tokens = max_tokens or settings.llm_outline_max_tokens
    system, user = build_prompts(topic, audience, b, sources, topic_given=topic_given)
    est_model = model_label if model_label in PRICE_PER_MTOK else settings.llm_model
    est = estimate(system, user, b, est_model, max_tokens, max_input_chars)

    if dry_run:
        say("[dry-run] 외부 호출 0회, 파일 안 씀")
        for line in format_estimate(est, sources, b):
            say(f"[dry-run] {line}")
        return {"dry_run": True, "budget": b.as_dict(), "estimate": est}

    out_dir = Path(out_dir)
    if (out_dir / "outline.md").exists() and not force:
        raise OutlineInputError(f"{out_dir / 'outline.md'} 가 이미 있습니다. 사람이 고친 내용을 덮어쓰지 않습니다 (--force)")

    dropped: list[str] | None = None
    if llm is None:
        by_heading = _heading_outline(topic, audience, b, sources) if follow_headings else None
        if by_heading is not None:
            out, dropped, pairs_dropped = by_heading
            extra, dropped = heading_dropped_violations({"headings_dropped": dropped}, out)
            # 짝을 함께 넣지 못한 섹션: 처음 만들 때만 경고 (사람이 고친 뒤에는 다시 판정할 수 없어 이어받지 않는다)
            extra += [Violation("pair_dropped", "outline", {"titles": pairs_dropped})] if pairs_dropped else []
            gen = GenResult(out, 0, validate_outline(out, b, sources) + extra)
        else:
            out = mock_outline(topic, audience, b, sources)
            gen = GenResult(out, 0, validate_outline(out, b, sources))
        llm_info = {"mode": "mock", "model": "mock", "calls": 0}
    else:
        for line in format_estimate(est, sources, b):
            say(line)
        if est["exceeded"]:
            raise OutlineLimitError(
                f"프롬프트 {est['input_chars']:,}자가 상한 {max_input_chars:,}자를 넘어 호출하지 않았습니다 "
                "(LLM_OUTLINE_MAX_INPUT_CHARS 또는 --max-input-chars)"
            )
        if not yes and not (confirm or cli_confirm)():
            raise OutlineAborted("사용자가 취소했습니다 (호출 0회)")
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            gen = generate(llm, topic, audience, b, sources, topic_given)
        except (OutlineGenError, LLMError) as e:
            err = {"code": "invalid_json" if isinstance(e, OutlineGenError) else "llm_error"}
            if isinstance(e, LLMError):
                err.update({k: getattr(e, k) for k in ("status", "error_type", "request_id") if getattr(e, k)})
            (out_dir / "errors.json").write_text(json.dumps(err, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            if isinstance(e, OutlineGenError):
                raise OutlineGenError("두 번 모두 JSON 형식이 아니어서 목차를 만들지 못했습니다 (errors.json)") from None
            raise OutlineGenError(f"Claude 호출 실패로 중단했습니다 (errors.json): {type(e).__name__}") from e
        llm_info = {"mode": "real", "model": model_label, "calls": gen.calls}
        b, gen = _fit_minutes(b, gen, sources)

    outline = assemble(gen.out, topic=topic, audience=audience, b=b, sources=sources, warnings=gen.warnings, llm_info=llm_info,
                       headings_dropped=dropped)  # fmt: skip
    write_outline(outline, out_dir, sources)
    return outline


def _fit_minutes(b: Budget, gen: GenResult, sources: Sources) -> tuple[Budget, GenResult]:
    """AI 목차가 모든 주제를 넣느라 분량 목표보다 핵심 내용이 많으면, 그 개수가 담기는 분량으로 늘린다 (최대 10분).
    분량 경고(budget_*)는 늘린 분량으로 다시 본다."""
    from pipeline.length_fit import recommend_for_points  # 순환 import 방지

    total = sum(len(s.points) for s in gen.out.sections)
    if total <= b.points_range[1]:
        return b, gen
    minutes = max(b.minutes, recommend_for_points(total)["minutes"])
    if minutes == b.minutes:
        return b, gen
    nb = budget(minutes)
    kept = [v for v in gen.warnings if not v.kind.startswith("budget_")]
    redo = [v for v in validate_outline(gen.out, nb, sources, cover_all=True) if v.kind.startswith("budget_")]
    return nb, GenResult(gen.out, gen.calls, kept + redo)


def write_outline(outline: dict, out_dir: Path, sources: Sources) -> None:
    from pipeline.outline_md import render_md  # 순환 import 방지

    out_dir.mkdir(parents=True, exist_ok=True)
    stale = out_dir / "errors.json"
    if stale.exists():
        stale.unlink()
    (out_dir / "outline.json").write_text(json.dumps(outline, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir / "outline.md").write_text(render_md(outline, sources), encoding="utf-8")


def _replay_post(url: str, headers: dict, body: bytes) -> tuple[int, bytes]:
    raise LLMError("캐시 없음: --replay 는 호출하지 않습니다. 주제·자료·분량·모델·상한이 처음과 같아야 캐시를 찾습니다")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline.outline", description="주제 + sources.json -> outline.json, outline.md")
    ap.add_argument("--topic", required=True)
    ap.add_argument("--sources", type=Path, help="pipeline.sources 의 sources.json (없으면 출처 없음(AI 지식))")
    ap.add_argument("--audience")
    ap.add_argument("--minutes", type=int, default=DEFAULT_MINUTES, help=f"강의 분량 {MIN_MINUTES}~{MAX_MINUTES}분 (기본 {DEFAULT_MINUTES})")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--llm", choices=["mock", "real"], default="mock", help="real 은 실제 API 호출(비용)")
    ap.add_argument("--model", help="모델 ID (기본: 설정 LLM_MODEL, claude-haiku-5-5)")
    ap.add_argument("--max-input-chars", type=int, help="프롬프트 글자 수 상한 (기본: LLM_OUTLINE_MAX_INPUT_CHARS, 6만)")
    ap.add_argument("--dry-run", action="store_true", help="예상 글자 수·토큰·호출 수·비용만 보여 줌 (외부 호출 0회, 파일 안 씀)")
    ap.add_argument("--yes", action="store_true", help="real 확인 프롬프트를 건너뜀 (비대화형 실행에 필요)")
    ap.add_argument("--replay", action="store_true", help="캐시된 응답만 사용 (호출 불가, 키 불필요)")
    ap.add_argument("--force", action="store_true", help="이미 있는 outline.md 를 덮어씀")
    args = ap.parse_args(argv)
    settings = get_settings()
    model = args.model or settings.llm_model
    try:
        if args.dry_run:
            run_outline(topic=args.topic, out_dir=args.out, sources_path=args.sources, audience=args.audience,
                        minutes=args.minutes, model_label=model, max_input_chars=args.max_input_chars, dry_run=True)  # fmt: skip
            return 0
        llm: LLMProvider | None = None
        label = "mock"
        if args.replay:
            llm, label = make_outline_llm(settings, model, http_post=_replay_post, cost_log_path=Path(os.devnull)), model
        elif args.llm == "real":
            llm, label = make_outline_llm(settings, model), model
        outline = run_outline(
            topic=args.topic, out_dir=args.out, sources_path=args.sources, audience=args.audience, minutes=args.minutes,
            llm=llm, model_label=label, max_input_chars=args.max_input_chars, yes=args.yes or args.replay, force=args.force,
        )  # fmt: skip
    except (OutlineInputError, OutlineLimitError, OutlineAborted, OutlineGenError, LLMError) as e:
        if isinstance(e.__cause__, LLMError):
            print(f"error: {e.__cause__}", file=sys.stderr)
        print(f"error: {e}", file=sys.stderr)
        return 1
    n_points = sum(len(s["points"]) for s in outline["sections"])
    print(f"섹션 {len(outline['sections'])}개, 핵심 내용 {n_points}개, 경고 {len(outline['warnings'])}개, 호출 {outline['llm']['calls']}회")
    for w in outline["warnings"]:
        print(f"⚠ {w['where']} {w['code']}: {w['detail']}")
    print(f"wrote {args.out / 'outline.json'}, {args.out / 'outline.md'} (outline.md 를 고친 뒤 pipeline.outline_md apply 로 되돌리고 --approve)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

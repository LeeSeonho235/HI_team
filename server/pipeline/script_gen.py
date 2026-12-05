"""슬라이드 내용 -> 씬 대본(마커 포함): python -m pipeline.script_gen <slides.json> --out <dir>

입력 {"scenes": [{section, title, bullets(템플릿별 0~4개 등, 글자 수 한도는 템플릿·위치별 media.templates, 기본 15자), template?, source_text?, role?, target_chars?, context?}]}
  context?: {prev_title, prev_section, next_title, next_section} (앞뒤 장면, 프롬프트에만). 없으면 씬 순서로 채운다 (neighbor_context)
출력 <out>/scenes.json (pipeline.lecture 입력 형식: 각 씬에 script, voice_id="mock") + result.json

검증 (validate_script): 마커 형식·개수·순서(e1->...->eN 각 한 번, N=항목 수, 0개도 허용), 문장 50자 이내, 분량 target_chars ±10%.
실패하면 위반 내용을 알려 1회만 다시 요청하고, 그래도 실패하면 그 씬을 errors.json 에 기록하고 중단한다.
--allow-length-warning (기본 끔): 마지막 시도에 남은 위반이 분량(length_out_of_range)과 문장 50자(sentence_too_long)뿐이면
경고와 함께 통과시킨다 (result.json 에 위반 숫자 기록). 마커 위반, 빈 대본, JSON 오류는 그대로 중단한다.
잘림(max_tokens)·호출 상한·API 오류는 재요청 없이 바로 중단한다 (계속 호출해서 돈을 쓰지 않는다).
마커 뒤 낱말 빠짐(marker_word_missing, marker_word_violations)은 재요청하고, 그래도 남으면 중단하지 않고 경고로 통과한다
(result.json scenes[].marker_warnings 에 마커 번호와 모양만). 재요청이 더 나쁘면(hard 위반·JSON 오류) 1차 대본을 쓴다.

한계 (코드로 검증하지 못함, 프롬프트(server/prompts/script.md)에만 의존한다):
  1) 원문(bullets, source_text)에 없는 사실·숫자·용어를 만들지 않는다
  2) 마커가 해당 글머리를 처음 말하는 구절 바로 앞에 온다
  코드가 확인하는 것은 마커의 형식·개수·순서뿐이다. 이 두 가지는 사람이 검토해야 한다.
"""

import argparse
import json
import math
import os
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel

from core import retry_hint
from core.config import Settings, get_settings
from media.cue_align import align_markers
from media.cues import CueMarkerError, parse_markers
from media.explainer import check_explainer, foreign_keys, is_explainer
from media.images import ImageRefError, check_ref, copy_into, resolve_in
from media.templates import (
    LAYOUT_VERSIONS,
    CONTRAST_DEFAULT_LABELS,
    DEFAULT_ITEM_CHARS,
    DEFAULT_TEMPLATE,
    EXPLAINER_FIELDS,
    MAX_LABEL_CHARS,
    PALETTE_IDS,
    TEMPLATES,
    check_regions,
    check_shape,
    expected_markers,
    max_item_chars,
)
from pipeline.error_archive import archive_errors
from providers.base import LLMProvider
from providers.factory import get_llm
from providers.llm.claude import ClaudeLLM, LLMError, LLMResponseError

PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "script.md"

DEFAULT_ITEMS = 3  # 항목 수를 따로 주지 않을 때(하위 호환) 쓰는 값. 실제 호출은 씬의 항목 수를 넘긴다
MAX_BULLET_CHARS = DEFAULT_ITEM_CHARS  # 기본 한도. 템플릿별 한도는 media.templates.max_item_chars
MAX_SENTENCE_CHARS = 50
LENGTH_TOLERANCE = 0.10  # 분량 합격 폭 (± 비율). 합격 판정과 안내 문구가 모두 이 값을 쓴다 (script.md 의 "±10%" 문구는 별도)
# --allow-length-warning 으로 경고 통과시킬 수 있는 위반. 마커·빈 대본·JSON 오류는 포함하지 않는다.
WARNABLE_KINDS = frozenset({"length_out_of_range", "sentence_too_long"})
# 재요청은 하지만 재요청 뒤에도 남으면 중단하지 않고 경고로 통과시키는 위반 (result.json scenes[].marker_warnings).
# 이 검사 때문에 예전에 통과하던 씬이 실패하지 않게, 재요청이 더 나쁘면(hard 위반) 1차 대본으로 돌아간다.
RETRY_WARN_KINDS = frozenset({"marker_word_missing"})
# 마커 뒤 낱말이 빠진 모양: gap(마커를 빼면 띄어쓰기 두 칸), particle(마커 바로 뒤가 조사), alone(띄어쓰기와 문장부호 사이에 마커만)
MARKER_WORD_REASONS = {"gap": "띄어쓰기만 남음", "particle": "조사로 시작", "alone": "마커만 있음"}
DEFAULT_TARGET_CHARS = 70
DEFAULT_MAX_SCENES = 10
ROLES = ("intro", "body", "outro")
GUIDES = ("preview", "recap")  # 선택: 생성 경로의 도입(목차 미리 보기)·정리 장면 지시 (script.md 끝 guide:* 섹션). 없으면 프롬프트는 그대로
# 앞뒤 장면 (script.md 끝 rules:flow, context:*). 입력에 context 가 없으면 run_script_gen 이 씬 순서로 채운다.
# 강의 경계(도입 앞, 마무리 뒤)는 잇지 않는다. 제목만 넘기므로 앞뒤 장면의 대본이 바뀌어도 이 씬의 프롬프트는 그대로다.
CONTEXT_KEYS = ("prev_title", "prev_section", "next_title", "next_section")
# 프롬프트가 LLM 입력 상한을 넘으면 앞뒤 장면만 빼고 보낸다 (원문 상한 + 재요청인 경우). 상한을 모르는 LLM 은 설정 기본값을 쓴다
DEFAULT_INPUT_LIMIT = Settings.model_fields["llm_max_input_chars"].default
SCREEN_KIND_TEMPLATES = ("big_statement", "definition", "checklist")  # 프롬프트 screen:/markers:/source:empty_ 섹션 이름이 템플릿 이름
# 마커 뒤 낱말 빼먹지 않기(script.md 끝 markers:word_common)는 설명형(explain_common 에 이미 있음)과 definition(자체 규칙이 더 자세함),
# 마커 없는 씬을 뺀 나머지에 붙인다. 그림 씬은 e1 예외(markers:word_image)와 "이 그림을 보면" 반복 금지(markers:image_vary)를 붙인다.
WORD_RULE_KINDS = ("items", "big_statement", "checklist", "image_items")
IMAGE_KINDS = ("image_items", "image_only")
# 원문 순서가 화면 순서와 달라도 화면 순서대로 말하기(script.md 끝 markers:screen_order). 마커가 2개 이상일 때만 붙인다.
# checklist·설명형은 자기 섹션에 "목록 순서대로"가 있고, definition 은 용어→정의 순서 규칙이 있어 붙이지 않는다.
ORDER_RULE_KINDS = ("items", "image_items")
# 마커 순서가 화면 순서와 달라도 통과시키는 템플릿 (LLM 생성 검사에서만). 항목이 처음에 번호 순서로 다 나타나고 강조만 큐 시각을
# 따라가서, 원문 순서(예: 1계층부터)대로 말해도 화면이 어색하지 않다. steps(화살표 방향), checklist(체크 순서), 설명형(항목이 큐 시각에
# 나타남), definition(용어 → 정의)은 순서를 지킨다. 프롬프트는 그대로 화면 순서를 권한다.
ANY_ORDER_TEMPLATES = ("title_bullets", "cards")
# 설명형 7종도 섹션 이름이 템플릿 이름이다. markers: 뒤에 공통 규칙 markers:explain_common 을 붙이고,
# 마커 없는 추가 글(hub, columns, badge)은 items:explain_* 줄로 키워드 목록 앞에 넣는다.
TABLE_CELL_MARKS = {"check": "✓", "x": "✗", "none": "-"}  # 프롬프트 items:explain_table 의 범례와 같은 기호
# 설명형만: 끊어 읽기 규칙 (script.md 끝 rules:explain_pace). 위반은 soft 로 기록만 한다 (재요청 안 함)
MAX_RUN_CHARS = 30  # 쉼표·마침표 없이 이어지는 글자 수 상한
MAX_COMMA_ITEMS = 3  # 쉼표로만 잇는 짧은 낱말 수 상한
SHORT_ITEM_CHARS = 8  # 이보다 길지 않은 쉼표 사이 구간을 "짧은 낱말"로 본다

# 분량은 문장 수로 지시한다 (모델이 글자 수를 직접 세지 못함. Architecture.md 11-3 측정 근거).
AVG_SENTENCE_CHARS = 40
MAX_AVG_SENTENCE_CHARS = 44  # 이를 넘으면 문장 수를 하나 늘린다 (평균이 50자 상한에 가까워지므로)
SENTENCE_BAND = 8  # 문장당 글자 범위 = 평균 ± 8 (15~50 안으로 자름)
MIN_SENTENCE_CHARS = 15  # 이보다 짧은 문장은 soft 기록
# 프롬프트에만 쓰는 문장 길이 상한 ("어떤 문장도 L자 이하"). 모델이 글자를 잘못 세도 검사 상한 MAX_SENTENCE_CHARS(50) 안에 들게 낮춘다
PROMPT_SENTENCE_CHARS = 45
# 재요청 안내에서 한 줄로 합치는 분량 위반 (length_guidance). 문장 수·글자 수·문장 길이를 따로 말하면 과보정이 생긴다
LENGTH_KINDS = frozenset({"sentence_count", "length_out_of_range", "sentence_too_long", "sentence_too_short"})
# 최소 문장 수 = max(1, BASE_SENTENCES[role] + 항목 수). 항목마다 한 문장 + role 고정 문장(intro 훅 1, outro 요약·마무리 2).
# 항목 3개면 intro 4 / body 3 / outro 5 (기존 값과 같다). 항목 0개면 intro 1 / body 1 / outro 2.
BASE_SENTENCES = {"intro": 1, "body": 0, "outro": 2}

# 영상 끝 인사 (11/27): 마무리(outro) 씬 대본은 이 문구로 끝난다 (합니다체, 마무리 씬 말투와 같다).
# AI 가 이 문구를 마지막 두 문장으로 그대로 쓴다 (prompts/script.md role:outro, 분량에 포함). 빠졌거나 다른 끝인사를 썼으면
# 코드가 끝의 인사 문장을 빼고 이 문구를 붙인다 (with_closing)
CLOSING_LINE = "이것으로 이번 영상을 마치겠습니다. 끝까지 들어 주셔서 감사합니다."
_GREETING = re.compile(r"(마치겠습니다|마칠게요|마치도록 하겠습니다|감사합니다|고맙습니다|수고하셨습니다)[.!]?$")


def with_closing(script: str) -> str:
    """마무리 씬 대본이 CLOSING_LINE 으로 끝나게 한다. 이미 그러면 그대로. 아니면 끝의 인사 문장(마커 없는 것)을 빼고 붙인다."""
    text = script.rstrip()
    if text.endswith(CLOSING_LINE):
        return text
    sentences = split_sentences(text)
    while sentences and "{{" not in sentences[-1] and _GREETING.search(sentences[-1].strip()):
        sentences.pop()
    body = " ".join(s.strip() for s in sentences).strip()
    return f"{body} {CLOSING_LINE}" if body else CLOSING_LINE

LIMITATION_NOTES = [
    f"코드가 검증하는 것: 마커 형식·개수·순서(e1->...->eN 각 한 번, N=항목 수), 문장 50자 이내, 분량 target_chars ±{LENGTH_TOLERANCE:.0%}.",
    "참고(soft)로만 기록: 문장 수가 sentence_plan 과 다른 것, 15자 미만 문장. 합격/불합격에 영향 없음.",
    "코드로 검증하지 못하는 것: (1) 원문(bullets, source_text)에 없는 사실·숫자·용어 추가 여부, "
    "(2) 마커가 해당 글머리를 처음 말하는 구절 바로 앞에 있는지. 이 둘은 프롬프트(server/prompts/script.md)에만 "
    "의존하므로 사람이 검토해야 한다.",
]

LENGTH_WARNING_NOTE = (
    "길이 경고로 통과한 씬이 있다 (--allow-length-warning): 분량 또는 문장 50자 규칙을 어긴 채 통과했다. "
    "scenes[].length_warnings 의 숫자를 보고 사람이 확인해야 한다."
)

MARKER_WARNING_NOTE = (
    "마커 경고로 통과한 씬이 있다: 재요청 뒤에도 마커 바로 뒤의 낱말이 빠져 있다 (조사로 시작, 띄어쓰기만 남음 등). "
    "scenes[].marker_warnings 의 마커 번호를 보고 사람이 대본을 확인해야 한다."
)

IMAGE_NOTE = (
    "그림이 있는 씬: LLM 도 코드도 그림의 내용을 보지 못한다. 대본이 그림 내용을 설명했는지는 확인되지 않으므로 "
    "사람이 검토해야 한다 (프롬프트는 원문 텍스트·노트 범위 안에서 '이 그림을 보면' 정도로만 가리키게 한다)."
)

# 마커 바로 뒤가 조사로 시작하면 마커 뒤에 내용이 없다는 신호다 (예: "{{e2}}이라고 생각하시면 돼요"). 단어의 일부(이름, 가격 등)는 뒤가 공백·문장부호·끝일 때만 센다.
_PARTICLE_AFTER_MARKER = re.compile(r"(?:이라고|라고|이라는|라는|이라며|이라면|에서|에게|으로|[이가은는을를의도로와과만])(?=[\s.,?!]|$)")
_SENTENCE_SPLIT = re.compile(r"(?<=[.?!。！？])\s*")
_PLACEHOLDER = re.compile(r"\{\{([A-Z0-9_]+)\}\}")
_RUN_SPLIT = re.compile(r"[,.?!。！？，]")


class ScriptInputError(ValueError):
    """입력 JSON이 규칙에 맞지 않음."""


class ScriptLimitError(ValueError):
    """씬 수 상한 초과. 호출하지 않았다."""


class ScriptGenError(RuntimeError):
    """씬 대본 생성 실패. errors.json 에 기록했다. LLM 오류가 원인이면 __cause__ 에 그대로 있다."""


class ScriptOut(BaseModel):
    script: str


@dataclass(frozen=True)
class Violation:
    kind: str
    detail: dict = field(default_factory=dict)  # 숫자만 (본문 금지)
    soft: bool = False  # True 면 기록만 한다 (합격/불합격에 영향 없음)

    def as_dict(self) -> dict:
        return {"kind": self.kind, **self.detail, **({"soft": True} if self.soft else {})}


@dataclass(frozen=True)
class SentencePlan:
    sentences: int  # N: 정확히 쓸 문장 수
    avg_chars: float  # c = target / N
    min_chars: int  # 문장당 글자 범위
    max_chars: int
    too_small: bool  # 목표가 role 최소 문장 수에 비해 작아 문장당 평균이 15자 미만


def min_sentences(role: str, n_items: int) -> int:
    return max(1, BASE_SENTENCES[role] + n_items)


def sentence_plan(role: str, target_chars: int, n_items: int = DEFAULT_ITEMS) -> SentencePlan:
    """target_chars 를 문장 수 N 으로 환산한다. 프롬프트, 검증(soft), 문서가 모두 이 함수를 쓴다.

    N = max(min_sentences(role, 항목 수), round(target / 40))  (반올림은 .5 를 올림)
    c = target / N 이 44 를 넘으면 N 을 하나씩 늘린다. 문장당 범위는 c ± 8 을 15~50 안으로 자른다.
    """
    n = max(min_sentences(role, n_items), math.floor(target_chars / AVG_SENTENCE_CHARS + 0.5))
    while target_chars / n > MAX_AVG_SENTENCE_CHARS:
        n += 1
    c = target_chars / n
    lo = max(MIN_SENTENCE_CHARS, round(c - SENTENCE_BAND))
    hi = max(lo, min(MAX_SENTENCE_CHARS, round(c + SENTENCE_BAND)))
    return SentencePlan(n, round(c, 1), lo, hi, c < MIN_SENTENCE_CHARS)


# ---------------------------------------------------------------- 입력


def validate_slides(data: object, warnings: list[dict] | None = None) -> list[dict]:
    """입력을 검증하고 기본값을 채운 씬 목록을 돌려준다.

    warnings 를 주면 설명형 장면의 경고(icon_unknown, mark_dropped)를 {"scene_index": i, ...} 로 덧붙인다.
    """
    if not isinstance(data, dict) or not isinstance(data.get("scenes"), list) or not data["scenes"]:
        raise ScriptInputError("입력은 비어 있지 않은 'scenes' 배열을 가진 JSON 객체여야 합니다")
    scenes = []
    for i, raw in enumerate(data["scenes"]):
        where = f"scenes[{i}]"
        if not isinstance(raw, dict):
            raise ScriptInputError(f"{where}: 객체여야 합니다")
        for key in ("section", "title"):
            if not isinstance(raw.get(key), str) or not raw[key].strip():
                raise ScriptInputError(f"{where}: '{key}' 는 비어 있지 않은 문자열이어야 합니다")
        template = raw.get("template", DEFAULT_TEMPLATE)
        if template not in TEMPLATES:
            raise ScriptInputError(f"{where}: template 은 {'|'.join(TEMPLATES)} 중 하나여야 합니다 (현재: {template!r})")
        image = raw.get("image")
        if image is not None:
            try:
                image = {"path": check_ref(image)}
            except ImageRefError as e:
                raise ScriptInputError(f"{where}: {e}") from None
        bullets = raw.get("bullets")
        if not isinstance(bullets, list):
            raise ScriptInputError(f"{where}: bullets 는 목록이어야 합니다 (현재: {type(bullets).__name__})")
        shape_error = check_shape(template, len(bullets), image is not None)
        if shape_error:
            raise ScriptInputError(f"{where}: {shape_error}")
        for j, b in enumerate(bullets):
            if not isinstance(b, str) or not b.strip():
                raise ScriptInputError(f"{where}: bullets[{j}] 는 비어 있지 않은 문자열이어야 합니다")
            if is_explainer(template):  # 설명형은 글자 수가 아니라 줄 수 한도 (아래 check_explainer)
                continue
            limit = max_item_chars(template, j)
            if len(b) > limit:
                raise ScriptInputError(f"{where}: bullets[{j}] 가 {len(b)}자입니다 ({limit}자 이내여야 함)")
        source = raw.get("source_text", "")
        if source is None:
            source = ""
        if not isinstance(source, str):
            raise ScriptInputError(f"{where}: source_text 는 문자열이어야 합니다")
        role = raw.get("role", "body")
        if role not in ROLES:
            raise ScriptInputError(f"{where}: role 은 {'|'.join(ROLES)} 중 하나여야 합니다 (현재: {role!r})")
        target = raw.get("target_chars", DEFAULT_TARGET_CHARS)
        if isinstance(target, bool) or not isinstance(target, int) or target <= 0:
            raise ScriptInputError(f"{where}: target_chars 는 양의 정수여야 합니다 (현재: {target!r})")
        guide = raw.get("guide")
        if guide is not None and guide not in GUIDES:
            raise ScriptInputError(f"{where}: guide 는 {'|'.join(GUIDES)} 중 하나여야 합니다 (현재: {guide!r})")
        regions = raw.get("regions")  # slide_image: 항목 영역 (렌더러 스포트라이트). 다른 템플릿은 무시한다
        if template == "slide_image" and regions is not None and (err := check_regions(regions, len(bullets))):
            raise ScriptInputError(f"{where}: {err}")
        empty_items = raw.get("empty_items")  # 원문 설명이 빈 항목 번호 (slides_to_scenes 가 붙인다. 프롬프트에만 쓴다)
        if empty_items is not None and (
            not isinstance(empty_items, list) or not empty_items
            or any(isinstance(k, bool) or not isinstance(k, int) or not 0 <= k < len(bullets) for k in empty_items)
            or len(set(empty_items)) != len(empty_items)
        ):  # fmt: skip
            raise ScriptInputError(f"{where}: empty_items 는 bullets 번호(0부터, 중복 없음)의 비어 있지 않은 목록이어야 합니다")
        context = raw.get("context")
        if context is not None:
            if not isinstance(context, dict) or set(context) - set(CONTEXT_KEYS) or any(
                v is not None and (not isinstance(v, str) or not v.strip()) for v in context.values()
            ):
                raise ScriptInputError(f"{where}: context 는 {', '.join(CONTEXT_KEYS)} 만 가진 객체여야 합니다 (값은 비어 있지 않은 문자열 또는 null)")
        layout_version = raw.get("layout_version")  # 설명형 배치 버전 (문서 흐름 새 작업만 2). 렌더 입력으로만 넘기고 프롬프트에는 쓰지 않는다
        if layout_version is not None and (type(layout_version) is not int or layout_version not in LAYOUT_VERSIONS):
            raise ScriptInputError(f"{where}: layout_version 은 {'|'.join(map(str, LAYOUT_VERSIONS))} 중 하나여야 합니다")
        label, theme = raw.get("label"), raw.get("theme")
        if label is not None and (not isinstance(label, str) or not label.strip() or len(label) > MAX_LABEL_CHARS):
            raise ScriptInputError(f"{where}: label 은 비어 있지 않은 {MAX_LABEL_CHARS}자 이내 문자열이어야 합니다")
        if theme is not None and (not isinstance(theme, str) or theme.strip() not in PALETTE_IDS):
            raise ScriptInputError(f"{where}: theme 은 {'|'.join(PALETTE_IDS)} 중 하나여야 합니다")
        scene = {
            "section": raw["section"].strip(),
            "title": raw["title"].strip(),
            "bullets": [b.strip() for b in bullets],
            "template": template,
            "source_text": source.strip(),
            "role": role,
            "target_chars": target,
        }
        if image is not None:
            scene["image"] = image
        if label is not None:  # 렌더 입력으로 그대로 전달한다 (화면 표시와 팔레트 ID 는 scene 이 검증). 값이 없으면 키도 없다
            scene["label"] = label.strip()
        if theme is not None:
            scene["theme"] = theme.strip()
        if guide is not None:  # 프롬프트에만 쓴다 (scenes.json 으로 넘기지 않는다)
            scene["guide"] = guide
        if context is not None:  # 프롬프트에만 쓴다 (scenes.json 으로 넘기지 않는다)
            scene["context"] = {k: (v.strip() if v else None) for k, v in context.items()}
        if template == "slide_image" and regions is not None:  # 렌더 입력으로 그대로 전달한다 (scenes.json -> scene props)
            scene["regions"] = regions
        if empty_items is not None:  # 프롬프트에만 쓴다 (scenes.json 으로 넘기지 않는다)
            scene["empty_items"] = sorted(empty_items)
        if layout_version is not None:  # 렌더 입력으로 그대로 전달한다 (scenes.json -> scene props.layoutVersion)
            scene["layout_version"] = layout_version
        if is_explainer(template):  # 추가 필드 검사·정리 (slideIn·slideOut 은 형식만 보고 넘기지 않는다: lecture 가 덱 순서로 정함)
            chk = check_explainer(template, {**raw, "title": scene["title"], "bullets": scene["bullets"]})
            if chk.error:
                raise ScriptInputError(f"{where}: {chk.error}")
            scene.update(chk.fields)
            if warnings is not None:
                warnings += [{"scene_index": i, **w} for w in chk.warnings]
        elif foreign_keys(template, raw):
            raise ScriptInputError(f"{where}: {template} 템플릿이 받지 않는 필드: {', '.join(foreign_keys(template, raw))}")
        scenes.append(scene)
    return scenes


def neighbor_context(scenes: list[dict], i: int) -> dict:
    """씬 i 의 앞뒤 장면 제목과 섹션. 강의 경계(이 씬이 도입이거나 앞 씬이 마무리, 이 씬이 마무리이거나 다음 씬이 도입)는 None."""
    prev = scenes[i - 1] if i > 0 and scenes[i]["role"] != "intro" and scenes[i - 1]["role"] != "outro" else None
    nxt = (
        scenes[i + 1]
        if i + 1 < len(scenes) and scenes[i]["role"] != "outro" and scenes[i + 1]["role"] != "intro"
        else None
    )
    return {
        "prev_title": prev and prev["title"],
        "prev_section": prev and prev["section"],
        "next_title": nxt and nxt["title"],
        "next_section": nxt and nxt["section"],
    }


# ---------------------------------------------------------------- 검증


def length_range(target_chars: int, tolerance: float = LENGTH_TOLERANCE) -> tuple[float, float]:
    return target_chars * (1 - tolerance), target_chars * (1 + tolerance)


def is_length_warnable(violations: list[Violation]) -> bool:
    """남은 hard 위반이 있고 전부 WARNABLE_KINDS 이면 True (soft 는 보지 않는다)."""
    hard = [v for v in violations if not v.soft]
    return bool(hard) and all(v.kind in WARNABLE_KINDS for v in hard)


def split_sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE_SPLIT.split(text.strip()) if s]


def validate_script(
    script: str, target_chars: int, n_markers: int = DEFAULT_ITEMS, any_order: bool = False, skip: frozenset[str] | set[str] | tuple = ()
) -> list[Violation]:
    """위반 목록 (빈 목록이면 통과). 상세에는 숫자만 담는다. n_markers: 대본에 한 번씩 있어야 할 마커 수(0 허용).

    any_order: 마커 집합만 보고 순서는 보지 않는다 (ANY_ORDER_TEMPLATES 의 LLM 생성에서만 켠다. 기본은 e1..eN 순서).
    skip: 사용자가 일부러 강조를 뺀 마커(장면의 no_cue). 기대 집합에서 뺀다 (번호는 다시 매기지 않는다).
    """
    if not script.strip():
        return [Violation("empty_script")]
    try:
        parsed = parse_markers(script)
    except CueMarkerError:
        return [Violation("marker_format")]

    out: list[Violation] = []
    if parsed.warnings:
        out.append(Violation("marker_duplicate", {"count": len(parsed.warnings)}))
    ids = [m.id for m in parsed.markers]
    expected = [e for e in expected_markers(n_markers) if e not in skip]
    if sorted(ids) != sorted(expected):
        out.append(Violation("marker_set", {"found": len(ids), "expected": len(expected)}))
    elif ids != expected and not any_order:
        out.append(Violation("marker_order"))

    for n, sentence in enumerate(split_sentences(parsed.clean_text), start=1):
        if len(sentence) > MAX_SENTENCE_CHARS:
            out.append(
                Violation(
                    "sentence_too_long",
                    {"sentence": n, "chars": len(sentence), "max": MAX_SENTENCE_CHARS},
                )
            )

    lo, hi = length_range(target_chars)
    chars = len(parsed.clean_text)
    if not lo <= chars <= hi:
        over = chars > hi
        out.append(
            Violation(
                "length_out_of_range",
                {
                    "chars": chars,
                    "target": target_chars,
                    "min": round(lo, 1),
                    "max": round(hi, 1),
                    "direction": "over" if over else "under",
                    # 허용 범위 가장자리까지 / 목표까지의 글자 수 차이 (숫자뿐, 본문 없음)
                    "diff_chars": chars - math.floor(hi) if over else math.ceil(lo) - chars,
                    "diff_from_target": abs(chars - target_chars),
                },
            )
        )
    return out


def soft_violations(
    script: str, role: str, target_chars: int, n_items: int = DEFAULT_ITEMS, has_image: bool = False
) -> list[Violation]:
    """기록만 하는 참고 항목 (합격/불합격에 영향 없음): 문장 수 불일치, 15자 미만 문장, 마커 바로 뒤 조사.

    has_image: 그림 씬의 e1(그림)은 "{{e1}}이 그림을 보면"처럼 지시어로 시작하므로 마커 뒤 조사 검사에서 뺀다.
    """
    try:
        parsed = parse_markers(script)
    except CueMarkerError:
        return []
    clean = parsed.clean_text
    sentences = split_sentences(clean)
    if not sentences:
        return []
    out: list[Violation] = []
    expected = sentence_plan(role, target_chars, n_items).sentences
    if len(sentences) != expected:
        out.append(
            Violation(
                "sentence_count",
                {
                    "found": len(sentences),
                    "expected": expected,
                    "direction": "over" if len(sentences) > expected else "under",
                    "diff_sentences": abs(len(sentences) - expected),
                },
                soft=True,
            )
        )
    for n, sentence in enumerate(sentences, start=1):
        if len(sentence) < MIN_SENTENCE_CHARS:
            out.append(
                Violation(
                    "sentence_too_short",
                    {"sentence": n, "chars": len(sentence), "min": MIN_SENTENCE_CHARS},
                    soft=True,
                )
            )
    for m in parsed.markers:
        if has_image and m.id == "e1":
            continue
        if _PARTICLE_AFTER_MARKER.match(clean, m.char_index):
            out.append(Violation("marker_followed_by_particle", {"marker": int(m.id[1:])}, soft=True))
    return out


def marker_word_violations(script: str, has_image: bool = False) -> list[Violation]:
    """마커 뒤 낱말 빠짐 (재요청 대상, 재요청 뒤에도 남으면 경고 통과). 상세는 마커 번호와 모양(reason)만.

    gap: 마커를 빼면 띄어쓰기가 두 칸 ("여기서 {{e1}} 역할을"), particle: 마커 바로 뒤가 조사 ("맡은 {{e2}}가"),
    alone: 띄어쓰기(또는 문장 처음)와 문장부호(또는 끝) 사이에 마커만 ("핵심은 {{e1}}.").
    has_image: 그림 씬의 e1 은 "{{e1}}이 그림을 보면"처럼 지시어로 시작하므로 뺀다.
    """
    try:
        parsed = parse_markers(script)
    except CueMarkerError:
        return []
    clean = parsed.clean_text
    out: list[Violation] = []
    for m in parsed.markers:
        if has_image and m.id == "e1":
            continue
        i = m.char_index
        before = clean[i - 1] if i else ""
        after = clean[i] if i < len(clean) else ""
        if before.isspace() and after.isspace():
            reason = "gap"
        elif (not before or before.isspace()) and (not after or after in ".,?!"):
            reason = "alone"
        elif _PARTICLE_AFTER_MARKER.match(clean, i):
            reason = "particle"
        else:
            continue
        out.append(Violation("marker_word_missing", {"marker": int(m.id[1:]), "reason": reason}))
    return out


def pace_violations(script: str) -> list[Violation]:
    """설명형 끊어 읽기 (soft): 쉼표·마침표 없이 30자 초과(run_too_long), 쉼표로만 짧은 낱말 4개 이상(comma_list)."""
    try:
        clean = parse_markers(script).clean_text
    except CueMarkerError:
        return []
    out: list[Violation] = []
    for n, sentence in enumerate(split_sentences(clean), start=1):
        for run in _RUN_SPLIT.split(sentence):
            if len(run.strip()) > MAX_RUN_CHARS:
                out.append(Violation("run_too_long", {"sentence": n, "chars": len(run.strip()), "max": MAX_RUN_CHARS}, soft=True))
        # 쉼표 사이 구간이 모두 짧으면 한 나열로 본다: 나열 항목 수 = 연속한 짧은 가운데 구간 수 + 2
        parts = sentence.split(",")
        best = streak = 0
        for mid in parts[1:-1]:
            streak = streak + 1 if len(mid.strip()) <= SHORT_ITEM_CHARS else 0
            best = max(best, streak)
        items = best + 2 if best else 0
        if items > MAX_COMMA_ITEMS:
            out.append(Violation("comma_list", {"sentence": n, "items": items, "max": MAX_COMMA_ITEMS}, soft=True))
    return out


def describe_numbers(v: Violation) -> str:
    """터미널용 한 줄 요약. 숫자와 종류만 (대본 본문 없음)."""
    d = v.detail
    if v.kind == "length_out_of_range":
        word = "초과" if d["direction"] == "over" else "부족"
        return (
            f"분량 {word}: {d['chars']}자 (허용 {d['min']:.0f}~{d['max']:.0f}자, 목표 {d['target']}자, "
            f"범위에서 {d['diff_chars']}자 {word}, 목표 대비 {d['chars'] / d['target']:.2f}배)"
        )
    if v.kind == "sentence_too_long":
        return f"{d['sentence']}번째 문장 {d['chars']}자 (최대 {d['max']}자)"
    if v.kind == "sentence_count":
        word = "초과" if d["direction"] == "over" else "부족"
        return f"[참고] 문장 수 {d['found']}개 (기대 {d['expected']}개, {d['diff_sentences']}개 {word})"
    if v.kind == "sentence_too_short":
        return f"[참고] {d['sentence']}번째 문장 {d['chars']}자 ({d['min']}자 미만)"
    if v.kind == "marker_followed_by_particle":
        return f"[참고] 마커 e{d['marker']} 바로 뒤가 조사로 시작 (내용이 비었을 수 있음)"
    if v.kind == "marker_set":
        return f"마커 {d['found']}개 (기대 {d['expected']}개, 각 한 번)"
    if v.kind == "marker_word_missing":
        return f"마커 e{d['marker']} 뒤 낱말 빠짐 ({MARKER_WORD_REASONS[d['reason']]})"
    return v.kind


def _marker_names(n: int) -> str:
    return ", ".join(f"{{{{e{i}}}}}" for i in range(1, n + 1))


def _marker_eun(i: int) -> str:
    """e{i} 뒤 조사: 숫자 읽기 끝 받침으로 (일·삼·육·칠·팔·십은 "은", 이·사·오·구는 "는")."""
    return "는" if i % 10 in (2, 4, 5, 9) else "은"


def missing_markers(script: str, n_markers: int) -> list[int]:
    """대본에 없는 마커 번호 (1부터). 마커 형식이 틀렸으면 빈 목록."""
    if not script or not _markers_ok(script):
        return []
    ids = {m.id for m in parse_markers(script).markers}
    return [k for k in range(1, n_markers + 1) if f"e{k}" not in ids]


def _describe(
    v: Violation, n_markers: int = DEFAULT_ITEMS, names: list[str] | None = None, template: str | None = None, previous: str = ""
) -> str:
    """재요청 안내 한 줄. names: 마커마다 화면 키워드(cue_targets, 그림은 "그림"). marker_order·marker_set 안내에 쓴다.
    previous: 직전 대본. marker_set 이면 여기서 빠진 마커를 찾아 짚는다."""
    d = v.detail
    if v.kind == "marker_format":
        return "마커 형식이 틀렸습니다. {{e1}} 처럼 띄어쓰기 없이, 짝이 맞게 쓰세요."
    if v.kind == "marker_duplicate":
        return "같은 마커가 중복됐습니다. 각 마커는 정확히 한 번씩만 쓰세요."
    if v.kind == "marker_set":
        if n_markers == 0:
            return f"마커가 {d['found']}개입니다. 이 씬에는 강조할 항목이 없으므로 마커를 쓰지 마세요."
        missing = missing_markers(previous, n_markers)
        if missing and d["found"] > 0:  # 마커가 하나도 없으면 아래 예전 안내. 어느 마커(어느 항목)가 빠졌는지 짚고, 항목을 한 문장에 합치지 말라고 한다 (작업 cd4b1d79: 표 두 행을 한 문장에 합쳐 e3 누락)
            which = ", ".join(
                f"{{{{e{k}}}}}" + (f"({names[k - 1]})" if names and len(names) == n_markers and names[k - 1] else "") for k in missing
            )
            unit, merge = ("표의 각 행은", "행을") if template == "explain_table" else ("각 항목은", "항목을")
            return (
                f"{which}이 빠졌습니다. {unit} 문장 하나로 따로 말하고, {merge} 합치지 마세요. "
                f"{_marker_names(n_markers)}를 각각 정확히 한 번씩 넣으세요."
            )
        return f"마커가 {d['found']}개입니다. {_marker_names(n_markers)}를 각각 정확히 한 번씩 넣으세요."
    if v.kind == "marker_order":
        if names and len(names) == n_markers >= 2:  # 원문 순서를 따라 같은 선택을 되풀이하지 않게 마커마다 키워드를 짚어 준다
            which = ", ".join(f"e{i}{_marker_eun(i)} {name}" for i, name in enumerate(names, start=1))
            order = ", ".join(f"e{i}" for i in range(1, n_markers + 1))
            return f"마커 순서가 틀렸습니다. {which}입니다. 원문 설명의 순서와 달라도 {order} 순서대로 말하세요."
        return f"마커 순서가 틀렸습니다. {' → '.join(f'e{i}' for i in range(1, n_markers + 1))} 순서로 넣으세요."
    if v.kind == "sentence_too_long":
        return f"{d['sentence']}번째 문장이 {d['chars']}자입니다. 한 문장은 {d['max']}자 이내로 나누세요."
    if v.kind == "length_out_of_range":
        verb = "줄이세요" if d["direction"] == "over" else "늘리세요"
        return (
            f"마커를 뺀 글자 수가 {d['chars']}자입니다. 약 {d['diff_from_target']}자 {verb}. "
            f"목표는 {d['target']}자이고, {d['min']:.0f}자 이상 {d['max']:.0f}자 이하여야 합니다."
        )
    if v.kind == "sentence_count":
        verb = "줄이세요" if d["direction"] == "over" else "늘리세요"
        return f"현재 {d['found']}문장입니다. 정확히 {d['expected']}문장으로 {verb}."
    if v.kind == "sentence_too_short":
        return f"{d['sentence']}번째 문장이 {d['chars']}자로 짧습니다. 문장당 {d['min']}자 이상으로 쓰세요."
    if v.kind == "marker_followed_by_particle":
        return f"{{{{e{d['marker']}}}}} 바로 뒤가 조사로 시작합니다. 마커 바로 뒤에 해당 항목의 내용(용어나 정의의 핵심 어구)을 쓰세요."
    if v.kind == "marker_word_missing":
        return (
            f"{{{{e{d['marker']}}}}} 바로 뒤에 키워드 낱말이 없습니다({MARKER_WORD_REASONS[d['reason']]}). "
            "마커를 낱말 자리에 두지 말고, 마커 바로 뒤에 그 키워드 낱말을 직접 쓰세요."
        )
    if v.kind == "empty_script":
        return "대본이 비어 있습니다."
    if v.kind == "invalid_json":
        return '출력이 {"script": "..."} 형식의 JSON 하나가 아니었습니다. 그 형식으로만 출력하세요.'
    return v.kind


# ---------------------------------------------------------------- 프롬프트


def _load_prompt_sections() -> dict[str, str]:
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
    # 한 번에 치환해서, 치환된 값 안의 {{...}} 가 다시 치환되지 않게 한다.
    return _PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), template)


def scene_markers(scene: dict) -> list[str]:
    return expected_markers(len(scene["bullets"]), bool(scene.get("image")))


def scene_no_cue(scene: dict) -> list[str]:
    """장면에서 사용자가 일부러 강조를 뺀 마커 (3_script/scenes.json 의 "no_cue"). 이 장면에 있는 번호만, 차례대로. 없거나 모양이 틀리면 []."""
    raw = scene.get("no_cue")
    if not isinstance(raw, list):
        return []
    expected = scene_markers(scene)
    return [e for e in expected if e in raw]


def cue_targets(scene: dict) -> list[str | None]:
    """마커마다 대본에서 찾을 항목 글 (media.cue_align). 그림 e1 은 None, 설명형 밑줄 핵심어가 있으면 그것을 먼저."""
    marks = scene.get("marks") or []
    words = [marks[i] if i < len(marks) and marks[i] else b for i, b in enumerate(scene["bullets"])]
    return [None, *words] if scene.get("image") else list(words)


def build_prompts(scene: dict, violations: list[Violation] | None = None, previous: str = "") -> tuple[str, str]:
    """(system, user) 프롬프트. violations 가 있으면 재요청용 지시를 덧붙인다."""
    sec = _load_prompt_sections()
    lo, hi = length_range(scene["target_chars"])
    markers = scene_markers(scene)
    n = len(markers)
    plan = sentence_plan(scene["role"], scene["target_chars"], n)
    has_image = bool(scene.get("image"))
    if has_image:  # 그림이 e1, 캡션이 e2.. (LLM 은 그림을 볼 수 없다)
        kind = "image_items" if n > 1 else "image_only"
    elif scene.get("template") in SCREEN_KIND_TEMPLATES or is_explainer(scene.get("template", "")):
        kind = scene["template"]
    else:
        kind = "items" if n else "none"  # 강조할 항목이 있는 씬 / 없는 씬(section_title 등)
    count_values = {
        "COUNT": str(n),
        "CAPTIONS": str(n - 1),
        "MARKER_LIST": _marker_names(n),
        "MARKER_ORDER": " → ".join(markers),
        "LAST": markers[-1] if markers else "",
    }
    rules = _fill(
        sec["rules"],
        {
            "MARKER_RULES": _fill(
                sec[f"markers:{kind}"]
                + ("\n   " + sec["markers:explain_common"] + "\n   " + sec["rules:explain_pace"] if is_explainer(kind) else "")
                + ("\n   " + sec["markers:word_common"] if kind in WORD_RULE_KINDS else "")
                + ("\n   " + sec["markers:word_image"] if kind == "image_items" else "")
                + ("\n   " + sec["markers:image_vary"] if kind in IMAGE_KINDS else "")
                + ("\n   " + sec["markers:screen_order"] if kind in ORDER_RULE_KINDS and n >= 2 else ""),
                count_values,
            ),
            "TARGET": str(scene["target_chars"]),
            "MIN": f"{lo:.0f}",
            "MAX": f"{hi:.0f}",
            "N": str(plan.sentences),
            "C": f"{plan.avg_chars:.0f}",
            "L": str(PROMPT_SENTENCE_CHARS),
        },
    )
    context = scene.get("context") or {}
    linked = bool(context.get("prev_title") or context.get("next_title"))
    rules += "\n" + sec["rules:order"] + ("\n" + sec["rules:flow"] if linked else "")
    system = "\n\n".join(
        [_fill(sec["system"], {"SCREEN": _fill(sec[f"screen:{kind}"], count_values)}), rules, sec[f"role:{scene['role']}"]]
        + ([sec[f"guide:{scene['guide']}"]] if scene.get("guide") else [])
    )
    empty = set(scene.get("empty_items") or ())

    def tag(j: int) -> str:  # 원문 설명이 빈 항목 표시 (없으면 프롬프트가 예전과 글자까지 같다)
        return " " + sec["items:empty"] if j in empty else ""

    if has_image:
        caps = "\n".join(f"{mid}: {b}{tag(j)}" for j, (mid, b) in enumerate(zip(markers[1:], scene["bullets"], strict=True)))
        items = "\n".join(x for x in (sec["items:image"], caps) if x)
    elif is_explainer(kind):
        items = _explainer_items(sec, scene, markers, tag)
    else:
        items = "\n".join(f"{mid}: {b}{tag(j)}" for j, (mid, b) in enumerate(zip(markers, scene["bullets"], strict=True))) if n else sec["items:none"]
    user = _fill(
        sec["user"],
        {
            "SECTION": scene["section"],
            "TITLE": scene["title"],
            "ITEMS": items,
            "SOURCE": scene["source_text"] or sec[f"source:empty_{kind}"],
        },
    )
    if linked:  # 마지막 줄(출력 지시) 앞에 앞뒤 장면을 넣는다
        body, ask = user.rsplit("\n\n", 1)
        user = "\n\n".join([body, _neighbors(sec, scene, context), ask])
    if violations:
        names = [t or "그림" for t in cue_targets(scene)]
        user += "\n\n" + _fill(
            sec["retry"],
            {
                "VIOLATIONS": "\n".join(
                    f"- {line}"
                    # 마커 순서 안내는 분량 안내보다 앞에 (분량만 고치고 순서는 그대로 둔 재요청이 있었다)
                    for line in [_describe(v, n, names) for v in violations if v.kind == "marker_order"]
                    + [length_guidance(scene, violations, previous)]
                    + [_describe(v, n, names, scene.get("template"), previous) for v in violations if v.kind not in LENGTH_KINDS and v.kind != "marker_order"]
                    if line
                ),
                "PREVIOUS": previous,
            },
        )
    return system, user


def _neighbors(sec: dict[str, str], scene: dict, context: dict) -> str:
    def line(side: str) -> str:
        title, section = context.get(f"{side}_title"), context.get(f"{side}_section")
        if not title:
            return sec[f"context:none_{side}"]
        if title == scene["title"]:
            return f"{title} " + sec["context:same_title"]
        # 섹션이 바뀌는 곳만 섹션 이름을 붙인다 (섹션 이름이 제목과 같으면 생략)
        return title + (f" (섹션: {section})" if section and section not in (scene["section"], title) else "")

    return _fill(sec["context:neighbors"], {"PREV": line("prev"), "NEXT": line("next")})


def length_guidance(scene: dict, violations: list[Violation], previous: str) -> str | None:
    """분량 위반(문장 수·글자 수·문장 길이·짧은 문장)을 재요청 안내 한 줄로 합친다. 분량 위반이 없으면 None.

    "정확히 N문장, 문장당 약 c자, 어떤 문장도 L자 이하"를 처음 프롬프트(규칙 5)와 같은 모양으로 다시 말하고,
    직전 대본의 숫자와 늘리거나 줄이는 방법을 덧붙인다. 늘릴 때는 새 내용이 아니라 원문을 다시 풀어 말하게 한다.
    """
    kinds = {v.kind for v in violations}
    if not kinds & LENGTH_KINDS:
        return None
    plan = sentence_plan(scene["role"], scene["target_chars"], len(scene_markers(scene)))
    lo, hi = length_range(scene["target_chars"])
    head = (
        f"분량을 다시 맞추세요. 정확히 {plan.sentences}문장, 문장당 약 {plan.avg_chars:.0f}자, "
        f"어떤 문장도 {PROMPT_SENTENCE_CHARS}자 이하로 씁니다."
    )
    try:
        clean = parse_markers(previous).clean_text
    except CueMarkerError:
        clean = ""
    if sentences := split_sentences(clean):
        head += (
            f" 직전 대본은 {len(sentences)}문장, {len(clean)}자(가장 긴 문장 {max(len(x) for x in sentences)}자)였고, "
            f"목표는 {scene['target_chars']}자({lo:.0f}~{hi:.0f}자)입니다."
        )
    length = next((v for v in violations if v.kind == "length_out_of_range"), None)
    too_long = [v.detail["sentence"] for v in violations if v.kind == "sentence_too_long"]
    if too_long:
        head += f" {', '.join(f'{k}번째' for k in too_long)} 문장이 {MAX_SENTENCE_CHARS}자를 넘었습니다."
    if length and length.detail["direction"] == "under":
        return head + " 늘릴 때는 새 내용을 더하지 말고 원문을 다른 말로 한 번 더 풀어 말하세요."
    if length:
        return head + " 줄일 때는 원문에서 덜 중요한 설명을 빼세요."
    if too_long:
        return head + " 긴 문장은 문장 수를 바꾸지 말고 짧게 줄이세요."
    return head


def _explainer_items(sec: dict[str, str], scene: dict, markers: list[str], tag: Callable[[int], str] = lambda j: "") -> str:
    """설명형 키워드 목록: 마커 없는 추가 글(hub, columns, badge) 줄 + eN 줄 (표는 칸 표시, 밑줄 핵심어, 경고 항목은 표시)."""
    template = scene["template"]
    warn = sec["items:warn"]
    tones = scene.get("tones") or []
    marks = scene.get("marks") or []
    lines = []
    if template == "explain_fanout":
        lines.append(_fill(sec["items:explain_fanout"], {"HUB": scene["hub"]}))
    elif template == "explain_table":
        lines.append(_fill(sec["items:explain_table"], {"COLUMNS": ", ".join(scene["columns"])}))
    elif template == "explain_callout":
        tone = " " + warn if scene.get("tone") == "warn" else ""
        lines.append(_fill(sec["items:explain_callout"], {"BADGE": scene["badge"]}) + tone)
    elif template == "explain_contrast":
        left, right = scene.get("labels") or CONTRAST_DEFAULT_LABELS
        lines.append(_fill(sec["items:explain_contrast"], {"LEFT": left, "RIGHT": right}))
    for i, (mid, b) in enumerate(zip(markers, scene["bullets"], strict=True)):
        line = f"{mid}: {b}"
        if template == "explain_table" and scene.get("texts") is not None:  # 글 칸 표: 칸 글 그대로 (빈칸은 -)
            line += " (" + ", ".join(f"{c}: {t or '-'}" for c, t in zip(scene["columns"], scene["texts"][i], strict=True)) + ")"
        elif template == "explain_table":
            line += " (" + ", ".join(f"{c} {TABLE_CELL_MARKS[v]}" for c, v in zip(scene["columns"], scene["cells"][i], strict=True)) + ")"
        if i < len(marks) and marks[i]:  # explain_lines, explain_callout: 밑줄 핵심어 (null 이면 표시하지 않음)
            line += " " + _fill(sec["items:mark"], {"MARK": marks[i]})
        if i < len(tones) and tones[i] == "warn":
            line += " " + warn
        lines.append(line + tag(i))
    return "\n".join(lines)


# ---------------------------------------------------------------- mock 템플릿

_FILLERS = [
    "천천히 하나씩 짚어 볼게요.",
    "어렵지 않으니 편하게 따라와 주세요.",
    "화면의 키워드를 눈으로 따라가 보세요.",
    "차근차근 가면 금방 익숙해져요.",
    "여기까지는 괜찮죠?",
    "하나씩 보면 생각보다 쉬워요.",
    "잠깐 숨을 고르고 이어 갈게요.",
    "핵심만 가볍게 짚고 갈게요.",
]


def _has_batchim(word: str) -> bool:
    """마지막 글자가 한글이고 받침이 있으면 True (그 외 글자는 받침 없음으로 취급)."""
    last = word.rstrip()[-1:]
    return "가" <= last <= "힣" and (ord(last) - ord("가")) % 28 != 0


def _eul(word: str) -> str:
    return "을" if _has_batchim(word) else "를"


def _ieyo(word: str) -> str:
    return "이에요" if _has_batchim(word) else "예요"


_ORDINALS = ["첫", "두", "세", "네", "다섯"]  # 다섯은 explain_checklist(최대 5개)용. 앞 4개를 쓰는 기존 템플릿 결과는 그대로


def _screen_core(template: str, n: int) -> list[str]:
    """big_statement, definition, checklist 의 mock 본문 문장 (화면 글 없이, 마커는 항목 수만큼)."""
    if template == "big_statement":
        return ["{{e1}}오늘 꼭 기억할 핵심이 바로 이 한 문장이에요."]
    if template == "definition":
        return ["먼저 {{e1}}용어 하나가 무슨 말인지 볼게요.", "쉽게 말하면 {{e2}}이런 뜻을 가진 말이에요."]
    core = []
    for i in range(n):
        ordinal = f"{_ORDINALS[i]} 번째"
        if i == 0:
            core.append(f"{{{{e1}}}}{ordinal} 항목부터 볼게요.")
        elif i == n - 1:
            core.append(f"마지막은 {{{{e{i + 1}}}}}{ordinal} 항목이에요.")
        else:
            core.append(f"이어서 {{{{e{i + 1}}}}}{ordinal} 항목을 볼게요.")
    return core


_EXPLAINER_UNIT = {"explain_lines": "문장", "explain_fanout": "갈래", "explain_table": "줄",
                   "explain_flow": "단계", "explain_callout": "문장", "explain_contrast": "예", "explain_checklist": "항목"}  # fmt: skip
_EXPLAINER_LEAD = {  # 마커 없는 추가 글(hub, columns, badge)을 가리키는 문장. 화면 글은 끼워 넣지 않는다
    "explain_fanout": "가운데 개념에서 여러 갈래로 나뉘어요.",
    "explain_table": "위쪽 기준으로 하나씩 비교해 볼게요.",
    "explain_callout": "여기서 꼭 짚고 갈 점이 있어요.",
    "explain_contrast": "같은 일을 하는 두 방법을 나란히 견줘 볼게요.",
}


def _explainer_core(template: str, n: int, marks: list | None = None) -> list[str]:
    """설명형 mock 본문: 화면 글(문장이 최대 64자) 없이, 마커 뒤에 바로 내용 말이 오고 문장은 50자 이내.

    밑줄 핵심어(marks, 12자 이하)가 있으면 마커 바로 뒤에 그 핵심어를 그대로 말한다 (script.md markers:explain_common).
    """
    unit = _EXPLAINER_UNIT[template]
    core = [_EXPLAINER_LEAD[template]] if template in _EXPLAINER_LEAD else []
    for i in range(n):
        mark = marks[i] if marks and i < len(marks) else None
        name = f"{mark}{'이라는' if _has_batchim(mark) else '라는'} 말" if mark else f"{_ORDINALS[i]} 번째 {unit}"
        if i == 0:
            core.append(f"먼저 {{{{e1}}}}{name}부터 쉽게 풀어 볼게요.")
        elif i == n - 1:
            core.append(f"마지막으로 {{{{e{i + 1}}}}}{name}도 같은 방식이에요.")
        else:
            core.append(f"이어서 {{{{e{i + 1}}}}}{name}{_eul(name)} 볼게요.")
    return core


def template_script(scene: dict) -> str:
    """외부 호출 없는 결정적 템플릿 대본. 길이가 맞지 않으면 그대로 반환하고 검증이 거른다."""
    title = scene["title"]
    bullets = scene["bullets"]
    n = len(bullets)
    head = [f"{title}, 어렵게 느껴진 적 있지 않으세요?"] if scene["role"] == "intro" else []
    has_image = bool(scene.get("image"))
    off = int(has_image)  # 그림이 있으면 그림이 e1, 캡션은 e2부터
    template = scene.get("template")
    explainer = is_explainer(template or "")
    if explainer:
        core = _explainer_core(template, n, scene.get("marks"))
        if head and len(head[0]) > MAX_SENTENCE_CHARS:
            head = ["이 주제, 어렵게 느껴진 적 있지 않으세요?"]
    elif template in SCREEN_KIND_TEMPLATES and not has_image:
        # 화면 글을 대본에 끼워 넣지 않는다 (화면 글이 최대 40~45자라 문장 50자 제한을 넘길 수 있다). 마커는 뜻을 말하는 구절 앞.
        core = _screen_core(template, n)
        if head and len(head[0]) > MAX_SENTENCE_CHARS:
            head = ["이 주제, 어렵게 느껴진 적 있지 않으세요?"]
    elif n == 0 and not has_image:
        core = [f"이번에는 {title}{_eul(title)} 짚어 볼게요."]
    else:
        core = ["먼저 {{e1}}이 그림을 같이 볼게요."] if has_image else []
        for i, b in enumerate(bullets):
            mid = i + 1 + off
            if i == 0 and not has_image:
                core.append(f"{{{{e1}}}}{b}부터 볼게요.")
            elif i == n - 1:
                core.append(f"마지막은 {{{{e{mid}}}}}{b}{_ieyo(b)}.")
            else:
                core.append(f"이어서 {{{{e{mid}}}}}{b}{_eul(b)} 볼게요.")
    if scene.get("template") == "section_title" and n == 0 and not has_image:
        # 구분·표지 씬은 제목이 길어도(최대 80자) 문장 50자 제한을 넘지 않게 제목을 뺀 문장으로 바꾼다 (mock 한정)
        if head and len(head[0]) > MAX_SENTENCE_CHARS:
            head = ["이 주제, 어렵게 느껴진 적 있지 않으세요?"]
        if len(core[0]) > MAX_SENTENCE_CHARS:
            core = ["이번에는 이 주제를 짚어 볼게요."]
    tail: list[str] = []
    if scene["role"] == "outro":
        if n == 0 or explainer or (template in SCREEN_KIND_TEMPLATES and not has_image):
            summary = "여기까지 정리해 볼게요."  # 화면 글을 끼워 넣지 않는 템플릿은 나열하지 않는다
        else:
            summary = f"정리하면 {', '.join(bullets)} 순서예요." if n > 1 else f"정리하면 {bullets[0]}{_ieyo(bullets[0])}."
            if len(summary) > MAX_SENTENCE_CHARS:  # 키워드가 길면 나열하지 않는다 (문장 50자 제한)
                summary = f"정리하면 {n}가지를 짚었어요."
        tail = [summary, "지금까지 핵심을 짚어 봤어요."]  # mock 은 예전 그대로 (끝인사 CLOSING_LINE 은 AI 로 만들 때만)

    def join(parts: list[str]) -> str:
        return " ".join(parts)

    def clean_len(parts: list[str]) -> int:
        return len(parse_markers(join(parts)).clean_text)

    lo, hi = length_range(scene["target_chars"])
    fillers: list[str] = []
    i = 0
    # 분량이 모자라면 상한을 넘지 않는 필러를 순서대로 채운다 (결정적).
    for _ in range(len(_FILLERS) * 200):
        if clean_len(head + core + fillers + tail) >= lo:
            break
        for k in range(len(_FILLERS)):
            cand = _FILLERS[(i + k) % len(_FILLERS)]
            if clean_len(head + core + fillers + [cand] + tail) <= hi:
                fillers.append(cand)
                i = (i + k + 1) % len(_FILLERS)
                break
        else:
            break
    return join(head + core + fillers + tail)


# ---------------------------------------------------------------- 실행


def _generate_with_llm(
    llm: LLMProvider, scene: dict, history: list[tuple[str, list[Violation]]] | None = None
) -> tuple[str, int, list[Violation]]:
    """(script, 호출 횟수, 남은 위반). 위반이면 1회만 다시 요청. LLMError(잘림·상한 등)는 그대로 전파.

    history 에 시도별 (응답 대본, 위반)을 쌓는다 (예외로 끝나도 남는다). 디버그 저장과 보고용.
    """
    history = history if history is not None else []
    violations: list[Violation] = []
    script = ""
    limit = getattr(llm, "max_input_chars", None) or DEFAULT_INPUT_LIMIT
    first_words_only: tuple[str, list[Violation]] | None = None  # 1차 대본이 마커 낱말 빠짐만 있었으면 (대본, 위반)
    for attempt in (1, 2):
        system, user = build_prompts(scene, violations or None, script)
        if len(system) + len(user) > limit and scene.get("context"):
            scene["context_dropped"] = True  # result.json 에 기록 (scenes.json 으로는 넘기지 않는다)
            system, user = build_prompts({**scene, "context": None}, violations or None, script)
        try:
            script = llm.generate_json(system, user, ScriptOut).script
        except LLMResponseError:
            script, violations = "", [Violation("invalid_json")]
            history.append((script, violations))
            if first_words_only:  # 재요청이 JSON 오류면 마커 경고만 있던 1차 대본으로 돌아간다
                return first_words_only[0], 2, first_words_only[1]
            continue
        hard = validate_script(script, scene["target_chars"], len(scene_markers(scene)), scene.get("template") in ANY_ORDER_TEMPLATES)
        words = marker_word_violations(script, bool(scene.get("image")))
        # 고칠 것이 있을 때만 참고(soft) 항목을 함께 보고하고 재요청 안내에 쓴다 (문장 수가 앞).
        soft = soft_violations(script, scene["role"], scene["target_chars"], len(scene_markers(scene)), bool(scene.get("image")))
        violations = [*soft, *hard, *words] if hard or words else []
        history.append((script, violations))
        if not hard and not words:
            return script, attempt, []
        if not hard and attempt == 2:  # 재요청 뒤에도 마커 낱말 빠짐만 남음: 경고로 통과
            return script, 2, words
        if not hard:
            first_words_only = (script, words)
        elif first_words_only:  # 재요청이 더 나쁨(hard 위반): 마커 경고만 있던 1차 대본으로 돌아간다
            return first_words_only[0], 2, first_words_only[1]
    return script, 2, violations


def _save_debug_raw(path: Path, scene_index: int, history: list[tuple[str, list[Violation]]]) -> None:
    """실패한 씬의 모델 응답 대본만 저장한다 (프롬프트·원문·키는 넣지 않는다)."""
    blocks = []
    for k, (script, vs) in enumerate(history, start=1):
        chars = len(parse_markers(script).clean_text) if script and _markers_ok(script) else None
        head = f"=== 씬 {scene_index} 시도 {k} (마커 제외 {chars if chars is not None else '?'}자; 위반: "
        head += ", ".join(v.kind for v in vs) + ") ==="
        blocks.append(head + "\n" + (script or "(JSON 형식이 아니어서 저장할 대본 없음)"))
    path.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")


def _markers_ok(script: str) -> bool:
    try:
        parse_markers(script)
    except CueMarkerError:
        return False
    return True


# ---------------------------------------------------------------- 빠진 마커 자동 보정
# 재요청까지 실패한 씬에서 마커 몇 개만 빠졌으면 (모델이 항목 둘을 한 문장에 합쳐 하나를 빼먹는 경우, 작업 cd4b1d79) 작업을 멈추지 않고
# 빠진 마커를 넣고 경고로 남긴다. 사용자에게 문서를 규칙에 맞춰 쓰게 하지 않고 시스템이 형식을 보정한다.
# 넣는 자리 (앞뒤 마커 사이에서만 찾는다. 그래서 마커 순서 e1, e2, … 가 유지된다):
#   1) 항목 이름(화면 키워드·표 행 이름·bullet 글)이 나오는 문장의 시작. 그 문장 시작이 앞 마커보다 앞이면(합쳐진 문장) 그 이름 바로 앞
#   2) 이름을 못 찾으면 앞 마커 문장과 뒤 마커 문장 사이의 문장 경계 (첫 번째)
#   3) 그것도 없으면 앞 마커 바로 뒤 문장 경계 (뒤 마커가 있는 문장의 시작일 수 있다)
# 마커가 하나도 없거나, 순서가 꼬였거나, 중복·형식 오류·없는 번호가 있으면 보정하지 않는다 (지금처럼 실패).
MARKER_AUTOFIX_WARNING = "marker_autofixed"


def autofix_message(scene_no: int, markers: list[str]) -> str:
    """경고 한 줄 (예: "marker_autofixed: scene 4, e3"). scene_no 는 1부터 (품질 리포트의 scene 과 같다)."""
    return f"{MARKER_AUTOFIX_WARNING}: scene {scene_no}, {', '.join(markers)}"


_MARKER_TOKEN = re.compile(r"\{\{(e\d+)\}\}")
_SENTENCE_END = re.compile(r"[.?!。！？]+\s*")


def _sentence_starts(script: str) -> list[int]:
    return [0, *(m.end() for m in _SENTENCE_END.finditer(script) if m.end() < len(script))]


def _item_names(scene: dict, k: int) -> list[str]:
    """마커 k(0부터)의 항목 이름 후보: 화면 키워드(cue_targets), bullet 글 (그림 e1 은 없음). 빈 것·중복은 뺀다."""
    names = [cue_targets(scene)[k]]
    off = k - (1 if scene.get("image") else 0)
    if 0 <= off < len(scene["bullets"]):
        names.append(scene["bullets"][off])
    return list(dict.fromkeys(n.strip() for n in names if isinstance(n, str) and n.strip()))


def _insert_pos(script: str, scene: dict, expected: list[str], mid: str) -> int | None:
    pos = {m.group(1): (m.start(), m.end()) for m in _MARKER_TOKEN.finditer(script)}
    k = expected.index(mid)
    prev = [pos[e] for e in expected[:k] if e in pos]
    nxt = [pos[e] for e in expected[k + 1 :] if e in pos]
    lo = prev[-1][1] if prev else 0  # 앞 마커 끝 (없으면 대본 처음)
    hi = nxt[0][0] if nxt else len(script)  # 뒤 마커 시작 (없으면 대본 끝)
    starts = _sentence_starts(script)
    taken = {s for s, _ in pos.values()}  # 마커가 이미 있는 자리 (마커 두 개가 붙지 않게)
    for name in _item_names(scene, k):  # 1) 항목 이름
        idx = script.find(name, lo, hi)
        if idx == -1:
            continue
        sent = max(s for s in starts if s <= idx)
        return sent if sent >= lo and sent not in taken else idx  # 문장 시작이 앞 마커보다 앞이면(합쳐진 문장) 이름 바로 앞
    hi_sent = max(s for s in starts if s <= hi) if nxt else len(script) + 1  # 뒤 마커가 있는 문장의 시작
    between = [s for s in starts if lo <= s < hi_sent and s not in taken]
    if between:  # 2) 앞뒤 마커 사이의 문장 경계
        return between[0]
    after = [s for s in starts if lo <= s <= hi]
    if after:  # 3) 앞 마커 바로 뒤 문장 경계
        return after[0]
    return None


def autofix_markers(script: str, scene: dict) -> tuple[str, list[str]] | None:
    """빠진 마커를 넣은 (대본, 넣은 마커 id 목록). 보정할 것이 없거나 보정할 수 없으면 None. 음성 글자(마커를 뺀 글)는 그대로다.
    장면의 no_cue(사용자가 일부러 강조를 뺀 마커)는 빠진 것으로 보지 않는다 (실수로 빠진 마커에만 쓰는 안전장치)."""
    expected = scene_markers(scene)
    no_cue = set(scene_no_cue(scene))
    if not expected or not script or not _markers_ok(script):
        return None
    parsed = parse_markers(script)
    ids = [m.id for m in parsed.markers]
    if parsed.warnings or not ids or any(i not in expected for i in ids):
        return None  # 중복, 마커 0개, 없는 번호
    if ids != sorted(ids, key=expected.index):
        return None  # 순서가 꼬임
    missing = [e for e in expected if e not in ids and e not in no_cue]
    if not missing:
        return None
    for mid in missing:  # 앞 번호부터 넣는다 (먼저 넣은 마커가 다음 마커의 "앞 마커"가 된다)
        p = _insert_pos(script, scene, expected, mid)
        if p is None:
            return None
        script = script[:p] + "{{" + mid + "}}" + script[p:]
    if not _markers_ok(script) or [m.id for m in parse_markers(script).markers] != [e for e in expected if e not in no_cue]:
        return None  # 순서 검사: 보정 뒤 정확히 e1, e2, … (no_cue 는 빼고) 이어야 한다
    return script, missing


def normalize_markers(script: str, scene: dict) -> tuple[str, dict]:
    """저장할 때와 렌더 직전에 같이 쓰는 마커 보정. (보정한 대본, {"deduped": 지운 중복 수, "stripped": 뺀 no_cue 마커, "autofixed": 넣은 마커}).

    - 같은 마커가 또 나오면 첫 것만 남긴다
    - no_cue(사용자가 일부러 강조를 뺀 마커)에 있으면 대본에서 뺀다 (강조 없음)
    - 그 밖에 빠진 마커는 autofix_markers 로 넣는다 (실수 안전장치. 넣을 수 없으면 그대로 두고 검사가 거절한다)
    - 마커 모양이 틀리면(marker_format) 고치지 않는다: CueMarkerError 를 그대로 올린다 (검사가 거절한다)
    마커만 더하거나 빼므로 음성 글자(마커를 뺀 글)는 그대로다."""
    parse_markers(script)  # marker_format 이면 CueMarkerError
    no_cue = set(scene_no_cue(scene))
    seen: set[str] = set()
    info: dict = {"deduped": 0, "stripped": [], "autofixed": []}

    def keep(m: re.Match) -> str:
        mid = m.group(1)
        if mid in seen:
            info["deduped"] += 1
            return ""
        seen.add(mid)
        if mid in no_cue:
            info["stripped"].append(mid)
            return ""
        return m.group(0)

    fixed = _MARKER_TOKEN.sub(keep, script)
    fix = autofix_markers(fixed, scene)
    if fix is not None:
        fixed, info["autofixed"] = fix
    return fixed, info


def script_warning_count(result: dict) -> int:
    """대본 단계 경고 수 (status.json warning_count): 길이 경고로 통과한 씬 + 빠진 마커를 넣어 통과한 씬."""
    return len(result.get("length_warning_scenes", [])) + len(result.get("marker_autofixed", []))


def _would_fail(violations: list[Violation], allow_length_warning: bool) -> bool:
    """run_script_gen 이 이 위반으로 씬을 실패시키는지 (마커 낱말 경고는 통과, 분량 위반만이면 길이 경고 허용일 때 통과)."""
    others = [v for v in violations if v.kind not in RETRY_WARN_KINDS]
    return bool(others) and not (allow_length_warning and is_length_warnable(others))


def _autofix_from_history(
    scene: dict, history: list[tuple[str, list[Violation]]], allow_length_warning: bool
) -> tuple[str, list[str], list[Violation]] | None:
    """재요청까지 실패한 씬: 시도 대본(마지막 시도부터)에서 빠진 마커를 넣어 통과하는 것을 찾는다. (대본, 넣은 마커, 남은 위반) 또는 None.

    보정 뒤 남은 hard 위반이 없거나, 길이 경고 허용이 켜져 있고 분량·문장 길이 위반만 남아야 통과로 본다 (보정 전과 같은 기준)."""
    for script, vs in reversed(history):
        if not any(v.kind == "marker_set" for v in vs):
            continue
        fix = autofix_markers(script, scene)
        if fix is None:
            continue
        fixed, added = fix
        n = len(scene_markers(scene))
        hard = validate_script(fixed, scene["target_chars"], n, scene.get("template") in ANY_ORDER_TEMPLATES)
        if hard and not (allow_length_warning and is_length_warnable(hard)):
            continue
        words = marker_word_violations(fixed, bool(scene.get("image")))
        soft = soft_violations(fixed, scene["role"], scene["target_chars"], n, bool(scene.get("image")))
        return fixed, added, ([*soft, *hard, *words] if hard else words)
    return None


def run_script_gen(
    input_path: Path,
    out_dir: Path,
    *,
    llm: LLMProvider | None,
    model_label: str,
    max_scenes: int | None = DEFAULT_MAX_SCENES,
    say: Callable[[str], None] = print,
    replay: bool = False,
    debug_save_raw: bool = False,
    allow_length_warning: bool = False,
) -> dict:
    """llm=None 이면 mock 템플릿. max_scenes=None 이면 씬 수 상한 없음 (mock 전용).

    replay: llm 이 캐시만 쓰는 LLM 임을 알리는 표시 (안내 문구용, 호출 0회).
    debug_save_raw: 실패한 씬의 모델 응답 대본을 <out>/debug_raw.txt 에 저장 (기본 꺼짐).
    allow_length_warning: 마지막 시도에 분량·문장 50자 위반만 남으면 경고와 함께 통과 (기본 꺼짐, mock 포함).
    """
    try:
        data = json.loads(Path(input_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ScriptInputError(f"입력 파일을 읽을 수 없습니다: {type(e).__name__}") from None
    explainer_warnings: list[dict] = []
    scenes = validate_slides(data, explainer_warnings)
    for w in explainer_warnings:
        say(f"경고: 씬 {w['scene_index']} {w['code']} ({w['field']}[{w['index']}]) -> null")
    base_dir = Path(input_path).parent  # 그림(media/...)은 입력 JSON 옆에 있다
    for i, scene in enumerate(scenes):  # 호출 전에 그림 파일이 있는지 확인한다
        if scene.get("image"):
            try:
                resolve_in(base_dir, scene["image"])
            except ImageRefError as e:
                raise ScriptInputError(f"scenes[{i}]: {e}") from None

    if max_scenes is not None and len(scenes) > max_scenes:
        raise ScriptLimitError(
            f"씬 {len(scenes)}개가 상한 {max_scenes}개를 넘어 호출하지 않았습니다 (--max-scenes로 변경)"
        )
    n = len(scenes)
    if llm is None:
        say(f"씬 {n}개, 모델 mock(템플릿), 외부 호출 0회")
    elif replay:
        say(f"씬 {n}개, 모델 {model_label}, 캐시 전용(replay): 호출 0회, 캐시가 없으면 중단")
    else:
        say(f"씬 {n}개, 모델 {model_label}, 예상 호출 {n}회 (재요청 포함 최대 {2 * n}회)")

    if allow_length_warning:
        say("길이 경고 허용: 켜짐 (분량·문장 50자 위반만 남으면 경고하고 통과, 마커 위반은 중단)")

    for i, scene in enumerate(scenes):  # 앞뒤 장면: 입력에 context 가 없으면 씬 순서로 채운다 (프롬프트에만 쓴다)
        if "context" not in scene:
            scene["context"] = neighbor_context(scenes, i)
    for i, scene in enumerate(scenes):
        plan = sentence_plan(scene["role"], scene["target_chars"], len(scene_markers(scene)))
        if plan.too_small:
            say(
                f"경고: 씬 {i} 목표 {scene['target_chars']}자는 {scene['role']} 최소 {plan.sentences}문장에 비해 "
                f"작아 문장당 평균 {plan.avg_chars:.0f}자입니다. target_chars 를 키우세요"
            )

    out_dir.mkdir(parents=True, exist_ok=True)
    archive_errors(out_dir)  # 이전 실행의 실패 기록은 지우지 않고 errors_<n>.json 으로 남긴다 (원인 추적)
    (out_dir / "debug_raw.txt").unlink(missing_ok=True)  # 이전 실행의 흔적이 남아 헷갈리지 않게
    out_scenes: list[dict] = []
    stats: list[dict] = []
    warned_scenes: list[int] = []
    moved_total = 0
    marker_scenes: list[int] = []
    autofix_warnings: list[dict] = []  # 빠진 마커를 넣어 통과한 씬 (result.json marker_autofixed, warnings)
    for i, scene in enumerate(scenes):
        cause: LLMError | None = None
        history: list[tuple[str, list[Violation]]] = []
        if llm is None:
            script = template_script(scene)
            n_markers = len(scene_markers(scene))
            hard = validate_script(script, scene["target_chars"], n_markers)
            soft = soft_violations(script, scene["role"], scene["target_chars"], n_markers, bool(scene.get("image"))) if hard else []
            words = marker_word_violations(script, bool(scene.get("image")))  # mock 은 재요청이 없으니 경고로만
            attempts, violations, error = 0, [*soft, *hard, *words], None
        else:
            try:
                with retry_hint.skipping_cache(i in retry_hint.fresh_scenes()):  # 다시 시도가 실패했던 장면에만 캐시 읽기를 건너뛴다 (기본은 빈 집합)
                    script, attempts, violations = _generate_with_llm(llm, scene, history)
                error = None
            except LLMError as e:
                script, attempts, violations, error = "", 0, [], type(e).__name__
                cause = e
        autofixed: list[str] = []
        if llm is not None and error is None and _would_fail(violations, allow_length_warning):
            fix = _autofix_from_history(scene, history, allow_length_warning)  # 재요청까지 실패: 빠진 마커만이면 넣고 경고로 통과
            if fix is not None:
                script, autofixed, violations = fix
        if llm is not None and scene["role"] == "outro" and script and not error:  # mock(템플릿) 대본은 그대로
            script = with_closing(script)
        marker_warn = [v for v in violations if v.kind in RETRY_WARN_KINDS]
        others = [v for v in violations if v.kind not in RETRY_WARN_KINDS]
        warned = bool(others) and allow_length_warning and error is None and is_length_warnable(others)
        if error or (others and not warned):
            entry = {
                "scene_index": i,
                "error": error,
                "violations": [v.as_dict() for v in violations],
                "attempts": attempts,
            }
            if cause is not None:  # 짧은 식별자만. 메시지 원문은 쓰지 않는다.
                for k in ("status", "error_type", "request_id"):
                    if getattr(cause, k) is not None:
                        entry[k] = getattr(cause, k)
            (out_dir / "errors.json").write_text(
                json.dumps({"errors": [entry]}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            for k, (_, vs) in enumerate(history, start=1):
                for v in vs:
                    say(f"  씬 {i} 시도 {k}: {describe_numbers(v)}")
            if debug_save_raw and history:
                _save_debug_raw(out_dir / "debug_raw.txt", i, history)
                say(f"  모델 응답 대본 저장: {out_dir / 'debug_raw.txt'}")
            raise ScriptGenError(
                f"씬 {i} 대본 생성 실패, 중단합니다 ({error or ', '.join(v.kind for v in violations)}). "
                f"{out_dir / 'errors.json'} 참고"
            ) from cause
        # 강조 마커를 그 항목을 말하는 어절 앞으로 (음성 글자는 그대로). 마커 id 로 항목 글을 짝짓는다
        # (ANY_ORDER_TEMPLATES 는 e3, e2, e1 순서도 통과한다. 집합이 다르면 align 이 손대지 않는다)
        targets = dict(zip(scene_markers(scene), cue_targets(scene), strict=True))
        script, cue_moves = (align_markers(script, targets) if script and _markers_ok(script) else (script, []))
        moved_total += len(cue_moves)
        if cue_moves and marker_warn:  # 마커를 낱말 앞으로 옮겨 고쳐진 곳은 경고에서 뺀다 (옮긴 뒤 대본으로 다시 검사)
            marker_warn = marker_word_violations(script, bool(scene.get("image")))
        parsed = parse_markers(script)
        out_scene = {
            "section": scene["section"],
            "title": scene["title"],
            "bullets": scene["bullets"],
            "template": scene["template"],
            "script": script,
            "voice_id": "mock",
        }
        if scene.get("image"):  # 그림은 이 단계의 <out>/media/ 로 복사하고 JSON 에는 상대경로만 둔다
            out_scene["image"] = copy_into(base_dir, scene["image"], out_dir)
        for key in ("label", "theme", "regions", *EXPLAINER_FIELDS.get(scene["template"], ()), "layout_version", "v4_shape"):  # layout_version: 문서 흐름 새 작업만 있다, v4_shape: media/v4_shape.py
            if key in scene:
                out_scene[key] = scene[key]
        out_scenes.append(out_scene)
        length_warnings = [v.as_dict() for v in others if not v.soft] if warned else []
        if warned:  # 숫자와 종류만 (본문 없음)
            warned_scenes.append(i)
            for v in others:
                if not v.soft:
                    say(f"⚠ 경고 통과: 씬 {i} — {describe_numbers(v)}")
        if marker_warn:  # 마커 번호와 모양만 (본문 없음)
            marker_scenes.append(i)
            say(f"⚠ 마커 경고: 씬 {i} — " + ", ".join(describe_numbers(v) for v in marker_warn))
        if autofixed:  # 장면 번호는 품질 리포트와 같은 1부터
            autofix_warnings.append({"scene": i + 1, "scene_index": i, "markers": autofixed})
            say(f"⚠ {autofix_message(i + 1, autofixed)}")
        stats.append(
            {
                "scene_index": i,
                "role": scene["role"],
                "clean_chars": len(parsed.clean_text),
                "target_chars": scene["target_chars"],
                "markers": [m.id for m in parsed.markers],
                "llm_calls": attempts,
                "sentences": len(split_sentences(parsed.clean_text)),
                "sentences_planned": sentence_plan(scene["role"], scene["target_chars"], len(scene_markers(scene))).sentences,
                **({"image": True} if scene.get("image") else {}),
                **({"context_dropped": True} if scene.get("context_dropped") else {}),
                **({"length_warnings": length_warnings} if warned else {}),
                **({"marker_warnings": [{"marker": v.detail["marker"], "reason": v.detail["reason"]} for v in marker_warn]} if marker_warn else {}),
                **({"cue_moves": [m.as_dict() for m in cue_moves]} if cue_moves else {}),
                **({"marker_autofixed": autofixed} if autofixed else {}),
                # 참고 항목 (합격/불합격에 영향 없음)
                "soft": [
                    v.as_dict()
                    for v in soft_violations(script, scene["role"], scene["target_chars"], len(scene_markers(scene)), bool(scene.get("image")))
                    + (pace_violations(script) if is_explainer(scene["template"]) else [])
                ],
            }
        )
        if is_explainer(scene["template"]) and (pace := pace_violations(script)):
            say(f"참고: 씬 {i} 끊어 읽기 규칙 위반 {len(pace)}개 ({', '.join(v.kind for v in pace)}, result.json soft)")

    (out_dir / "scenes.json").write_text(
        json.dumps({"scenes": out_scenes}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    notes = (
        LIMITATION_NOTES
        + ([LENGTH_WARNING_NOTE] if warned_scenes else [])
        + ([MARKER_WARNING_NOTE] if marker_scenes else [])
        + ([IMAGE_NOTE] if any(sc.get("image") for sc in scenes) else [])
    )
    result = {
        "model": model_label,
        "scene_count": n,
        "notes": notes,
        "scenes": stats,
        **({"allow_length_warning": True, "length_warning_scenes": warned_scenes} if allow_length_warning else {}),
        **({"explainer_warnings": explainer_warnings} if explainer_warnings else {}),
        **({"marker_autofixed": autofix_warnings, "warnings": [autofix_message(w["scene"], w["markers"]) for w in autofix_warnings]}
           if autofix_warnings else {}),
    }
    if moved_total:
        say(f"강조 위치 맞춤: 마커 {moved_total}개를 그 항목을 말하는 곳으로 옮김 (result.json 의 cue_moves)")
    if marker_scenes:
        say(f"⚠ 마커 경고로 통과한 씬 {len(marker_scenes)}개: {marker_scenes} (result.json 의 marker_warnings 확인)")
    if warned_scenes:
        say(f"⚠ 길이 경고로 통과한 씬 {len(warned_scenes)}개: {warned_scenes} (result.json 의 length_warnings 확인)")
    (out_dir / "result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return result


def dry_run(input_path: Path, max_scenes: int | None = DEFAULT_MAX_SCENES, say: Callable[[str], None] = print) -> dict:
    """--dry-run: 입력 검증만 하고 real 로 돌렸을 때의 예상 호출과 음성 글자 수를 알려 준다. 외부 호출 0회, 파일을 쓰지 않는다.

    음성 글자 수는 대본이 나오기 전이라 target_chars 합계로 추정한다 (합격 범위 ±10%, 길이 경고 통과는 더 길 수 있음).
    """
    try:
        data = json.loads(Path(input_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ScriptInputError(f"입력 파일을 읽을 수 없습니다: {type(e).__name__}") from None
    warnings: list[dict] = []
    scenes = validate_slides(data, warnings)
    n = len(scenes)
    if max_scenes is not None and n > max_scenes:
        say(f"주의: 씬 {n}개가 real 상한 {max_scenes}개를 넘습니다 (--max-scenes 필요)")
    target = sum(sc["target_chars"] for sc in scenes)
    lo, hi = length_range(target)
    templates = sorted({sc["template"] for sc in scenes})
    summary = {"scenes": n, "templates": templates, "llm_calls": n, "llm_calls_max": 2 * n,
               "tts_chars_target": target, "tts_chars_range": [round(lo), round(hi)], "warnings": len(warnings)}  # fmt: skip
    say(f"[dry-run] 씬 {n}개 (템플릿 {', '.join(templates)}), 외부 호출 0회")
    say(f"[dry-run] --llm real: 예상 Claude 호출 {n}회 (재요청 포함 최대 {2 * n}회)")
    say(f"[dry-run] --tts real: 예상 ElevenLabs 글자 수 약 {target}자 (합격 범위 {round(lo)}~{round(hi)}자, "
        "--allow-length-warning 으로 통과한 씬이 있으면 더 길 수 있음)")  # fmt: skip
    if warnings:
        say(f"[dry-run] 설명형 경고 {len(warnings)}개 (icon_unknown, mark_dropped: null 로 바꿔 그림)")
    return summary


def _replay_post(url: str, headers: dict, body: bytes) -> tuple[int, bytes]:
    """--replay 의 http_post: 네트워크 경로가 구조적으로 없다. 캐시 미스면 여기서 중단."""
    raise LLMError(
        "캐시 없음: --replay 는 호출하지 않습니다. 모델, 프롬프트(target_chars 포함), max_tokens 가 "
        "처음 호출했을 때와 하나라도 다르면 캐시 키가 달라 캐시를 찾지 못합니다"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline.script_gen", description="슬라이드 JSON -> scenes.json")
    ap.add_argument("input", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--llm", choices=["mock", "real"], default="mock", help="real 은 실제 API 호출(비용)")
    ap.add_argument("--model", help="모델 ID (기본: 설정 LLM_MODEL, claude-haiku-5-5)")
    ap.add_argument(
        "--max-scenes", type=int, default=DEFAULT_MAX_SCENES, help="real 모드 씬 수 상한 (기본 10)"
    )
    ap.add_argument(
        "--replay",
        action="store_true",
        help="캐시된 응답만 사용해 검증을 다시 돌린다 (호출 불가, 키 불필요). --llm 값과 무관",
    )
    ap.add_argument(
        "--debug-save-raw",
        action="store_true",
        help="실패한 씬의 모델 응답 대본을 <out>/debug_raw.txt 에 저장 (기본 꺼짐)",
    )
    ap.add_argument(
        "--allow-length-warning",
        action="store_true",
        help="마지막 시도에 분량·문장 50자 위반만 남으면 경고와 함께 통과 (기본 꺼짐, 마커 위반은 계속 중단)",
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="입력 검증만 하고 real 실행 시 예상 Claude 호출 수와 ElevenLabs 글자 수를 보여 줌 (외부 호출 0회, 파일 안 씀)",
    )
    args = ap.parse_args(argv)
    if args.dry_run:
        try:
            dry_run(args.input, args.max_scenes)
        except ScriptInputError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        return 0
    try:
        if args.replay:
            settings = get_settings()
            label = args.model or settings.llm_model
            llm = ClaudeLLM(
                "replay-no-key",  # 전송되지 않는 자리표시자 (http_post 가 항상 예외)
                model=label,
                max_tokens=settings.llm_max_tokens,
                max_input_chars=settings.llm_max_input_chars,
                cost_log_path=Path(os.devnull),  # 리플레이는 비용 로그를 건드리지 않는다
                http_post=_replay_post,
            )
            limit = None
        elif args.llm == "real":
            settings = get_settings().model_copy(update={"provider_mode": "real"})
            if args.model:
                settings = settings.model_copy(update={"llm_model": args.model})
            llm: LLMProvider | None = get_llm(settings)
            label, limit = settings.llm_model, args.max_scenes
        else:
            llm, label, limit = None, "mock", None
        run_script_gen(
            args.input,
            args.out,
            llm=llm,
            model_label=label,
            max_scenes=limit,
            replay=args.replay,
            debug_save_raw=args.debug_save_raw,
            allow_length_warning=args.allow_length_warning,
        )
    except (ScriptInputError, ScriptLimitError, ScriptGenError, LLMError) as e:
        # 원인(API 오류 상태코드·type·message)이 감싸져 사라지지 않게 먼저 출력한다.
        if isinstance(e.__cause__, LLMError):
            print(f"error: {e.__cause__}", file=sys.stderr)
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"wrote {args.out / 'scenes.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

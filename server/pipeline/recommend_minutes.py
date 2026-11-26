"""자료를 넣었을 때 추천 분량 (웹 문서 흐름, 외부 호출 0회).

계산은 하나다: pipeline.length_fit.recommend_for_points (핵심 내용 수 → 한도 안에 드는 가장 짧은 분량, 한도 = 분량 x 110%).
목차 확인 화면의 경고(api.doc_flow.length_hint)도 같은 함수를 쓰고, 입력만 다르다.
이 모듈은 자료에서 핵심 내용 수를 어림하는 일만 한다 (목차가 아직 없으므로):
- 필요한 핵심 내용 수 = ceil(글자 수 / 180)  (장면 하나가 약 180자(TARGET_CHARS body)를 말한다).
- 제목으로 섹션을 나눌 수 있는 자료(마크다운): max(글자 어림, 섹션 수) (섹션마다 한 장면은 있어야 한다).
  10분에서 규칙 목차가 더 늘지 않으면(자료를 다 썼으면) 그 개수를 넘지 않는다.
진짜 실행의 씬 수·글자 상한(max_scenes, max_chars. 0 = 제한 없음)이 켜져 있으면 그 상한을 통과하는 개수까지만 센다
(씬 수는 핵심 내용 + 도입·정리 2개, 글자는 씬당 목표 180자: 영상 만들기 예상과 같은 셈법). 못 담으면 over.
"""

from __future__ import annotations

import math
import re

from pipeline.length_fit import recommend_for_points
from pipeline.outline import FIXED_SCENES, MAX_MINUTES, Chunk, Sources, _heading_groups_with_items, _heading_outline, budget, mock_outline
from pipeline.outline_to_scenes import TARGET_CHARS

TOPIC = "자료"  # 목차 제목에만 쓰인다 (개수 계산에는 영향 없음)


def points_at(sources: Sources, minutes: int) -> int:
    """웹 목차 규칙으로 minutes 분 목차를 만들면 들어가는 핵심 내용 개수."""
    b = budget(minutes)
    res = _heading_outline(TOPIC, None, b, sources)
    out = res[0] if res is not None else mock_outline(TOPIC, None, b, sources)
    return sum(len(s.points) for s in out.sections)


# 글자 수 셈 (추천 분량에만 쓴다. 목차·대본에 쓰는 원문 조각은 그대로 둔다).
# 같은 내용의 md 와 PDF 가 같은 분량으로 추천되게, PDF 에서 꺼낸 글에만 붙는 것을 빼고 센다 (11/26 security_rules: md 5분, PDF 6분이던 것):
# - 띄어쓰기: PDF 글자 꺼내기가 문장부호·괄호·따옴표 앞뒤와 "숫자 단위" 사이에 넣는 칸 ("( 가상 ) 의", "12 자", "정한다 .")
# - 제목 줄: md 는 제목(#)이 조각 글에 들어가지 않지만 PDF 는 "2. 계정과 비밀번호", "2.1 비밀번호 만들기" 같은 줄이 글에 남는다
_SPACE_BEFORE = re.compile(r"[ \t]+(?=[.,;:!?)\]}」』])")
_SPACE_AFTER = re.compile(r"(?<=[(\[{「『])[ \t]+")
_SPACE_IN_QUOTES = re.compile(r"(['\"‘“])[ \t]+([^'\"’”\n]*?)[ \t]+(['\"’”])")
_SPACE_NUMBER_UNIT = re.compile(r"(?<=[0-9])[ \t]+(?=[가-힣])")
_SPACE_BEFORE_PARTICLE = re.compile(r"(?<=[)\]}」』'\"’”])[ \t]+(?=[가-힣])")  # "( 영문 ) 으로" → "(영문)으로" (닫는 괄호·따옴표 뒤 조사)
_NUMBERED_HEADING = re.compile(r"^[0-9]{1,2}(?:[.\-][0-9]{1,2})*\.?[ \t]+\S")  # "2. 계정과 비밀번호", "2.1 비밀번호 만들기", "1-2 핵심 개념"
_SENTENCE_END = re.compile(r"[.!?…。:;,]$|[다요죠]\s*[.!?]?$")
HEADING_MAX_CHARS = 40


def _pdf_heading_lines(chunk: Chunk, lines: list[str]) -> set[int]:
    """PDF 조각에서 빼고 셀 제목 줄 번호: 조각 제목과 같은 줄, 그리고 번호로 시작하는 짧은 줄 중 문장으로 끝나지 않는 줄.
    번호 없는 짧은 줄은 표 칸·그림 글자일 수 있어(슬라이드 같은 PDF) 그대로 센다."""
    heading = (chunk.heading or "").strip()
    return {
        i for i, x in enumerate(lines)
        if x and (x == heading or (len(x) <= HEADING_MAX_CHARS and _NUMBERED_HEADING.match(x) and not _SENTENCE_END.search(x)))
    }


def clean_text(chunk: Chunk, *, quotes: bool = True) -> str:
    """띄어쓰기를 md 처럼 맞추고, PDF 조각이면 제목 줄을 뺀 글 (줄은 그대로). 추천 분량 셈과 목차의 "자료에서 고르기"가 같이 쓴다.
    quotes=False: 따옴표 안쪽·닫는 괄호와 따옴표 뒤 띄어쓰기는 그대로 둔다. 이 둘은 md 의 "'대외비' 이상"도 붙여 버려서
    (셈에는 몇 글자라 괜찮지만) 사람에게 보이는 글에는 쓰지 않는다."""
    lines = [x.strip() for x in chunk.text.split("\n")]
    drop = _pdf_heading_lines(chunk, lines) if "page" in chunk.loc else set()
    text = "\n".join(x for i, x in enumerate(lines) if i not in drop)
    rules = [(_SPACE_BEFORE, ""), (_SPACE_AFTER, ""), (_SPACE_NUMBER_UNIT, "")]
    if quotes:
        rules[2:2] = [(_SPACE_IN_QUOTES, r"\1\2\3")]
        rules.append((_SPACE_BEFORE_PARTICLE, ""))
    for pat, rep in rules:
        text = pat.sub(rep, text)
    return text


def counted_chars(chunk: Chunk) -> int:
    """추천 분량을 셀 때의 글자 수 (clean_text 의 길이)."""
    return len(clean_text(chunk))


def needed_points(sources: Sources) -> int:
    """글자 수로 어림한 필요한 핵심 내용 수 (제목으로 나뉘는 자료면 섹션 수 이상). 자료를 다 썼는지는 recommend 가 본다."""
    chars = sum(counted_chars(c) for c in sources.chunks.values())
    need = max(1, math.ceil(chars / TARGET_CHARS["body"]))
    groups = _heading_groups_with_items(sources)
    return need if groups is None else max(need, len(groups))


def passes(points: int, max_scenes: int, max_chars: int) -> bool:
    """핵심 내용 points 개짜리 목차가 진짜 실행의 상한(0 = 제한 없음)을 통과하는가 (영상 만들기 예상과 같은 근사)."""
    scenes = points + FIXED_SCENES
    return (max_scenes <= 0 or scenes <= max_scenes) and (max_chars <= 0 or scenes * TARGET_CHARS["body"] <= max_chars)


def estimated_points(sources: Sources) -> int:
    """업로드 때 쓰는 핵심 내용 수 어림 (제목 있는 자료는 10분 규칙 목차에서 더 늘지 않으면 그 개수까지만)."""
    need = needed_points(sources)
    if _heading_groups_with_items(sources) is not None and points_at(sources, MAX_MINUTES) <= points_at(sources, MAX_MINUTES - 1):
        need = min(need, points_at(sources, MAX_MINUTES))
    return need


def recommend(sources: Sources, max_scenes: int = 0, max_chars: int = 0) -> dict:
    """{"minutes": 추천 분량, "points": 핵심 내용 개수, "over": 다 못 담는가} (+ 어림한 개수가 더 많으면 담지 못한 만큼 over).
    sources 는 조각이 1개 이상. max_scenes·max_chars 가 0 이면(기본) 상한 없이 2~10분 전부를 본다."""
    need = estimated_points(sources)
    limit = 1
    while passes(limit + 1, max_scenes, max_chars) and limit < need:  # 상한을 통과하는 가장 많은 개수 (하나도 못 통과하면 1)
        limit += 1
    n = min(need, limit)
    rec = recommend_for_points(n)
    rec["over"] = rec["over"] or n < need
    return rec

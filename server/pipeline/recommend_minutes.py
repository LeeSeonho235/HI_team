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

from pipeline.length_fit import recommend_for_points
from pipeline.outline import FIXED_SCENES, MAX_MINUTES, Sources, _heading_groups_with_items, _heading_outline, budget, mock_outline
from pipeline.outline_to_scenes import TARGET_CHARS

TOPIC = "자료"  # 목차 제목에만 쓰인다 (개수 계산에는 영향 없음)


def points_at(sources: Sources, minutes: int) -> int:
    """웹 목차 규칙으로 minutes 분 목차를 만들면 들어가는 핵심 내용 개수."""
    b = budget(minutes)
    res = _heading_outline(TOPIC, None, b, sources)
    out = res[0] if res is not None else mock_outline(TOPIC, None, b, sources)
    return sum(len(s.points) for s in out.sections)


def needed_points(sources: Sources) -> int:
    """글자 수로 어림한 필요한 핵심 내용 수 (제목으로 나뉘는 자료면 섹션 수 이상). 자료를 다 썼는지는 recommend 가 본다."""
    chars = sum(len(c.text) for c in sources.chunks.values())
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

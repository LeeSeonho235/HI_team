"""자료를 넣었을 때 추천 분량 (웹 문서 흐름, 외부 호출 0회).

웹 목차 만들기(run_outline, llm=None, follow_headings=True)와 같은 규칙으로 2~10분 목차를 모두 만들어 보고,
자료에 필요한 핵심 내용 수(아래 글자 어림)를 처음 담는 가장 짧은 분량을 추천한다.
10분으로도 다 못 담으면(자료가 더 많으면) 10분을 추천하고 over=True.

진짜 실행의 씬 수·글자 상한(max_scenes, max_chars. 0 = 제한 없음)이 켜져 있으면 그 상한을 통과하는 분량 안에서만 추천한다
(씬 수는 핵심 내용 + 도입·정리 2개, 글자는 씬당 목표 180자로 근사: 영상 만들기 예상과 같은 셈법이다). 상한이 꺼져 있으면(0) 10분까지 추천한다.

다만 웹 목차는 섹션 안에서 문장·항목을 하나씩 핵심 내용 후보로 쓴다. 그래서 개수만 세면 짧은 문장이 많은 자료는
문장 수만큼 늘어 짧은 글도 길게 추천된다 (1,200자 PDF 가 10분, 같은 글에 제목을 붙인 MD 가 9분).
그래서 필요한 핵심 내용 수를 글자 수로 어림하고(장면 하나가 약 180자(TARGET_CHARS body)를 말하므로 ceil(글자 수 / 180)),
그 수까지만 센다.
- 제목으로 섹션을 나눌 수 있는 자료(마크다운): 필요 = max(글자 어림, 섹션 수) (섹션마다 한 장면은 있어야 한다).
  10분에서 목차가 더 늘지 않으면(자료를 다 썼으면) 그 개수를 넘지 않는다. 분량별 개수 = min(그 분량 목차의 개수, 필요).
- 나눌 수 없는 자료(PDF·TXT, 제목 없는 MD): 필요 = 글자 어림. 분량별 개수 = min(그 분량의 핵심 내용 칸, 필요).
필요한 개수에 처음 닿는 분량을 추천하고, 닿지 못하면(상한 안 가장 긴 분량으로도 모자라면) over.
상한 검사와 화면의 "핵심 내용 N개"는 그 분량으로 실제로 만들어질 목차의 개수로 한다.
"""

from __future__ import annotations

import math

from pipeline.outline import FIXED_SCENES, MAX_MINUTES, MIN_MINUTES, Sources, _heading_groups_with_items, _heading_outline, budget, mock_outline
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


def recommend(sources: Sources, max_scenes: int = 0, max_chars: int = 0) -> dict:
    """{"minutes": 추천 분량, "points": 그때 핵심 내용 개수, "over": 10분(상한이 있으면 상한 안의 가장 긴 분량)으로도 다 못 담는가}.
    sources 는 조각이 1개 이상. max_scenes·max_chars 가 0 이면(기본) 상한 없이 2~10분 전부를 본다."""
    span = range(MIN_MINUTES, MAX_MINUTES + 1)
    raw = {m: points_at(sources, m) for m in span}  # 그 분량으로 실제로 만들어질 목차의 핵심 내용 개수
    need = needed_points(sources)
    if _heading_groups_with_items(sources) is not None:  # 제목 있는 자료: 목차가 실제로 담는 만큼
        if raw[MAX_MINUTES] <= raw[MAX_MINUTES - 1]:  # 10분에서 더 늘지 않으면 자료를 다 쓴 것: 그보다 많이 요구하지 않는다
            need = min(need, raw[MAX_MINUTES])
        counts = {m: min(raw[m], need) for m in span}
    else:  # 제목 없는 자료: 분량의 칸만큼
        counts = {m: min(budget(m).points, need) for m in span}
    allowed = [m for m in span if passes(raw[m], max_scenes, max_chars)] or [MIN_MINUTES]  # 하나도 못 통과하면 가장 짧은 분량
    best = max(counts[m] for m in allowed)
    minutes = min(m for m in allowed if counts[m] == best)
    over = best < need
    points = raw[minutes]  # 화면에 보일 목차의 실제 개수와 맞춘다
    return {"minutes": minutes, "points": points, "over": over}

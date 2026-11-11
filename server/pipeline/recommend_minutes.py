"""자료를 넣었을 때 추천 분량 (웹 문서 흐름, 외부 호출 0회).

웹 목차 만들기(run_outline, llm=None, follow_headings=True)와 같은 규칙으로 2~10분 목차를 모두 만들어 보고,
핵심 내용 개수가 더 늘지 않는 가장 짧은 분량을 추천한다. 그 분량을 고르면 자료에서 뽑을 수 있는 핵심 내용이 다 들어간다.
10분에서도 계속 늘어나면(자료가 더 많으면) 10분을 추천하고 over=True.

진짜 실행의 씬 수·글자 상한(max_scenes, max_chars. 0 = 제한 없음)이 켜져 있으면 그 상한을 통과하는 분량 안에서만 추천한다
(씬 수는 핵심 내용 + 도입·정리 2개, 글자는 씬당 목표 180자로 근사: 영상 만들기 예상과 같은 셈법이다). 상한이 꺼져 있으면(0) 10분까지 추천한다.
"""

from __future__ import annotations

from pipeline.outline import FIXED_SCENES, MAX_MINUTES, MIN_MINUTES, Sources, _heading_outline, budget, mock_outline
from pipeline.outline_to_scenes import TARGET_CHARS

TOPIC = "자료"  # 목차 제목에만 쓰인다 (개수 계산에는 영향 없음)


def points_at(sources: Sources, minutes: int) -> int:
    """웹 목차 규칙으로 minutes 분 목차를 만들면 들어가는 핵심 내용 개수."""
    b = budget(minutes)
    res = _heading_outline(TOPIC, None, b, sources)
    out = res[0] if res is not None else mock_outline(TOPIC, None, b, sources)
    return sum(len(s.points) for s in out.sections)


def passes(points: int, max_scenes: int, max_chars: int) -> bool:
    """핵심 내용 points 개짜리 목차가 진짜 실행의 상한(0 = 제한 없음)을 통과하는가 (영상 만들기 예상과 같은 근사)."""
    scenes = points + FIXED_SCENES
    return (max_scenes <= 0 or scenes <= max_scenes) and (max_chars <= 0 or scenes * TARGET_CHARS["body"] <= max_chars)


def recommend(sources: Sources, max_scenes: int = 0, max_chars: int = 0) -> dict:
    """{"minutes": 추천 분량, "points": 그때 핵심 내용 개수, "over": 10분(상한이 있으면 상한 안의 가장 긴 분량)으로도 다 못 담는가}.
    sources 는 조각이 1개 이상. max_scenes·max_chars 가 0 이면(기본) 상한 없이 2~10분 전부를 본다."""
    counts = {m: points_at(sources, m) for m in range(MIN_MINUTES, MAX_MINUTES + 1)}
    allowed = [m for m, p in counts.items() if passes(p, max_scenes, max_chars)] or [MIN_MINUTES]  # 하나도 못 통과하면 가장 짧은 분량
    best = max(counts[m] for m in allowed)
    minutes = min(m for m in allowed if counts[m] == best)
    top = max(allowed)
    over = (minutes == top and top > MIN_MINUTES and counts[top] > counts[top - 1]) or best < max(counts.values())
    return {"minutes": minutes, "points": counts[minutes], "over": over}

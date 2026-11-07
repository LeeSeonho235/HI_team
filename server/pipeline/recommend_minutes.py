"""자료를 넣었을 때 추천 분량 (웹 문서 흐름, 외부 호출 0회).

웹 목차 만들기(run_outline, llm=None, follow_headings=True)와 같은 규칙으로 2~10분 목차를 모두 만들어 보고,
핵심 내용 개수가 더 늘지 않는 가장 짧은 분량을 추천한다. 그 분량을 고르면 자료에서 뽑을 수 있는 핵심 내용이 다 들어간다.
10분에서도 계속 늘어나면(자료가 더 많으면) 10분을 추천하고 over=True.
"""

from __future__ import annotations

from pipeline.outline import MAX_MINUTES, MIN_MINUTES, Sources, _heading_outline, budget, mock_outline

TOPIC = "자료"  # 목차 제목에만 쓰인다 (개수 계산에는 영향 없음)


def points_at(sources: Sources, minutes: int) -> int:
    """웹 목차 규칙으로 minutes 분 목차를 만들면 들어가는 핵심 내용 개수."""
    b = budget(minutes)
    res = _heading_outline(TOPIC, None, b, sources)
    out = res[0] if res is not None else mock_outline(TOPIC, None, b, sources)
    return sum(len(s.points) for s in out.sections)


def recommend(sources: Sources) -> dict:
    """{"minutes": 추천 분량, "points": 그때 핵심 내용 개수, "over": 10분으로도 다 못 담는가}. sources 는 조각이 1개 이상."""
    counts = {m: points_at(sources, m) for m in range(MIN_MINUTES, MAX_MINUTES + 1)}
    best = max(counts.values())
    minutes = min(m for m, p in counts.items() if p == best)
    over = minutes == MAX_MINUTES and counts[MAX_MINUTES] > counts[MAX_MINUTES - 1]
    return {"minutes": minutes, "points": counts[minutes], "over": over}

"""고른 분량 지키기 (문서 흐름 대본 단계 뒤): 대본 전체가 고른 분량의 110% 를 넘으면 넘친 장면만 줄여 다시 쓴다.

- 길이는 진짜 음성 기준으로 잰다 (마커 뺀 글자 x 0.135초 + 장면 여백 0.8초). mock 음성(0.18초/자)은 시험용이라 보지 않는다.
- 줄이는 대상: 장면별 분량 검사(±10%)를 "길이 경고"로 통과한, 목표보다 긴 장면만. 많이 넘친 장면부터 한 번씩만 다시 부른다.
- 다시 쓴 대본은 기존 검사(마커·문장 50자·±10%)를 모두 통과할 때만 바꿔 넣는다.
- 그래도 넘치면 음성을 만들기 전에 DeckError("too_long_for_minutes") 로 멈춘다 (다시 만들어야 하는 결과).
- llm=None(mock 대본)이면 다시 부를 수 없으니 재기만 하고 result.json 에 기록한다 (멈추지 않는다).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from media.cue_align import align_markers
from media.cues import CueMarkerError, parse_markers
from pipeline.deck_to_video import REAL_SEC_PER_CHAR, DeckError, _read_json, _write_json_atomic
from pipeline.outline import FIXED_SCENES, MAX_MINUTES, MIN_MINUTES
from pipeline.outline_to_scenes import TARGET_CHARS
from pipeline.scene import PADDING_SEC
from pipeline.script_gen import (
    ANY_ORDER_TEMPLATES,
    ScriptOut,
    build_prompts,
    cue_targets,
    neighbor_context,
    scene_markers,
    validate_script,
)
from providers.base import LLMProvider
from providers.llm.claude import LLMResponseError

OVER_RATIO = 1.10  # 고른 분량의 이 배수까지 허용


def cap_seconds(minutes: int) -> float:
    """고른 분량의 허용 한도 (초). fit_to_minutes 의 판정 한도와 같다."""
    return minutes * 60 * OVER_RATIO


def estimate_outline_seconds(n_points: int) -> float:
    """목차의 핵심 내용 수로 본 예상 길이 (초): 씬 = 핵심 내용 + 도입·정리, 씬마다 목표 글자 수. 외부 호출 없음.
    본문 씬을 가장 길게 보는 근사(핵심 내용마다 한 장면)다."""
    return (n_points + FIXED_SCENES) * (TARGET_CHARS["body"] * REAL_SEC_PER_CHAR + PADDING_SEC)


def recommended_minutes(n_points: int) -> int | None:
    """예상 길이가 한도 안에 드는 가장 짧은 분량(2~10분). 10분으로도 넘으면 None."""
    est = estimate_outline_seconds(n_points)
    return next((m for m in range(MIN_MINUTES, MAX_MINUTES + 1) if est <= cap_seconds(m)), None)


def max_points_at(minutes: int) -> int:
    """그 분량의 한도 안에 드는 가장 많은 핵심 내용 수 (0 이상)."""
    n = 0
    while estimate_outline_seconds(n + 1) <= cap_seconds(minutes):
        n += 1
    return n


def recommend_for_points(n_points: int) -> dict:
    """분량 추천의 유일한 계산 (업로드 화면과 목차 확인 화면이 같이 쓴다. 입력만 다르다):
    업로드 때는 글자 수로 어림한 핵심 내용 수, 목차 확인 때는 실제 항목 수.
    {"minutes": 한도 안에 드는 가장 짧은 분량, "points": 그때 담기는 핵심 내용 수, "over": 10분으로도 다 못 담는가}.
    넘치면 10분과 10분 한도의 개수를 돌려준다."""
    m = recommended_minutes(n_points)
    if m is None:
        return {"minutes": MAX_MINUTES, "points": max_points_at(MAX_MINUTES), "over": True}
    return {"minutes": m, "points": n_points, "over": False}


def scene_seconds(script: str) -> float:
    """진짜 음성 기준 장면 길이 (초). 마커 형식이 깨졌으면 마커째 글자 수로 센다."""
    try:
        chars = len(parse_markers(script).clean_text)
    except CueMarkerError:
        chars = len(script)
    return chars * REAL_SEC_PER_CHAR + PADDING_SEC


def _over_violations(scene: dict, script: str) -> list:
    """목표보다 길어 분량 검사에 걸리는 장면이면 그 위반 목록, 아니면 []."""
    vs = validate_script(script, scene["target_chars"], len(scene_markers(scene)), scene.get("template") in ANY_ORDER_TEMPLATES)
    over = [v for v in vs if v.kind == "length_out_of_range" and v.detail.get("direction") == "over"]
    return vs if over else []


def _shorten(llm: LLMProvider, scenes_in: list[dict], i: int, previous: str) -> str | None:
    """장면 i 를 줄여 달라고 한 번 부른다. 검사를 모두 통과한 대본(마커 위치 맞춤 뒤)이나 None."""
    scene = {**scenes_in[i]}
    scene.setdefault("context", neighbor_context(scenes_in, i))
    violations = _over_violations(scene, previous)
    if not violations:
        return None
    system, user = build_prompts(scene, violations, previous)
    try:
        script = llm.generate_json(system, user, ScriptOut).script
    except LLMResponseError:
        return None
    if validate_script(script, scene["target_chars"], len(scene_markers(scene)), scene.get("template") in ANY_ORDER_TEMPLATES):
        return None
    by_id = dict(zip(scene_markers(scene), cue_targets(scene), strict=True))
    order = [m.id for m in parse_markers(script).markers]
    targets = [by_id[mid] for mid in order] if set(order) == set(by_id) else cue_targets(scene)
    return align_markers(script, targets)[0]


def fit_to_minutes(
    script_dir: Path,
    scenes_in: list[dict],
    minutes: int,
    llm: LLMProvider | None,
    say: Callable[[str], None] = print,
) -> dict:
    """script_dir 의 scenes.json·result.json 을 (필요하면) 고치고 result.json 의 length_fit 에 기록한다. 기록한 dict 를 돌려준다."""
    out = _read_json(script_dir / "scenes.json")
    result = _read_json(script_dir / "result.json")
    scenes_out = out["scenes"]
    cap = cap_seconds(minutes)
    secs = [scene_seconds(sc["script"]) for sc in scenes_out]
    before = sum(secs)
    rewritten: list[int] = []

    if before > cap and llm is not None:
        target_secs = [sc["target_chars"] * REAL_SEC_PER_CHAR + PADDING_SEC for sc in scenes_in]
        order = sorted(range(len(scenes_out)), key=lambda k: secs[k] - target_secs[k], reverse=True)
        say(f"⚠ 대본 예상 {before / 60:.1f}분이 고른 분량 {minutes}분의 {OVER_RATIO:.0%}({cap / 60:.1f}분)를 넘어 긴 장면을 줄여 다시 씁니다")
        for i in order:
            if sum(secs) <= cap or secs[i] <= target_secs[i]:
                break
            new = _shorten(llm, scenes_in, i, scenes_out[i]["script"])
            if new is None:
                say(f"  씬 {i}: 줄인 대본이 검사를 통과하지 못해 그대로 둡니다")
                continue
            scenes_out[i]["script"] = new
            secs[i] = scene_seconds(new)
            rewritten.append(i)
            row = result["scenes"][i]
            row["clean_chars"] = len(parse_markers(new).clean_text)
            row["llm_calls"] = row.get("llm_calls", 0) + 1
            row.pop("length_warnings", None)
            row["length_rewrite"] = True
            if i in result.get("length_warning_scenes", []):
                result["length_warning_scenes"].remove(i)
            say(f"  씬 {i}: {row['clean_chars']}자로 줄임")

    after = sum(secs)
    info = {"minutes": minutes, "cap_seconds": round(cap, 1), "estimated_seconds_before": round(before, 1),
            "estimated_seconds": round(after, 1), "rewritten_scenes": rewritten, "over": after > cap}  # fmt: skip
    result["length_fit"] = info
    if rewritten:
        _write_json_atomic(script_dir / "scenes.json", out)
    _write_json_atomic(script_dir / "result.json", result)
    if after > cap and llm is not None:
        raise DeckError(
            "too_long_for_minutes",
            f"대본 예상 {after / 60:.1f}분이 고른 분량 {minutes}분의 {OVER_RATIO:.0%}({cap / 60:.1f}분)를 넘어 음성을 만들지 않았습니다",
        )
    return info

"""고른 분량 지키기 (문서 흐름 대본 단계 뒤): 대본 전체가 고른 분량의 110% 를 넘으면 넘친 장면만 줄여 다시 쓴다.

- 길이는 진짜 음성 기준으로 잰다 (마커 뺀 글자 x 0.135초 + 장면 여백 0.8초). mock 음성(0.18초/자)은 시험용이라 보지 않는다.
- 줄이는 대상: 장면별 분량 검사(±10%)를 "길이 경고"로 통과한, 목표보다 긴 장면만. 많이 넘친 장면부터 한 번씩만 다시 부른다.
- 다시 쓴 대본은 기존 검사(마커·문장 50자·±10%)를 모두 통과할 때만 바꿔 넣는다.
- 그래도 넘치면 음성을 만들기 전에 DeckError("too_long_for_minutes") 로 멈춘다 (다시 만들어야 하는 결과).
- llm=None(mock 대본)이면 다시 부를 수 없으니 재기만 하고 result.json 에 기록한다 (멈추지 않는다).
"""

from __future__ import annotations

import json
import re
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
ERRORS_NAME = "length_fit_errors.json"  # 줄여 쓰기가 버려진 이유 (작업 폴더 2_script/)
RAW_KEEP_CHARS = 4000  # 이유와 함께 남기는 응답 원문 앞부분 글자 수
_SECRET = re.compile(
    r"sk-[A-Za-z0-9_\-]{8,}|Bearer\s+\S+|(?i:(?:api[_-]?key|token|secret|password|authorization)\s*[\"':=]+\s*)\S+|[A-Za-z0-9_\-]{32,}"
)  # 키 형태(sk-…), Bearer 토큰, 키=값 꼴, 공백 없이 긴 토큰 모양


def mask(text: str) -> str:
    """응답 원문에 키·토큰 모양이 섞였을 수 있어 가린 뒤 앞 RAW_KEEP_CHARS 자만 남긴다."""
    return _SECRET.sub("***", text)[:RAW_KEEP_CHARS]


TARGET_FIT_RATIO = 0.92  # 장면 목표 글자 합이 한도를 넘을 때 줄여 맞추는 비율 (한도의 92%): 대본이 목표보다 조금 길어도 한도 안에 든다
# 줄일 때 장면 종류별 하한 (목표가 이보다 작은 장면은 키우지 않고 그대로). 최소 문장 수(도입 1+항목, 정리 2+항목)와 문장당 15자 이상을 지킬 수 있는 값
MIN_TARGET_CHARS = {"intro": 80, "body": 110, "outro": 130}


def fit_targets(roles: list[str], targets: list[int], minutes: int | None) -> tuple[list[int], dict | None]:
    """장면 목표 글자(targets)의 예상 길이 합이 고른 분량의 한도(cap_seconds)를 넘으면, 한도의 TARGET_FIT_RATIO 이내가 되게 비율대로 줄인다.
    한도 안이면 그대로(같은 값)다. 장면마다 하한(MIN_TARGET_CHARS, 원래 목표가 더 작으면 그 값)을 두고, 하한에 걸린 장면은 고정한 채 나머지를 다시 줄인다.
    돌려주는 것: (새 목표 목록, 줄였으면 {"minutes","scale","before_seconds","after_seconds","cap_seconds"} 아니면 None). 외부 호출 없음."""
    if not minutes or not targets:
        return list(targets), None
    n = len(targets)
    seconds = lambda chars: chars * REAL_SEC_PER_CHAR + n * PADDING_SEC  # noqa: E731 (n 장면 전체: 글자 합 -> 초)
    cap = cap_seconds(minutes)
    before = seconds(sum(targets))
    if before <= cap:
        return list(targets), None
    allowed = (cap * TARGET_FIT_RATIO - n * PADDING_SEC) / REAL_SEC_PER_CHAR  # 목표 글자 합의 허용치
    floors = [min(MIN_TARGET_CHARS.get(r, MIN_TARGET_CHARS["body"]), t) for r, t in zip(roles, targets, strict=True)]
    new = list(targets)
    fixed: set[int] = set()
    while True:
        free = [i for i in range(n) if i not in fixed]
        base = sum(targets[i] for i in free)
        budget = allowed - sum(new[i] for i in fixed)
        if not free or base <= 0 or budget <= 0:
            for i in free:
                new[i] = floors[i]
            break
        k = budget / base
        low = [i for i in free if int(targets[i] * k) < floors[i]]
        if not low:
            for i in free:
                new[i] = int(targets[i] * k)
            break
        for i in low:
            new[i] = floors[i]
            fixed.add(i)
    info = {"minutes": minutes, "scale": round(sum(new) / sum(targets), 3), "before_seconds": round(before, 1),
            "after_seconds": round(seconds(sum(new)), 1), "cap_seconds": round(cap, 1)}  # fmt: skip
    return new, info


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


def _shorten(llm: LLMProvider, scenes_in: list[dict], i: int, previous: str) -> tuple[str | None, dict | None]:
    """장면 i 를 줄여 달라고 한 번 부른다. (검사를 모두 통과한 대본(마커 위치 맞춤 뒤) 또는 None, 버려진 이유 또는 None).
    이유: {"reason": "response_format"|"validation", ...}. 줄일 이유가 없어 부르지 않았으면 (None, None)."""
    scene = {**scenes_in[i]}
    scene.setdefault("context", neighbor_context(scenes_in, i))
    violations = _over_violations(scene, previous)
    if not violations:
        return None, None
    system, user = build_prompts(scene, violations, previous)
    try:
        script = llm.generate_json(system, user, ScriptOut).script
    except LLMResponseError as e:
        return None, {"reason": "response_format", "detail": e.detail or "invalid", "raw": mask(getattr(e, "raw", None) or "")}
    found = validate_script(script, scene["target_chars"], len(scene_markers(scene)), scene.get("template") in ANY_ORDER_TEMPLATES)
    if found:
        return None, {"reason": "validation", "kinds": sorted({v.kind for v in found}), "violations": [v.as_dict() for v in found], "raw": mask(script)}
    by_id = dict(zip(scene_markers(scene), cue_targets(scene), strict=True))
    order = [m.id for m in parse_markers(script).markers]
    targets = [by_id[mid] for mid in order] if set(order) == set(by_id) else cue_targets(scene)
    return align_markers(script, targets)[0], None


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
    errors: list[dict] = []

    if before > cap and llm is not None:
        target_secs = [sc["target_chars"] * REAL_SEC_PER_CHAR + PADDING_SEC for sc in scenes_in]
        order = sorted(range(len(scenes_out)), key=lambda k: secs[k] - target_secs[k], reverse=True)
        say(f"⚠ 대본 예상 {before / 60:.1f}분이 고른 분량 {minutes}분의 {OVER_RATIO:.0%}({cap / 60:.1f}분)를 넘어 긴 장면을 줄여 다시 씁니다")
        for i in order:
            if sum(secs) <= cap or secs[i] <= target_secs[i]:
                break
            new, why = _shorten(llm, scenes_in, i, scenes_out[i]["script"])
            if new is None:
                if why is not None:
                    errors.append({"scene": i, "target_chars": scenes_in[i]["target_chars"], **why})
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
    if errors:  # 버려진 줄여 쓰기의 이유 (없으면 파일을 만들지 않고, 이전 시도의 파일이 남아 있으면 지운다)
        _write_json_atomic(script_dir / ERRORS_NAME, {"minutes": minutes, "attempts": errors})
    else:
        (script_dir / ERRORS_NAME).unlink(missing_ok=True)
    if rewritten:
        _write_json_atomic(script_dir / "scenes.json", out)
    _write_json_atomic(script_dir / "result.json", result)
    if after > cap and llm is not None:
        raise DeckError(
            "too_long_for_minutes",
            f"대본 예상 {after / 60:.1f}분이 고른 분량 {minutes}분의 {OVER_RATIO:.0%}({cap / 60:.1f}분)를 넘어 음성을 만들지 않았습니다",
        )
    return info

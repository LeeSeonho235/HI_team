"""장면 목표 글자 맞추기(length_fit.fit_targets)와 줄여 쓰기 실패 이유 기록(length_fit_errors.json). 외부 호출 없음."""

import json

import pytest
from test_length_fit import GOOD, LONG, FakeLLM, SCENE, read, setup, small_cap  # noqa: F401
from test_outline_to_scenes import make_outline, sources_path, write_outline  # noqa: F401

from pipeline import length_fit as lf
from pipeline import outline_to_scenes as ots
from pipeline.deck_to_video import REAL_SEC_PER_CHAR
from pipeline.outline import content_sha256
from pipeline.scene import PADDING_SEC
from pipeline.script_gen import length_range, sentence_plan, validate_script
from providers.llm.claude import LLMResponseError


def sections(*counts: int):
    """섹션마다 핵심 내용 수 counts. 근거 조각 없이 글만 (mock 장면은 글을 그대로 쓴다)."""
    return [(f"섹션 {si}", [(f"{si}번 섹션의 {pi}번째 핵심 내용입니다.", []) for pi in range(1, n + 1)]) for si, n in enumerate(counts, 1)]


def build(tmp_path, minutes: int, *counts: int, real: bool = True):
    """mock 장면 칸(build_mock)으로 finalize 한다. real=True 면 진짜 실행처럼 목표 줄이기를 켠다 (make_scenes 가 llm 이 있을 때 하는 것)."""
    outline = make_outline(None, approve=False, sections=sections(*counts))
    outline["minutes"] = minutes
    outline["review"] = {"status": "approved", "content_sha256": content_sha256(outline), "by": "테스트"}
    ctx = ots.load_context(write_outline(tmp_path, outline), None)
    fit: dict | None = {} if real else None
    scenes, _, _ = ots.finalize(ctx, ots.build_mock(ctx), fit)
    return ctx, scenes, ({"target_fit": fit} if fit else {})


def seconds(scenes) -> float:
    return sum(s["target_chars"] * REAL_SEC_PER_CHAR + PADDING_SEC for s in scenes)


def test_four_points_two_minutes_targets_fit_within_92_percent(tmp_path):
    ctx, scenes, plan = build(tmp_path, 2, 2, 2)  # 항목 4개 -> 장면 6개: 목표 합 1,000자 = 139.8초 > 한도 132초
    cap = lf.cap_seconds(2)
    assert len(scenes) == 6 and seconds(scenes) <= cap * lf.TARGET_FIT_RATIO + 1e-6 and seconds(scenes) < cap
    assert plan["target_fit"]["before_seconds"] == pytest.approx(139.8) and plan["target_fit"]["after_seconds"] == pytest.approx(seconds(scenes), abs=0.1)
    roles = [s["role"] for s in scenes]
    assert roles[0] == "intro" and roles[-1] == "outro"
    assert scenes[0]["target_chars"] >= lf.MIN_TARGET_CHARS["intro"] and scenes[-1]["target_chars"] >= lf.MIN_TARGET_CHARS["outro"]
    assert all(s["target_chars"] >= lf.MIN_TARGET_CHARS["body"] for s in scenes if s["role"] == "body")


def test_three_points_two_minutes_is_unchanged(tmp_path):
    ctx, scenes, plan = build(tmp_path, 2, 2, 1)  # 항목 3개 -> 장면 5개: 목표 합 900자 = 125.5초 <= 132초
    assert len(scenes) == 5 and seconds(scenes) <= lf.cap_seconds(2) and "target_fit" not in plan
    assert [s["target_chars"] for s in scenes] == [100, 180, 180, 180, 180]


def test_four_points_three_minutes_is_unchanged(tmp_path):
    ctx, scenes, plan = build(tmp_path, 3, 2, 2)
    assert len(scenes) == 6 and "target_fit" not in plan and [s["target_chars"] for s in scenes] == [100, 180, 180, 180, 180, 180]
    assert seconds(scenes) <= lf.cap_seconds(3)


def test_eight_points_five_minutes_is_unchanged(tmp_path):
    ctx, scenes, plan = build(tmp_path, 5, 3, 3, 2)
    assert len(scenes) == 10 and "target_fit" not in plan and seconds(scenes) <= lf.cap_seconds(5)
    assert [s["target_chars"] for s in scenes[1:-1]] == [180] * 8 and scenes[0]["target_chars"] == ots.INTRO_TARGET_CHARS[3] and scenes[-1]["target_chars"] == 180


@pytest.mark.parametrize("minutes,counts", [(3, (2, 2)), (3, (3, 2)), (4, (4, 4)), (5, (3, 3, 2)), (7, (4, 4, 4))])
def test_minutes_three_and_up_within_cap_never_change(tmp_path, minutes, counts):
    ctx, scenes, plan = build(tmp_path, minutes, *counts)
    if seconds(scenes) <= lf.cap_seconds(minutes):
        assert "target_fit" not in plan


def test_scaled_targets_keep_tolerance_check_and_sentence_plan_working(tmp_path):
    ctx, scenes, _ = build(tmp_path, 2, 2, 2)
    for sc in scenes:
        t = sc["target_chars"]
        lo, hi = length_range(t)
        ok = "가" * round(t)
        assert not [v for v in validate_script(ok, t, 0) if v.kind == "length_out_of_range"]  # 목표 글자 수는 통과
        assert [v for v in validate_script("가" * int(hi + 5), t, 0) if v.kind == "length_out_of_range"]  # 범위 위는 그대로 걸린다
        assert [v for v in validate_script("가" * int(lo - 5), t, 0) if v.kind == "length_out_of_range"]
        assert not sentence_plan(sc["role"], t, 2).too_small  # 문장당 15자 아래로 내려가지 않는다


def test_floors_hold_and_never_raise_a_smaller_target():
    new, info = lf.fit_targets(["intro", "body", "body", "outro"], [70, 180, 180, 180], 1)  # 1분 한도 66초: 하한 때문에 다 못 줄여도 하한 아래로 안 간다
    assert new[0] == 70 and new[1] >= lf.MIN_TARGET_CHARS["body"] and new[3] >= lf.MIN_TARGET_CHARS["outro"] and info is not None
    same, none = lf.fit_targets(["intro", "body"], [100, 180], 2)
    assert same == [100, 180] and none is None
    assert lf.fit_targets(["body"], [180], None) == ([180], None)  # 분량을 모르면 그대로


# ---------------------------------------------------------------- 줄여 쓰기 실패 이유 기록


class RaisingLLM:
    def __init__(self, detail="schema: script=missing", raw="앞부분 sk-ant-ABCDEF123456 뒤"):
        self.detail, self.raw, self.calls = detail, raw, 0

    def generate_json(self, system, prompt, schema, images=None):
        self.calls += 1
        e = LLMResponseError("형식 오류")
        e.detail, e.raw = self.detail, self.raw
        raise e


def test_errors_file_records_validation_reason_with_numbers_only(tmp_path, small_cap):
    d, scenes_in = setup(tmp_path, [LONG])
    with pytest.raises(Exception):
        lf.fit_to_minutes(d, scenes_in, 1, FakeLLM(LONG), say=lambda s: None)  # 다시 써도 길다: 검사 불합격
    rec = read(d, lf.ERRORS_NAME)
    a = rec["attempts"][0]
    assert rec["minutes"] == 1 and a["scene"] == 0 and a["reason"] == "validation" and "length_out_of_range" in a["kinds"]
    assert a["violations"][0]["direction"] == "over" and a["raw"] == lf.mask(LONG)


def test_errors_file_records_response_format_with_masked_raw(tmp_path, small_cap):
    d, scenes_in = setup(tmp_path, [LONG])
    with pytest.raises(Exception):
        lf.fit_to_minutes(d, scenes_in, 1, RaisingLLM(raw="Bearer abcdefghijklmnop api_key=SECRETVALUE " + "가" * 5000), say=lambda s: None)
    a = read(d, lf.ERRORS_NAME)["attempts"][0]
    assert a["reason"] == "response_format" and a["detail"] == "schema: script=missing"
    assert len(a["raw"]) <= 4000 and "abcdefghijklmnop" not in a["raw"] and "SECRETVALUE" not in a["raw"]
    text = (d / lf.ERRORS_NAME).read_text(encoding="utf-8")
    assert "sk-ant" not in text


def test_mask_hides_keys_and_tokens_and_cuts_to_4000():
    out = lf.mask("a sk-ant-api03-ABCDEFGH12345678 b token=abc123 c " + "Z" * 50 + " " + "가" * 5000)
    assert "ABCDEFGH" not in out and "abc123" not in out and "ZZZZZ" not in out and len(out) == 4000


def test_no_errors_file_when_rewrite_succeeds_and_stale_file_is_removed(tmp_path, small_cap):
    d, scenes_in = setup(tmp_path, [LONG])
    (d / lf.ERRORS_NAME).write_text("{}", encoding="utf-8")  # 이전 시도가 남긴 파일
    lf.fit_to_minutes(d, scenes_in, 1, FakeLLM(GOOD), say=lambda s: None)
    assert not (d / lf.ERRORS_NAME).exists()


def test_no_file_without_attempt(tmp_path, small_cap):
    d, scenes_in = setup(tmp_path, [GOOD])
    lf.fit_to_minutes(d, scenes_in, 1, FakeLLM(), say=lambda s: None)
    assert not (d / lf.ERRORS_NAME).exists()


def test_mock_run_never_scales_targets(tmp_path):
    """mock 대본은 문장이 고정이라 목표를 줄이면 ±10% 검사에 걸린다: make_scenes(llm=None) 의 목표는 예전 그대로."""
    outline = make_outline(None, approve=False, sections=sections(2, 2))
    outline["minutes"] = 2
    outline["review"] = {"status": "approved", "content_sha256": content_sha256(outline), "by": "테스트"}
    ctx = ots.load_context(write_outline(tmp_path, outline), None)
    scenes, plan = ots.make_scenes(ctx, None)
    assert "target_fit" not in plan and [s["target_chars"] for s in scenes] == [100, 180, 180, 180, 180, 180]


def test_real_make_scenes_records_target_fit_in_plan(tmp_path):
    from test_outline_to_scenes import FakeLLM as ScenesFake  # noqa: F401  (진짜 실행 경로: make_scenes 에 llm 이 있으면 켜진다)

    outline = make_outline(None, approve=False, sections=sections(2, 2))
    outline["minutes"] = 2
    outline["review"] = {"status": "approved", "content_sha256": content_sha256(outline), "by": "테스트"}
    ctx = ots.load_context(write_outline(tmp_path, outline), None)

    class Mock:  # 규칙 장면만 쓰게 응답을 비운다 (모든 칸이 rule_fill)
        def generate_json(self, system, prompt, schema, images=None):
            return schema.model_validate({"scenes": [{"role": "intro", "points": [], "template": "explain_lines", "title": "t", "bullets": ["가"]}]})

    scenes, plan = ots.make_scenes(ctx, Mock(), "claude-haiku-5-5")
    assert plan["target_fit"]["minutes"] == 2 and seconds(scenes) <= lf.cap_seconds(2) * lf.TARGET_FIT_RATIO + 1e-6

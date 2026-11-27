"""2단계: 분량 안내 한 줄 통일(length_guidance), 지어내지 않기, 장면 연결 강화, 말하기 규칙, 프롬프트 상한. 실제 호출 없음."""

import json

import pytest

from core.config import REPO_ROOT, Settings
from pipeline import script_gen as sg

GOOD = "{{e1}}랜선부터 볼게요. 이어서 {{e2}}공유기를 볼게요. 마지막은 {{e3}}규칙이에요. 천천히 하나씩 짚어 볼게요. 여기까지 잘 따라오셨어요."
LONG = GOOD + " " + "가" * 46 + "."


def scene(**kw):
    raw = {"section": "S", "title": "제목", "bullets": ["하나", "둘", "셋"], "source_text": "원문 설명입니다.",
           "role": "body", "target_chars": 70, **kw}  # fmt: skip
    return sg.validate_slides({"scenes": [raw]})[0]


def retry_items(sc, script):
    vs = sg.soft_violations(script, sc["role"], sc["target_chars"], len(sg.scene_markers(sc))) + sg.validate_script(
        script, sc["target_chars"], len(sg.scene_markers(sc))
    )
    user = sg.build_prompts(sc, vs, script)[1]
    return [ln for ln in user.splitlines() if ln.startswith("- ")]


# ---- 분량 안내 ----------------------------------------------------------------


def test_prompt_sentence_cap_is_below_check_limit_and_above_every_average():
    assert sg.PROMPT_SENTENCE_CHARS < sg.MAX_SENTENCE_CHARS == 50  # 검사 상한은 그대로 50자
    for role in sg.ROLES:
        for target in range(30, 700, 7):
            for n in range(5):
                assert sg.sentence_plan(role, target, n).avg_chars <= sg.PROMPT_SENTENCE_CHARS


def test_sentence_of_46_to_50_chars_still_passes_the_check():
    s = "{{e1}}" + "가" * 49 + "."  # 50자 문장
    assert sg.validate_script(s, 50, 1) == []


def test_over_length_retry_is_one_line_with_numbers_and_how_to_cut():
    items = retry_items(scene(), LONG)
    assert len(items) == 1  # 문장 수·글자 수·짧은 문장 안내가 한 줄로 합쳐졌다
    line = items[0]
    assert line.startswith("- 분량을 다시 맞추세요. 정확히 3문장, 문장당 약 23자, 어떤 문장도 45자 이하로 씁니다.")
    assert "직전 대본은 6문장" in line and "목표는 70자(63~77자)" in line and "줄일 때는 원문에서 덜 중요한 설명을 빼세요" in line
    assert "짧습니다" not in line


def test_under_length_retry_says_paraphrase_source_not_add():
    line = retry_items(scene(target_chars=140), GOOD)[0]
    assert "늘릴 때는 새 내용을 더하지 말고 원문을 다른 말로 한 번 더 풀어 말하세요" in line


def test_too_long_sentence_only_names_position_and_keeps_count():
    script = "{{e1}}" + "가" * 54 + ". 이어서 {{e2}}둘을 볼게요. 마지막은 {{e3}}셋이에요."
    sc = scene(target_chars=len(sg.parse_markers(script).clean_text))
    line = retry_items(sc, script)[0]
    assert "1번째 문장이 50자를 넘었습니다" in line and "문장 수를 바꾸지 말고 짧게 줄이세요" in line


def test_other_violations_follow_the_length_line():
    sc = scene()
    bad = LONG.replace("{{e3}}", "")
    items = retry_items(sc, bad)
    assert items[0].startswith("- 분량을 다시 맞추세요.") and any("{{e3}}(셋)이 빠졌습니다" in x for x in items[1:])


def test_no_length_line_without_length_violations():
    sc = scene()
    assert sg.length_guidance(sc, [sg.Violation("marker_order")], GOOD) is None


# ---- 지어내지 않기, 말하기, 장면 연결 -------------------------------------------


@pytest.mark.parametrize("role", sg.ROLES)
def test_rules_for_grounding_and_speech_are_in_every_role(role):
    system, _ = sg.build_prompts(scene(role=role))
    assert '원문에 없는 평가, 효과, 원인과 결과("그래서"), 순위("가장")도 덧붙이지 않습니다' in system
    assert "분량이 남으면 새 내용 대신 원문을 다른 말로 한 번 더 풀어 말합니다" in system
    assert "원문이 비어 있는 항목은 말하지 않고 넘어갑니다" in system and "정해지지 않았다" not in system
    assert "두 문장을 쉼표로 잇지 않고" in system and "같은 말끝" in system and '"STEP 02" 같은 표기는 번호로 세지 말고 그 단계의 이름으로 바꿔 말합니다' in system
    # 1·3단계 규칙은 그대로
    assert "역할별 말투를 씬 안에서 섞지 않고" in system and '"먼저", "이어서", "마지막으로"로만' in system


def test_flow_rule_forbids_previewing_next_scene_only_when_linked():
    linked = {**scene(), "context": {"prev_title": "앞", "next_title": "뒤"}}
    system, _ = sg.build_prompts(linked)
    assert "무엇을 다룰지 예고하지 않고, 마지막 문장은 이 씬의 내용으로 끝냅니다" in system
    assert "앞 장면과 제목이 같으면 주제를 처음처럼 다시 소개하지 않습니다" in system
    assert "예고하지 않고" not in sg.build_prompts(scene())[0]


def test_marker_word_rule_is_indented_under_rule_4():
    system, _ = sg.build_prompts(scene())
    assert "\n   - 마커를 낱말 자리에 놓고" in system


# ---- 프롬프트 상한 --------------------------------------------------------------


def test_longest_prompt_fits_the_input_limit():
    """원문 1200자 + 재요청(직전 대본 300자) + 앞뒤 장면(제목 40자, 섹션 30자), 샘플의 모든 템플릿과 도입·정리 지시."""
    limit = Settings.model_fields["llm_max_input_chars"].default
    src = ("가나다라마 바사아자차. " * 200)[:1200]
    ctx = {"prev_title": "가" * 40, "prev_section": "나" * 30, "next_title": "다" * 40, "next_section": "라" * 30}
    raws = []
    for name in ("explainer_example", "templates_example", "slides_example"):
        raws += json.loads((REPO_ROOT / "samples" / f"{name}.json").read_text(encoding="utf-8"))["scenes"]
    raws += [{**r, "guide": g, "role": role} for r in raws[:2] for g, role in (("preview", "intro"), ("recap", "outro"))]
    longest = 0
    for raw in raws:
        try:
            sc = sg.validate_slides({"scenes": [raw]})[0]
        except sg.ScriptInputError:
            continue
        sc = {**sc, "source_text": src, "context": ctx}
        prev = "가" * 300
        vs = sg.validate_script(prev, sc["target_chars"], len(sg.scene_markers(sc)))
        longest = max(longest, sum(map(len, sg.build_prompts(sc, vs, prev))))
    assert longest < limit

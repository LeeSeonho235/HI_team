"""목차 지시문(prompts/outline.md)의 "핵심 내용 하나에는 사실 하나" 규칙.

규칙은 구역 표시(<!-- 이름 -->)가 없는 user 구역 안, 규칙 2 바로 뒤에 들어 있어야 LLM 요청에 실린다
(구역 밖 맨 끝에 붙이면 코드가 쓰지 않는다). 기존 문구는 그대로여야 한다.
"""

import re

from pipeline import outline as ol
from pipeline.outline import build_prompts, budget, load_sources

RULE_2 = "2. 핵심 내용(text)은 한 문장, {{POINT_MAX_CHARS}}자 이하로 씁니다. 다음 단계에서 화면 문장(한 줄 약 30자, 최대 2줄)으로 씁니다."
RULE_3 = "3. 학습 목표(objectives)는 2~4개"
BLOCK_HEADS = ("- 사실 하나:", "- 주어(도구, 회사, 개념)가 다른 사실은", "- 조건(", "- 나쁜 예:", "- 좋은 예:",
               "- 같은 대상의 전/후, 허용/금지처럼 짝으로 비교하는 내용은 한 핵심 내용에 함께 둡니다.")
EXPECTED_SECTIONS = {
    "system", "user", "grounding:sources", "grounding:none", "sources:list", "retry", "violation:invalid_json",
    "violation:unknown_source_id", "violation:point_no_source", "violation:point_ungrounded", "violation:budget_points",
    "violation:budget_sections", "violation:budget_per_section", "violation:title_too_long",
}  # fmt: skip


def _lines() -> list[str]:
    return ol.PROMPT_PATH.read_text(encoding="utf-8").splitlines()


def test_existing_rules_keep_their_text_and_order():
    lines = [ln.strip() for ln in _lines()]
    i2 = lines.index(RULE_2)
    assert lines[i2 + 1 + len(BLOCK_HEADS)].startswith(RULE_3)  # 규칙 2 와 3 사이에 새 줄만 들어 있다
    assert "{{GROUNDING_RULES}}" in lines[i2:]


def test_new_block_sits_right_after_rule_2_in_user_section():
    lines = [ln.strip() for ln in _lines()]
    i2 = lines.index(RULE_2)
    block = lines[i2 + 1 : i2 + 1 + len(BLOCK_HEADS)]
    assert all(b.startswith(h) for b, h in zip(block, BLOCK_HEADS, strict=True))
    assert len(block) <= 10
    markers = [i for i, ln in enumerate(lines) if re.fullmatch(r"<!-- (\S+) -->", ln)]
    user_at = lines.index("<!-- user -->")
    next_marker = min(i for i in markers if i > user_at)
    assert user_at < i2 < next_marker  # 새 구역 표시 없이 user 구역 안


def test_sections_are_unchanged():
    assert set(ol.load_prompt_sections()) == EXPECTED_SECTIONS


def test_rule_reaches_the_request_with_and_without_sources():
    _, user = build_prompts("보안 수칙", None, budget(3), load_sources(None))
    assert "핵심 내용 하나에는 사실 하나만 씁니다" in user
    assert "주어(도구, 회사, 개념)가 다른 사실은 핵심 내용을 나눕니다" in user
    assert "짝으로 비교하는 내용은 한 핵심 내용에 함께 둡니다" in user
    assert user.index("사실 하나만") < user.index("3. 학습 목표")


def test_rule_does_not_change_the_length_rule():
    _, user = build_prompts("보안 수칙", None, budget(3), load_sources(None))
    assert f"한 문장, {ol.POINT_MAX_CHARS}자 이하로 씁니다" in user

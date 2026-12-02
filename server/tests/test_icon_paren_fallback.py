"""규칙 아이콘: 머리에 후보가 없으면 괄호 덧붙임을 지우고 머리를 다시 찾는다 (머리가 회사 이름이라 아이콘이 비던 항목)."""

import pytest

from media import icon_pick


@pytest.mark.parametrize(("text", "icon"), [
    ("모래시계소프트(가상) 정보 보안 수칙", "shield-check"),  # 머리 "모래시계소프트" 에 후보 없음 -> "모래시계소프트 정보 보안 수칙"
    ("모래시계소프트（가상） 정보 보안 수칙", "shield-check"),  # 전각 괄호
])  # fmt: skip
def test_paren_note_is_dropped_when_head_has_no_candidate(text, icon):
    assert icon_pick.rule_icon(text) == icon


@pytest.mark.parametrize(("text", "icon"), [
    ("문서와 출력물", "file-text"),  # 머리에서 찾던 항목은 그대로
    ("서버(server)", "server"),  # 머리에 후보가 있으면 괄호를 지우지 않는다
    ("공개 금지 — 코드·문서에 붙여 넣지 않기", None),  # 괄호가 없으면 다시 찾지 않는다 (대시 뒤 설명은 보지 않음)
    ("공개 금지(사내): 코드·문서에 붙여 넣지 않기", None),  # 괄호를 지워도 콜론 뒤 설명은 보지 않는다
    ("모래시계소프트(가상)", None),  # 괄호를 지워도 후보가 없으면 없음
    ("이 수칙은 모래시계소프트(가상)의 임직원, 계약직, 파견 인력이 회사 정보와 고객 정보를 다룰 때 지켜야", None),  # 괄호 뒤 조사: 지우지 않는다 (building 오탐 방지)
])  # fmt: skip
def test_head_rule_is_unchanged_otherwise(text, icon):
    assert icon_pick.rule_icon(text) == icon

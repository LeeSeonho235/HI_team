"""번호 접미사(번, 호)는 숫자만 비교한다: 목차 점검(grounding_check), 회사 규칙 점검 두 스크립트가 같은 규칙(outline.has_word)."""

from pipeline.outline import grounding_check, has_word, squash
from scripts import check_outline_rules, check_video_rules

L26 = "비밀번호를 5번 연속 틀리면 계정이 30분 동안 잠긴다. 30분을 기다리지 않고 풀려면 내선 7700(보안 데스크)에 전화해 본인 확인을 받는다."


def test_number_suffix_compares_number_only():
    hay = squash(L26)
    assert has_word("7700번", hay) and has_word("7700호", hay) and has_word("5번", hay)
    assert not has_word("3번", hay)  # 숫자가 다르면 계속 잡는다
    assert not has_word("770번", hay) and not has_word("00번", hay)  # 다른 숫자의 일부는 아니다
    assert not has_word("3분", hay)  # 다른 단위는 그대로 한 글자까지 비교


def test_grounding_check_uses_number_rule():
    assert grounding_check("내선 7700번으로 전화한다", L26)[0] == []
    assert grounding_check("내선 7701번으로 전화한다", L26)[0] == ["7701번"]
    assert grounding_check("3번 틀리면 잠긴다", L26)[0] == ["3번"]


def test_check_outline_rules_numbers():
    outline = {"sections": [{"points": [{"id": "S1.P1", "text": "내선 7700번으로 풀고 3번 틀리면 잠긴다", "sources": ["c"]}]}]}
    res = check_outline_rules.check(outline, {"c": L26}, [])
    assert res["unsupported_numbers"] == [{"point": "S1.P1", "numbers": ["3번"]}]


def test_check_video_rules_numbers():
    sc = {"title": "계정 잠금", "template": "explain_lines", "bullets": ["5번 틀리면 잠겨요"], "source_text": ""}
    res = check_video_rules.check([sc], [{"sources": ["c"]}], [{"script": "{{e1}}5번 틀리면 내선 7700번으로 전화해요. 3번이 아니에요."}],
                                  {"c": L26}, [])  # fmt: skip
    assert res["unsupported_numbers"] == [{"scene": 1, "where": "대본", "numbers": ["3번"]}]

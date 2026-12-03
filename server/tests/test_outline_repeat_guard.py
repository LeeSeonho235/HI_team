"""문서 입력(outline_to_scenes) 이웃 같은 템플릿 안전망: 재요청에 함께 넣고, 그래도 남으면 경고만 남기고 통과. 실제 API 호출 없음."""

import pytest

from pipeline import outline_to_scenes as ots
from pipeline.outline_to_scenes import check_scene, load_context, make_scenes
from providers.llm.claude import LLMResponseError
from tests.test_outline_to_scenes import (  # noqa: F401 (no_network, sources_path, outline_path 는 pytest fixture)
    FakeLLM,
    S,
    good_response,
    no_network,
    outline_path,
    read_out,
    real,
    sources_path,
)

REPEAT_TEXT = "바로 이웃한 장면과 템플릿"
FANOUT_P1 = S("body", ["S1.P1"], "explain_fanout", "비밀번호 만들기", ["12자 이상", "세 종류 이상"], hub="비밀번호", icons=[None, None])
LINES_P1 = S("body", ["S1.P1"], "explain_lines", "비밀번호 만들기", ["12자 이상", "세 종류 이상"], icons=[None, None])


def with_repeat() -> dict:
    """도입(fanout) 바로 뒤 S1.P1 도 fanout -> 장면 2 가 이웃 반복."""
    resp = good_response()
    resp["scenes"][1] = FANOUT_P1
    return resp


def codes(plan: dict, code: str) -> list[dict]:
    return [w for w in plan["warnings"] if w["code"] == code]


def test_no_repeat_is_one_call_without_warning(tmp_path, outline_path, sources_path):
    llm = FakeLLM(good_response())
    plan = real(tmp_path, outline_path, sources_path, llm)
    assert len(llm.calls) == 1 and plan["llm"]["calls"] == 1
    assert codes(plan, "template_adjacent") == [] and [r["origin"] for r in plan["scenes"]] == ["llm"] * 8


def test_repeat_is_retried_and_fixed(tmp_path, outline_path, sources_path):
    llm = FakeLLM(with_repeat(), {"scenes": [good_response()["scenes"][1]]})  # 재요청 답: 원래 응답의 flow (lines 로 답하면 lines 가 3개가 되어 배분 상한 2개를 넘는다)
    plan = real(tmp_path, outline_path, sources_path, llm)
    scenes, _ = read_out(tmp_path)
    retry_user = llm.calls[1][1]
    assert len(llm.calls) == 2 and plan["llm"]["calls"] == 2
    assert retry_user.count("[장면 ") == 1 and "[장면 2] role body" in retry_user and "{{" not in retry_user
    assert f"{REPEAT_TEXT}(explain_fanout)이 같습니다. 앞뒤 장면(explain_fanout, explain_contrast)" in retry_user
    assert "화면 계약 위반" not in retry_user and "인용 조각에 없습니다" not in retry_user
    assert plan["scenes"][1]["origin"] == "llm_retry" and scenes[1]["template"] == "explain_flow"
    assert codes(plan, "template_adjacent") == [] and codes(plan, "template_swapped") == []


def test_repeat_left_after_retry_is_warning_only(tmp_path, outline_path, sources_path):
    """재요청 뒤에도 같은 템플릿: 호출 2회에서 멈추고, 실패하지 않고 경고만 남긴다."""
    llm = FakeLLM(with_repeat(), {"scenes": [FANOUT_P1]})
    plan = real(tmp_path, outline_path, sources_path, llm)
    scenes, _ = read_out(tmp_path)
    assert len(llm.calls) == 2 and plan["llm"]["calls"] == 2
    assert [s["template"] for s in scenes[:2]] == ["explain_fanout", "explain_fanout"]
    assert codes(plan, "template_adjacent") == [{"scene": 2, "code": "template_adjacent", "template": "explain_fanout"}]
    assert not (tmp_path / "out" / "errors.json").exists()


def test_bad_retry_of_repeat_keeps_original_scene(tmp_path, outline_path, sources_path):
    """이웃 반복만 있던 멀쩡한 장면의 재응답이 계약 위반 -> 대신 쓰는 장면(fallback)이 아니라 원래 장면."""
    broken = {k: v for k, v in LINES_P1.items()} | {"template": "explain_fanout"}  # hub 없음 -> 계약 위반
    llm = FakeLLM(with_repeat(), {"scenes": [broken]})
    plan = real(tmp_path, outline_path, sources_path, llm)
    scenes, _ = read_out(tmp_path)
    assert len(llm.calls) == 2
    assert plan["scenes"][1]["origin"] == "llm" and scenes[1]["template"] == "explain_fanout" and scenes[1]["hub"] == "비밀번호"
    assert not any(w.startswith("fallback_") for w in plan["scenes"][1]["warnings"])
    assert [w["scene"] for w in codes(plan, "template_adjacent")] == [2]


def test_three_in_a_row_retries_only_middle(tmp_path, outline_path, sources_path):
    resp = good_response()
    resp["scenes"][1] = S("body", ["S1.P1"], "explain_callout", "비밀번호 만들기", ["12자 이상, 세 종류 이상 섞어요"], badge="중요", tone="info")
    resp["scenes"][2] = S("body", ["S1.P2"], "explain_callout", "비밀번호 바꾸기", ["90일마다 바꾸고 모래톡으로 보내지 않아요"], badge="주의",
                          tone="warn", marks=["모래톡"])  # fmt: skip
    fixed = good_response()["scenes"][2]  # contrast
    llm = FakeLLM(resp, {"scenes": [fixed]})
    plan = real(tmp_path, outline_path, sources_path, llm)
    retry_user = llm.calls[1][1]
    assert retry_user.count("[장면 ") == 1 and "[장면 3] role body" in retry_user
    assert [r["template"] for r in plan["scenes"][1:4]] == ["explain_callout", "explain_contrast", "explain_callout"]
    assert codes(plan, "template_adjacent") == []


def test_no_retry_left_after_invalid_json_warns_only(tmp_path, outline_path, sources_path):
    """첫 호출이 JSON 이 아니라 이미 2회: 이웃 반복이 있어도 더 부르지 않는다 (상한 2회)."""
    llm = FakeLLM(LLMResponseError("x"), with_repeat())
    plan = real(tmp_path, outline_path, sources_path, llm)
    assert len(llm.calls) == 2 and plan["llm"]["calls"] == 2
    assert "retry_invalid_json" in plan["summary"]["warnings"] and [w["scene"] for w in codes(plan, "template_adjacent")] == [2]


def test_rule_fill_neighbor_is_not_retried(tmp_path, outline_path, sources_path):
    """빠진 핵심 내용을 규칙 장면(S1.P2 -> callout)으로 채워 LLM 장면(S1.P3 callout)과 이웃: LLM 이 고칠 수 없어 재요청하지 않고,
    마지막 배분(balance_templates)이 규칙 장면을 글 그대로 lines 로 바꿔 끼운다 (기록 남김)."""
    resp = good_response()
    resp["scenes"].pop(2)
    llm = FakeLLM(resp)
    plan = real(tmp_path, outline_path, sources_path, llm)
    assert len(llm.calls) == 1
    row = plan["scenes"][2]
    assert row["origin"] == "rule_fill" and row["template"] == "explain_lines" and row["template_from"] == "explain_callout"
    assert codes(plan, "template_swapped") == [{"scene": 3, "code": "template_swapped", "from": "explain_callout", "to": "explain_lines",
                                                "reason": "adjacent"}]  # fmt: skip
    assert codes(plan, "template_adjacent") == []


def test_mock_is_balanced_without_calls(outline_path, sources_path):
    """mock 은 재요청 없이(호출 0회) 마지막 배분(balance_templates)만 탄다: 규칙 장면의 이웃 반복을 글 그대로 바꿔 끼워 없앤다.
    본문이 한 문장씩이라 lines·callout 둘뿐이어서 배분 상한은 못 맞추고 template_overuse 경고만 남는다."""
    ctx = load_context(outline_path, sources_path)
    scenes, plan = make_scenes(ctx, None)
    tpl = [s["template"] for s in scenes]
    assert plan["llm"]["calls"] == 0 and not any(a == b for a, b in zip(tpl, tpl[1:]))
    assert codes(plan, "template_adjacent") == [] and codes(plan, "template_repeat") == [] and ots.REPEAT_LIMIT == 3
    assert [w["template"] for w in codes(plan, "template_overuse")] == ["explain_callout", "explain_lines"]
    assert {w["reason"] for w in codes(plan, "template_swapped")} == {"adjacent"}


def test_prompt_has_ratio_rule_and_repeat_section():
    sec = ots.load_prompt_sections()
    assert "어느 템플릿이든 도입·정리 장면을 포함해 전체 장면 수의 40% 이하로 씁니다" in sec["rules"]
    assert "explain_lines 는 정리 장면을 포함해 전체 장면 수의 1/3 이하로 씁니다" in sec["rules"]
    assert "바로 앞 장면과 같은 템플릿은 쓰지 않습니다." in sec["rules"]
    assert "{{TEMPLATE}}" in sec["violation:repeat"] and "{{NEIGHBORS}}" in sec["violation:repeat"]


@pytest.mark.parametrize("template,code", [("explain_callout", "mark_dropped"), ("explain_contrast", "field_dropped")])
def test_mark_not_in_sentence(template, code):
    """marks 를 줄여 적어 문장 안에 그대로 없으면 callout 은 mark_dropped (재요청 없음). contrast 는 marks 를 받지 않아 field_dropped."""
    hay = "비밀번호는 90일마다 바꾸고 모래톡으로 보내지 않는다."
    extra = {"badge": "주의", "tone": "warn"} if template == "explain_callout" else {}
    bullets = ["90일마다 바꿔요"] if template == "explain_callout" else ["모래톡으로 보낸다", "90일마다 바꾼다"]
    chk = check_scene(S("body", [], template, "비밀번호", bullets, marks=["90일 변경"] * len(bullets), **extra), hay)
    assert chk.violations == [] and code in [w["code"] for w in chk.warnings]


# ---------------------------------------------------------------- 배분 상한 (40%, explain_lines 1/3) 과 바꿔 끼우기

OVERUSE_TEXT = "배분 상한"


def with_lines_overuse() -> dict:
    """S1.P2 contrast -> lines: 8장면 중 lines 3개 (상한 2개), 이웃 반복은 없다."""
    resp = good_response()
    resp["scenes"][2] = S("body", ["S1.P2"], "explain_lines", "비밀번호 바꾸기", ["모래톡으로 보내지 않는다", "90일마다 바꾼다"])
    return resp


def test_overuse_is_retried_and_fixed(tmp_path, outline_path, sources_path):
    """넘친 1개만 재요청 (이웃 반복 표시가 없으면 뒤쪽 본문부터: S2.P1~P2 lines). 다른 템플릿으로 고쳐 오면 경고 없음."""
    fixed = S("body", ["S2.P1", "S2.P2"], "explain_flow", "외부 기기 연결", ["USB는 노란 스티커가 붙은 것만", "방문객 기기는 MS-GUEST에만"])
    llm = FakeLLM(with_lines_overuse(), {"scenes": [fixed]})
    plan = real(tmp_path, outline_path, sources_path, llm)
    retry_user = llm.calls[1][1]
    assert len(llm.calls) == 2 and retry_user.count("[장면 ") == 1 and "[장면 5] role body" in retry_user and "{{" not in retry_user
    assert "템플릿 explain_lines 가 전체 8장면 중 3개로, 배분 상한 2개를 넘습니다" in retry_user
    assert "앞뒤 장면(explain_callout)과도 다른 템플릿" in retry_user and REPEAT_TEXT not in retry_user
    assert plan["scenes"][4]["origin"] == "llm_retry" and plan["scenes"][4]["template"] == "explain_flow"
    assert codes(plan, "template_overuse") == [] and codes(plan, "template_swapped") == []


def test_overuse_left_after_retry_is_warning_only(tmp_path, outline_path, sources_path):
    """재요청에도 같은 템플릿이고, 바꿔 끼우면 이웃 반복이 생겨(앞뒤 callout) 바꾸지 못하면 경고만 (실패 아님, 호출 2회)."""
    resp = with_lines_overuse()
    llm = FakeLLM(resp, {"scenes": [resp["scenes"][4]]})
    plan = real(tmp_path, outline_path, sources_path, llm)
    assert len(llm.calls) == 2 and codes(plan, "template_swapped") == []
    assert codes(plan, "template_overuse") == [{"code": "template_overuse", "template": "explain_lines", "count": 3, "max": 2, "total": 8}]
    assert not (tmp_path / "out" / "errors.json").exists()


def test_rows_without_swap_have_no_template_from(tmp_path, outline_path, sources_path):
    plan = real(tmp_path, outline_path, sources_path, FakeLLM(good_response()))
    assert all("template_from" not in r for r in plan["scenes"]) and codes(plan, "template_overuse") == []


@pytest.mark.parametrize("total,cap,lines_cap", [(4, 1, 1), (7, 2, 2), (8, 3, 2), (9, 3, 3), (10, 4, 3), (12, 4, 4)])
def test_template_cap_matches_prompt_examples(total, cap, lines_cap):
    """프롬프트 예시(10장면 4개, 8장면 3개 / lines 7장면 2개, 9장면 3개)와 같은 내림."""
    assert ots.template_cap("explain_flow", total) == cap and ots.template_cap("explain_lines", total) == lines_cap


def _final(template: str, bullets: list[str], role: str = "body", **kw) -> dict:
    return {"section": "s", "title": "비밀번호", "template": template, "bullets": bullets, **kw, "theme": "navy", "role": role}


def test_swap_table():
    """글(title, bullets)은 그대로, 추가 필드만 옮긴다. 본문 lines -> checklist 와 3개 이상 lines -> callout 은 없다."""
    two = ["12자 이상으로 만든다", "90일마다 바꾼다"]
    assert ots.swap_candidate(_final("explain_lines", two, marks=["12자", None]), "explain_callout") == (
        {"template": "explain_callout", "title": "비밀번호", "bullets": two, "badge": "핵심", "tone": "info", "marks": ["12자", None]},
        ots.LAST_RESORT_COST)  # fmt: skip
    warn = ots.swap_candidate(_final("explain_lines", two, tones=["normal", "warn"]), "explain_callout")
    assert warn is not None and warn[0]["badge"] == "주의" and warn[0]["tone"] == "warn" and warn[1] == ots.SWAP_COST
    back = ots.swap_candidate(_final("explain_callout", two, badge="주의", tone="warn", marks=[None, "90일"]), "explain_lines")
    assert back == ({"template": "explain_lines", "title": "비밀번호", "bullets": two, "marks": [None, "90일"], "tones": ["warn", "warn"]},
                    ots.SWAP_COST)  # fmt: skip
    three = ["가를 확인한다", "나를 확인한다", "다를 확인한다"]
    assert ots.swap_candidate(_final("explain_lines", three), "explain_callout") is None
    assert ots.swap_candidate(_final("explain_lines", three), "explain_checklist") is None  # 본문은 점검 목록으로 바꾸지 않는다
    assert ots.swap_candidate(_final("explain_lines", three, role="outro"), "explain_checklist") is not None
    assert ots.swap_candidate(_final("explain_lines", two, role="intro"), "explain_callout") is None
    for t in ("explain_fanout", "explain_table", "explain_contrast", "explain_flow"):
        assert t not in ots.SWAPS


def test_recap_lines_becomes_checklist_before_last_resort(outline_path, sources_path):
    """본문 lines 와 정리 lines 가 이웃: 비용이 작은 정리 -> checklist 를 고른다 (본문 callout(핵심)은 마지막 수단)."""
    ctx = load_context(outline_path, sources_path)
    recap = ["비밀번호 규칙을 말할 수 있다", "기기 규칙을 말할 수 있다", "문서 규칙을 말할 수 있다"]
    scenes = [_final("explain_lines", ["유출이 의심되면 신고한다"]), _final("explain_lines", recap, role="outro", guide="recap")]
    rows = [{"points": ["S2.P4"], "template": "explain_lines", "icons": None, "warnings": []},
            {"points": [], "template": "explain_lines", "icons": None, "warnings": []}]  # fmt: skip
    warnings: list[dict] = []
    ots.balance_templates(ctx, scenes, rows, warnings)
    assert [s["template"] for s in scenes] == ["explain_lines", "explain_checklist"]
    assert scenes[1]["bullets"] == recap and scenes[1]["guide"] == "recap" and list(scenes[1])[:4] == ["section", "title", "template", "bullets"]
    assert rows[1]["template_from"] == "explain_lines" and rows[1]["warnings"] == ["template_swapped"] and "template_from" not in rows[0]
    assert warnings == [{"scene": 2, "code": "template_swapped", "from": "explain_lines", "to": "explain_checklist", "reason": "adjacent"}]


def test_mock_balance_is_deterministic(outline_path, sources_path):
    ctx = load_context(outline_path, sources_path)
    assert make_scenes(ctx, None) == make_scenes(ctx, None)

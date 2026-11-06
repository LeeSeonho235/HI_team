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
    llm = FakeLLM(with_repeat(), {"scenes": [LINES_P1]})
    plan = real(tmp_path, outline_path, sources_path, llm)
    scenes, _ = read_out(tmp_path)
    retry_user = llm.calls[1][1]
    assert len(llm.calls) == 2 and plan["llm"]["calls"] == 2
    assert retry_user.count("[장면 ") == 1 and "[장면 2] role body" in retry_user and "{{" not in retry_user
    assert f"{REPEAT_TEXT}(explain_fanout)이 같습니다. 앞뒤 장면(explain_fanout, explain_contrast)" in retry_user
    assert "화면 계약 위반" not in retry_user and "인용 조각에 없습니다" not in retry_user
    assert plan["scenes"][1]["origin"] == "llm_retry" and scenes[1]["template"] == "explain_lines"
    assert codes(plan, "template_adjacent") == []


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
    """빠진 핵심 내용을 규칙 장면(S1.P2 -> callout)으로 채워 LLM 장면(S1.P3 callout)과 이웃: LLM 이 고칠 수 없어 경고만."""
    resp = good_response()
    resp["scenes"].pop(2)
    llm = FakeLLM(resp)
    plan = real(tmp_path, outline_path, sources_path, llm)
    assert len(llm.calls) == 1
    assert plan["scenes"][2]["origin"] == "rule_fill" and plan["scenes"][2]["template"] == "explain_callout"
    assert codes(plan, "template_adjacent") == [{"scene": 4, "code": "template_adjacent", "template": "explain_callout"}]


def test_mock_does_not_use_guard(outline_path, sources_path):
    """mock 은 이웃 검사를 타지 않는다: 이웃 반복이 있어도 template_adjacent 없음, template_repeat 규칙(3연속)은 그대로."""
    ctx = load_context(outline_path, sources_path)
    scenes, plan = make_scenes(ctx, None)
    tpl = [s["template"] for s in scenes]
    assert any(a == b for a, b in zip(tpl, tpl[1:]))  # mock 장면에는 이웃 반복이 있다
    assert codes(plan, "template_adjacent") == [] and ots.REPEAT_LIMIT == 3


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

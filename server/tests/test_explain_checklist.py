"""explain_checklist(체크리스트): 계약, 글 예산, 대본 프롬프트·mock, 문서 입력(가짜 LLM 응답), 샘플 파일, PPT 입력 흐름이 그대로인지. 실제 API 호출 없음."""

import json
from pathlib import Path

import pytest

from media import templates as t
from media import text_budget as tb
from media.cues import parse_markers
from media.explainer import check_explainer
from pipeline import outline_to_scenes as ots
from pipeline import script_gen as sg
from pipeline import slides_to_scenes as s2s
from pipeline.outline_to_scenes import check_scene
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

T = "explain_checklist"
REPO = Path(__file__).resolve().parents[2]
SAMPLE = REPO / "samples" / "explainer_checklist_example.json"
ITEMS = ["안건을 정리했는지 확인한다", "자료를 미리 공유했는지 확인한다", "회의실을 예약했는지 확인한다"]


def check(**kw):
    return check_explainer(T, {"title": "회의 준비 점검", "bullets": ITEMS, **kw})


# ---------------------------------------------------------------- 계약


def test_registry_and_fields():
    spec = t.TEMPLATES[T]
    assert (spec.min_items, spec.max_items, spec.image, spec.explainer) == (3, 5, "none", True)
    assert t.EXPLAINER_FIELDS[T] == ()  # 선택 필드 없음
    assert T in t.RENDERABLE and T in t.EXPLAINER_TEMPLATES
    assert t.expected_markers(5) == ["e1", "e2", "e3", "e4", "e5"]  # 마커 수 = bullets 개수


def test_max_items_for_ppt_flow_stays_four():
    """PPT 입력 흐름(balanced_sizes, plan.json 상수)이 쓰는 MAX_ITEMS 는 explain_checklist(최대 5)가 올리지 않는다."""
    assert t.MAX_ITEMS == 4 and s2s.MAX_ITEMS == 4
    assert [s2s.balanced_sizes(n) for n in (5, 7, 9)] == [[3, 2], [4, 3], [3, 3, 3]]


@pytest.mark.parametrize(("n", "ok"), [(2, False), (3, True), (4, True), (5, True), (6, False)])
def test_three_to_five_items(n, ok):
    assert (t.check_shape(T, n, False) is None) is ok


def test_minimal_scene_passes_and_no_extra_fields():
    res = check()
    assert res.error is None and res.fields == {} and res.warnings == []
    for key in ("labels", "icons", "marks", "tones", "hub", "badge", "tone", "columns", "cells"):
        assert "받지 않는 필드" in check(**{key: ["a", "b", "c"]}).error, key
    assert check(slideIn=False, slideOut=False).error is None


@pytest.mark.parametrize("template", ["explain_lines", "explain_contrast", "checklist"])
def test_other_templates_do_not_gain_fields(template):
    assert t.EXPLAINER_FIELDS.get(template, ()) == {"explain_lines": ("icons", "marks", "tones", "preview"), "explain_contrast": ("labels", "icons")}.get(template, ())


# ---------------------------------------------------------------- 글 예산 (근거: 글 폭 1360px, 48/44px, 항목당 2줄, 합계 7줄)

A = "제출 기한과 제출 방법을 담당자에게 다시 확인했는지 한 번 더 살펴보고 메모해 둔다"
B = "표와 그래프의 숫자가 본문의 숫자와 같은지 하나씩 대조해 보고 틀린 곳은 바로 고친다"
LONG44 = "발표 시작 전에 마이크와 화면 연결 상태를 점검하고 예비 케이블이 가방에 들어 있는지 마지막으로 한 번 더 확인한다 그리고 시간도 맞춘다"


def test_budget_steps():
    assert tb.checklist_step(ITEMS) == {"size": 48, "lineH": 66, "lines": [1, 1, 1], "ok": True}
    assert tb.checklist_step([A, B, "맞춤법을 끝까지 점검한다", "출처를 적었는지 확인한다", "파일 이름을 바꾼다"])["lines"] == [2, 2, 1, 1, 1]  # 합계 7줄
    s44 = tb.checklist_step([LONG44, *ITEMS])
    assert (s44["size"], s44["lineH"], s44["ok"]) == (44, 60, True)  # 48px 에서 3줄이던 항목이 44px 에서 2줄
    over = tb.checklist_step([A, B, A, B, "맞춤법을 끝까지 점검한다"])  # 합계 9줄
    assert over["ok"] is False and over["size"] == 40
    assert tb.checklist_step(ITEMS[:2])["ok"] is False and tb.checklist_step([*ITEMS, *ITEMS])["ok"] is False  # 개수


def test_budget_error_message_and_title_limit():
    err = check_explainer(T, {"title": "제출 전 점검", "bullets": [A, B, A, B, "맞춤법을 끝까지 점검한다"]}).error
    assert err and "합계 7줄" in err
    assert "제목" in check_explainer(T, {"title": "가" * 40, "bullets": ITEMS}).error


def test_worst_case_height_fits_safe_area():
    """48px 7줄 + 간격 28 x 4 = 574 <= 624 (본문 시작 316 -> 안전 영역 940). 44px 는 더 작다."""
    worst = max(s["lineH"] * 7 + 28 * 4 for s in tb.STEPS["checklist"])
    assert worst == 574 and 316 + worst <= 940


# ---------------------------------------------------------------- 대본 (script_gen)


def scene(**kw):
    raw = {"section": "회의", "title": "회의 준비 점검", "template": T, "bullets": ITEMS, "target_chars": 140, "source_text": "", **kw}
    return sg.validate_slides({"scenes": [raw]})[0]


def test_mock_script_has_markers_in_order_and_is_valid():
    for bullets in (ITEMS, [*ITEMS, "참석자에게 시간을 알렸는지 확인한다", "간식을 준비했는지 확인한다"]):
        sc = scene(bullets=bullets)
        script = sg.template_script(sc)
        n = len(bullets)
        assert [m.id for m in parse_markers(script).markers] == [f"e{i}" for i in range(1, n + 1)]
        assert sg.validate_script(script, sc["target_chars"], n) == []


def test_prompt_sections_exist_at_end_and_old_sections_unchanged():
    text = Path(sg.PROMPT_PATH).read_text(encoding="utf-8")
    assert text.index("<!-- screen:explain_checklist -->") > text.index("<!-- source:empty_explain_contrast -->")  # 끝에 추가
    system, user = sg.build_prompts(scene())
    assert "확인 항목 3개가 위에서 아래로" in system and "{{" not in system.replace("{{e", "")
    assert all(f"e{i + 1}: {b}" in user for i, b in enumerate(ITEMS))


# ---------------------------------------------------------------- 샘플 파일 (기존 explainer_example.json 은 그대로)


def test_sample_file_is_valid_and_old_sample_untouched():
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    assert {s["template"] for s in data["scenes"]} == {T}
    for s in data["scenes"]:
        res = check_explainer(T, s)
        assert res.error is None and res.warnings == [], (s["title"], res)
    old = json.loads((REPO / "samples" / "explainer_example.json").read_text(encoding="utf-8"))
    assert len(old["scenes"]) == 8 and T not in {s["template"] for s in old["scenes"]}
    sg.validate_slides(data)


# ---------------------------------------------------------------- 문서 입력 (outline_to_scenes, 가짜 LLM 응답)

HAY = "비밀번호는 90일마다 바꾸고 모래톡으로 보내지 않는다."


def test_check_scene_accepts_three_to_five_and_drops_other_fields():
    ok = check_scene(S("body", [], T, "비밀번호 점검", ["길이를 확인한다", "종류를 확인한다", "기간을 확인한다"]), HAY)
    assert ok.violations == [] and ok.scene["template"] == T and set(ok.scene) == {"title", "template", "bullets"}
    two = check_scene(S("body", [], T, "비밀번호 점검", ["길이를 확인한다", "종류를 확인한다"]), HAY)
    assert two.scene is None and "3~5" in two.violations[0]["detail"]
    six = check_scene(S("body", [], T, "비밀번호 점검", [f"{i}번째 확인" for i in "가나다라마바"]), HAY)
    assert six.scene is None and "3~5" in six.violations[0]["detail"]
    extra = check_scene(S("body", [], T, "비밀번호 점검", ["길이를 확인한다", "종류를 확인한다", "기간을 확인한다"], icons=[None] * 3, labels=["가", "나"]), HAY)
    assert {"code": "field_dropped", "field": "icons"} in extra.warnings and {"code": "field_dropped", "field": "labels"} in extra.warnings


def checklist_response(bullets) -> dict:
    resp = good_response()
    resp["scenes"][4] = S("body", ["S2.P1", "S2.P2"], T, "외부 기기 점검", list(bullets))
    return resp


def test_real_response_with_checklist(tmp_path, outline_path, sources_path):
    llm = FakeLLM(checklist_response(["노란 스티커가 붙었는지 확인한다", "방문객 기기는 따로 연결했는지 확인한다", "연결을 마치고 목록에 적었는지 확인한다"]))
    plan = real(tmp_path, outline_path, sources_path, llm)
    scenes, _ = read_out(tmp_path)
    assert len(llm.calls) == 1 and plan["scenes"][4]["origin"] == "llm"
    sc = scenes[4]
    assert sc["template"] == T and len(sc["bullets"]) == 3 and set(sc) >= {"title", "template", "bullets"}
    system = llm.calls[0][0]
    assert "explain_checklist (점검 목록)" in system and "점검할 것, 확인할 것, 보내기·제출 전 체크, 준비물 목록" in system
    assert "바로 앞 장면과 같은 템플릿은 쓰지 않습니다." in system and "전체 장면 수의 40% 이하" in system and "1/3 이하" in system
    sg.validate_slides({"scenes": scenes})  # 대본 단계 입력으로 그대로 쓸 수 있다


def test_bad_checklist_is_retried(tmp_path, outline_path, sources_path):
    first = checklist_response(["노란 스티커를 확인한다", "방문객 기기를 확인한다"])  # 2개: 3~5개 위반
    fixed = {"scenes": [S("body", ["S2.P1", "S2.P2"], T, "외부 기기 점검", ["노란 스티커를 확인한다", "방문객 기기를 확인한다", "연결 기록을 확인한다"])]}
    llm = FakeLLM(first, fixed)
    plan = real(tmp_path, outline_path, sources_path, llm)
    scenes, _ = read_out(tmp_path)
    assert len(llm.calls) == 2 and "화면 계약 위반" in llm.calls[1][1] and "3~5개" in llm.calls[1][1]
    assert plan["scenes"][4]["origin"] == "llm_retry" and len(scenes[4]["bullets"]) == 3


def test_prompt_examples_use_other_topics_and_keep_distribution_rules():
    text = Path(ots.PROMPT_PATH).read_text(encoding="utf-8")
    block = text.split("- explain_checklist (점검 목록)", 1)[1].split("템플릿 배분", 1)[0]
    assert "회의" in block and "보고서" in block
    assert "이메일" not in block and "AI" not in block  # 기존 예시 주제(이메일, AI 안전)를 쓰지 않는다
    assert block.count("→ explain_checklist") >= 2
    assert "explain_lines 는 정리 장면을 포함해 전체 장면 수의 1/3 이하" in text


def test_mock_never_picks_checklist(tmp_path, outline_path, sources_path):
    """mock 은 예전처럼 callout/lines 만 고른다 (새 템플릿은 실제 LLM 이 고름)."""
    from tests.test_outline_to_scenes import run

    run(tmp_path, outline_path, sources_path)
    scenes, _ = read_out(tmp_path)
    assert T not in {s["template"] for s in scenes}


def test_ppt_input_flow_does_not_know_checklist():
    flat = json.dumps({k: list(v) for k, v in s2s.EXPLAINER_MAP.items()})
    assert T not in flat

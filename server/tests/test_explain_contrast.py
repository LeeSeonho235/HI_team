"""explain_contrast(전/후 비교): 계약, 글 예산, 대본 프롬프트·mock, 문서 입력(가짜 LLM 응답). 실제 API 호출 없음."""

import json

import pytest

from media import templates as t
from media import text_budget as tb
from media.cues import parse_markers
from media.explainer import check_explainer
from pipeline import outline_to_scenes as ots
from pipeline import script_gen as sg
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

T = "explain_contrast"
BEFORE, AFTER = "모니터에 비밀번호 메모를 붙여 둔다", "회사 비밀번호 관리 도구에 저장한다"
LIM_L = "허리를 굽힌 채 무거운 상자를 혼자서 한 번에 들어 올리고 그대로 몸을 비틀어 옮긴 뒤 바닥에 던지듯 내려놓는다"
LIM_R = "무릎을 굽혀 앉은 뒤 상자를 몸에 바짝 붙이고 허리를 곧게 편 채로 다리 힘으로 천천히 일어서며 들어 올린다"


def check(**kw):
    return check_explainer(T, {"title": "비밀번호 보관", "bullets": [BEFORE, AFTER], **kw})


# ---------------------------------------------------------------- 계약


def test_registry_and_fields():
    spec = t.TEMPLATES[T]
    assert (spec.min_items, spec.max_items, spec.image, spec.explainer) == (2, 2, "none", True)
    assert t.EXPLAINER_FIELDS[T] == ("labels", "icons")
    assert t.CONTRAST_DEFAULT_LABELS == ("잘못된 예", "올바른 예")
    assert t.expected_markers(2) == ["e1", "e2"]
    # 자막 쪽 이름과 겹치는 필드를 쓰지 않는다
    banned = {"subtitle", "scale", "lift", "subtitles", "subtitleStyle"}
    assert not banned & set(t.EXPLAINER_FIELDS[T]) and not banned & t.ALL_EXPLAINER_KEYS


@pytest.mark.parametrize(("n", "ok"), [(1, False), (2, True), (3, False)])
def test_exactly_two_items(n, ok):
    assert (t.check_shape(T, n, False) is None) is ok


def test_minimal_and_optional_fields():
    assert check().error is None and check().fields == {}
    res = check(labels=[" 이러면 위험 ", "이렇게"], icons=["monitor", "lock"])
    assert res.error is None and res.fields == {"labels": ["이러면 위험", "이렇게"], "icons": ["monitor", "lock"]}


@pytest.mark.parametrize(
    "labels",
    [["하나"], ["하나", "둘", "셋"], ["", "둘"], ["  ", "둘"], [1, "둘"], "잘못된 예", ["가" * 18, "둘"]],
)
def test_bad_labels_are_rejected(labels):
    assert check(labels=labels).error is not None


def test_unknown_icon_becomes_null_with_warning():
    res = check(icons=["x", "no-such-icon"])
    assert res.error is None and res.fields["icons"] == ["x", None]
    assert res.warnings == [{"code": "icon_unknown", "field": "icons", "index": 1, "value": "no-such-icon"}]


@pytest.mark.parametrize("key", ["tones", "marks", "hub", "badge", "columns"])
def test_other_explainer_fields_are_rejected(key):
    assert "받지 않는 필드" in check(**{key: ["a", "b"]}).error


def test_labels_rejected_on_other_templates():
    res = check_explainer("explain_lines", {"title": "x", "bullets": ["가"], "labels": ["가", "나"]})
    assert "받지 않는 필드: labels" in res.error


# ---------------------------------------------------------------- 글 예산 (근거: 글 폭 688px, 48/44/40px, 칸마다 3줄)


def test_budget_steps():
    assert tb.contrast_step([BEFORE, AFTER]) == {"size": 48, "lineH": 60, "lines": [2, 2], "ok": True}
    assert tb.contrast_step([LIM_L, LIM_R]) == {"size": 40, "lineH": 52, "lines": [3, 3], "ok": True}
    assert check_explainer(T, {"title": "무거운 상자 들기", "bullets": [LIM_L, LIM_R]}).error is None
    over = check_explainer(T, {"title": "무거운 상자 들기", "bullets": [LIM_L + " 그러다 허리를 다친다", LIM_R]})
    assert "3줄" in over.error
    assert tb.contrast_step(["가" * 19, "나"])["ok"] and not tb.contrast_step(["가" * 20, "나"])["ok"]  # 붙은 낱말 19자까지


def test_long_label_rejected_default_labels_fit():
    assert tb.contrast_label_step(list(t.CONTRAST_DEFAULT_LABELS))["ok"]
    assert "labels" in check(labels=["가" * 18, "나"]).error


def test_title_limit_applies():
    assert "제목" in check_explainer(T, {"title": "가" * 40, "bullets": [BEFORE, AFTER]}).error


# ---------------------------------------------------------------- 대본 (script_gen)


def scene(**kw):
    raw = {"section": "보안", "title": "비밀번호 보관", "template": T, "bullets": [BEFORE, AFTER], "source_text": "", **kw}
    return sg.validate_slides({"scenes": [raw]})[0]


def test_mock_script_has_markers_in_order_and_is_valid():
    sc = scene()
    script = sg.template_script(sc)
    assert [m.id for m in parse_markers(script).markers] == ["e1", "e2"]
    assert sg.validate_script(script, sc["target_chars"], 2) == []


def test_prompt_shows_labels_without_markers():
    _, user = sg.build_prompts(scene(labels=["이러면 위험", "이렇게"]))
    assert "상자 라벨(마커 없음): 왼쪽 이러면 위험, 오른쪽 이렇게" in user
    assert f"e1: {BEFORE}" in user and f"e2: {AFTER}" in user
    _, default = sg.build_prompts(scene())
    assert "왼쪽 잘못된 예, 오른쪽 올바른 예" in default
    system, _ = sg.build_prompts(scene())
    assert "e1은 왼쪽 상자" in system and "{{MARKER" not in system and "{{LEFT" not in system  # 자리표시자는 모두 채워짐


# ---------------------------------------------------------------- 문서 입력 (outline_to_scenes, 가짜 LLM 응답)

HAY = "비밀번호는 90일마다 바꾸고 모래톡으로 보내지 않는다."


def test_check_scene_keeps_labels_and_icons():
    raw = S("body", [], T, "비밀번호 보내기", ["모래톡으로 보낸다", "90일마다 바꾼다"], labels=["이러면 위험", "이렇게"], icons=["x", "key-round"])
    chk = check_scene(raw, HAY)
    assert chk.violations == [] and chk.scene["labels"] == ["이러면 위험", "이렇게"] and chk.scene["icons"] == ["x", "key-round"]
    three = check_scene(S("body", [], T, "비밀번호", ["모래톡", "90일", "바꾼다"]), HAY)
    assert three.scene is None and "2~2" in three.violations[0]["detail"]
    dropped = check_scene(S("body", [], "explain_lines", "비밀번호", ["90일마다 바꾼다"], labels=["가", "나"]), HAY)
    assert {"code": "field_dropped", "field": "labels"} in dropped.warnings and "labels" not in dropped.scene


def contrast_response(bullets=("모래톡으로 보내요", "90일마다 바꿔요"), **extra) -> dict:
    resp = good_response()
    resp["scenes"][2] = S("body", ["S1.P2"], T, "비밀번호 다루기", list(bullets), **extra)
    return resp


def test_real_response_with_contrast(tmp_path, outline_path, sources_path):
    llm = FakeLLM(contrast_response(labels=["이러면 위험", "이렇게"], icons=["x", "key-round"]))
    plan = real(tmp_path, outline_path, sources_path, llm)
    scenes, _ = read_out(tmp_path)
    assert len(llm.calls) == 1 and plan["scenes"][2]["origin"] == "llm"
    sc = scenes[2]
    assert sc["template"] == T and sc["labels"] == ["이러면 위험", "이렇게"] and sc["icons"] == ["x", "key-round"]
    assert "explain_contrast (전/후 비교)" in llm.calls[0][0] and "바로 앞 장면과 같은 템플릿은 쓰지 않습니다." in llm.calls[0][0]
    sg.validate_slides({"scenes": scenes})  # 대본 단계 입력으로 그대로 쓸 수 있다


def test_bad_contrast_is_retried(tmp_path, outline_path, sources_path):
    first = contrast_response(bullets=("모래톡으로 보내요", "90일마다 바꿔요", "또 하나"))
    first["scenes"][3]["labels"] = None  # 다른 장면은 labels 가 없다
    fixed = {"scenes": [S("body", ["S1.P2"], T, "비밀번호 다루기", ["모래톡으로 보내요", "90일마다 바꿔요"], labels=["전", "후"])]}
    llm = FakeLLM(first, fixed)
    plan = real(tmp_path, outline_path, sources_path, llm)
    scenes, _ = read_out(tmp_path)
    retry_user = llm.calls[1][1]
    assert len(llm.calls) == 2 and "[장면 3]" in retry_user and "화면 계약 위반" in retry_user
    assert plan["scenes"][2]["origin"] == "llm_retry" and scenes[2]["labels"] == ["전", "후"]


# labels 를 더하기 전 SceneOut 의 필드 (이 순서로 model_dump 된다)
OLD_KEYS = ("role", "points", "template", "title", "bullets", "hub", "columns", "cells", "badge", "tone", "tones", "icons", "marks")


def test_raw_without_labels_is_byte_identical_to_old_shape():
    """labels 가 없는 응답 장면의 _raw 는 labels 필드를 더하기 전과 같은 dict(같은 키, 같은 순서) -> json.dumps 가 바이트까지 같다."""
    for raw in good_response()["scenes"]:
        sc = ots.SceneOut.model_validate(raw)
        got = ots._raw(sc)
        old = {k: getattr(sc, k) for k in OLD_KEYS}  # 예전 model_dump() 와 같은 모양
        assert "labels" not in got and list(got) == list(OLD_KEYS)
        assert json.dumps(got, ensure_ascii=False) == json.dumps(old, ensure_ascii=False)
    with_labels = ots._raw(ots.SceneOut.model_validate(S("body", [], T, "x", ["a", "b"], labels=["전", "후"])))
    assert list(with_labels) == [*OLD_KEYS, "labels"] and with_labels["labels"] == ["전", "후"]


def test_outputs_without_labels_have_no_labels_key(tmp_path, outline_path, sources_path):
    """labels 가 없는 응답(기존 장면 모양): 저장된 scenes_input.json·plan.json 과 재요청 글 어디에도 "labels" 가 생기지 않는다."""
    first = good_response()
    first["scenes"][3]["bullets"] = ["10번 틀리면 잠겨요"]
    fixed = {"scenes": [S("body", ["S1.P3"], "explain_callout", "계정 잠김", ["5번 틀리면 30분 동안 잠겨요"], badge="주의", tone="warn")]}
    llm = FakeLLM(first, fixed)
    real(tmp_path, outline_path, sources_path, llm)
    retry_user = llm.calls[1][1]
    previous = json.dumps({k: ots.SceneOut.model_validate(first["scenes"][3]).model_dump()[k] for k in OLD_KEYS}, ensure_ascii=False)
    assert previous in retry_user and '"labels"' not in retry_user  # 이전 응답 글 = 예전 모양 그대로
    for name in ("scenes_input.json", "plan.json"):
        assert '"labels"' not in (tmp_path / "out" / name).read_text(encoding="utf-8"), name

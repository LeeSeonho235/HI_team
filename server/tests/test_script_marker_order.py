"""마커 순서 (marker_order): 원문 순서와 화면 순서가 엇갈릴 때. 재요청 안내에 마커별 키워드(분량 안내보다 앞), 화면 순서 규칙
(markers:screen_order)이 붙는 템플릿, 순서를 허용하는 템플릿(ANY_ORDER_TEMPLATES)과 강조 위치 맞춤, 평가 입력
quality/inputs/order_mismatch.json. 실제 호출 없음."""

import json
from pathlib import Path

import pytest

from core.config import REPO_ROOT
from media.cue_align import align_markers
from media.cues import compute_cues, parse_markers
from media.speech import to_speech
from media.templates import EXPLAINER_TEMPLATES
from pipeline import script_gen as sg
from pipeline.edit_scene import check_script, cue_remove_rule, marker_order_rule
from providers.tts.mock import MockTTS

ORDER_INPUT = Path(__file__).resolve().parents[1] / "quality" / "inputs" / "order_mismatch.json"
EXPLAINER_EXAMPLE = REPO_ROOT / "samples" / "explainer_example.json"
CHECKLIST_EXAMPLE = REPO_ROOT / "samples" / "explainer_checklist_example.json"  # 2026-11-07: explain_checklist 장면은 별도 샘플 파일에 있다


def explainer_example_scenes():
    return [s for p in (EXPLAINER_EXAMPLE, CHECKLIST_EXAMPLE) for s in json.loads(p.read_text(encoding="utf-8"))["scenes"]]
# samples/good_deck.pptx 4번 씬: 화면은 3·2·1계층 순서, 원문은 "1계층부터" (진짜 실행에서 두 번 다 e3, e2, e1 로 실패)
OSI = {"section": "OSI 7계층", "title": "OSI 7계층 한눈에 보기", "template": "cards", "bullets": ["네트워크", "데이터 링크", "물리"],
       "source_text": "오늘은 아래쪽 1계층부터 4계층까지, 즉 데이터를 실제로 실어 나르는 층을 먼저 볼 거예요.",
       "role": "body", "target_chars": 200}  # fmt: skip
REVERSED = "먼저 {{e3}}물리 계층은 신호를 보내요. 이어서 {{e2}}데이터 링크 계층은 옆 장비로 넘겨요. 마지막으로 {{e1}}네트워크 계층은 길을 찾아요."
ORDERED = "먼저 {{e1}}네트워크 계층은 길을 찾아요. 이어서 {{e2}}데이터 링크 계층은 옆 장비로 넘겨요. 마지막으로 {{e3}}물리 계층은 신호를 보내요."
ORDER_LINE = "원문 설명이 키워드를 다른 순서로 소개해도, 대본은 화면 키워드 순서"


def checked(sc):
    return sg.validate_slides({"scenes": [sc]})[0]


def retry_user(sc):
    return sg.build_prompts(checked(sc), [sg.Violation("marker_order")], REVERSED)[1]


class FakeLLM:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def generate_json(self, system, user, schema, images=None):
        self.calls.append((system, user))
        return schema(script=self.responses.pop(0))


# ---- 재요청 안내 ----------------------------------------------------------------


def test_retry_names_each_marker_keyword_for_osi_scene():
    assert ("- 마커 순서가 틀렸습니다. e1은 네트워크, e2는 데이터 링크, e3은 물리입니다. "
            "원문 설명의 순서와 달라도 e1, e2, e3 순서대로 말하세요.") in retry_user(OSI)  # fmt: skip


def test_retry_calls_picture_marker_a_picture():
    sc = {**OSI, "template": "image_focus", "image": {"path": "media/x.png"}, "bullets": ["서버", "공유기"]}
    assert "e1은 그림, e2는 서버, e3은 공유기입니다." in retry_user(sc)


def test_retry_uses_underlined_keyword_for_explainer():
    sc = next(s for s in json.loads(EXPLAINER_EXAMPLE.read_text(encoding="utf-8"))["scenes"] if any(s.get("marks") or []))
    sc = checked(sc)
    names = [m or b for m, b in zip(sc["marks"], sc["bullets"], strict=True)]
    text = sg.build_prompts(sc, [sg.Violation("marker_order")], "이전")[1]
    assert f"e1은 {names[0]}" in text and f"e2는 {names[1]}" in text


@pytest.mark.parametrize(("bullets", "template"), [(["하나"], "title_bullets"), ([], "section_title")])
def test_retry_keeps_old_wording_below_two_markers(bullets, template):
    sc = {**OSI, "bullets": bullets, "template": template}
    n = len(bullets)
    assert f"마커 순서가 틀렸습니다. {' → '.join(f'e{i}' for i in range(1, n + 1))} 순서로 넣으세요." in retry_user(sc)


def test_marker_particle_follows_number_reading():
    assert [sg._marker_eun(i) for i in range(1, 11)] == ["은", "는", "은", "는", "는", "은", "은", "은", "는", "은"]


def test_old_wording_without_names():
    assert sg._describe(sg.Violation("marker_order"), 3) == "마커 순서가 틀렸습니다. e1 → e2 → e3 순서로 넣으세요."


# ---- 화면 순서 규칙 (markers:screen_order) ----------------------------------------


@pytest.mark.parametrize("template", ["title_bullets", "steps", "cards"])
def test_order_rule_added_to_item_templates(template):
    system = sg.build_prompts(checked({**OSI, "template": template}))[0]
    assert system.count(ORDER_LINE) == 1 and "화면 키워드 순서(e1 → e2 → e3)대로 말합니다." in system


@pytest.mark.parametrize("template", ["image_focus", "slide_image"])
def test_order_rule_added_to_picture_templates_with_captions(template):
    sc = {**OSI, "template": template, "image": {"path": "media/x.png"}, "bullets": ["서버"]}
    if template == "slide_image":
        sc["regions"] = [[0, 0, 10, 10]]
    assert "화면 키워드 순서(e1 → e2)대로 말합니다." in sg.build_prompts(checked(sc))[0]
    only = {**sc, "bullets": [], **({"regions": []} if template == "slide_image" else {})}
    assert ORDER_LINE not in sg.build_prompts(checked(only))[0]  # 그림만 (마커 1개)


def test_order_rule_not_added_for_one_item():
    assert ORDER_LINE not in sg.build_prompts(checked({**OSI, "template": "title_bullets", "bullets": ["하나"]}))[0]


def test_order_rule_not_added_where_order_is_already_said():
    # checklist·설명형은 "목록 순서대로", definition 은 용어→정의 순서를 자기 섹션에 이미 말한다
    others = [{**OSI, "template": "checklist"}, {**OSI, "template": "definition", "bullets": ["캐시", "자주 쓰는 데이터를 가까이 두는 방식"]},
              {**OSI, "template": "big_statement", "bullets": ["핵심 문장"]}]  # fmt: skip
    others += [s for s in explainer_example_scenes() if s["template"] in EXPLAINER_TEMPLATES]
    assert {s["template"] for s in others} >= {"checklist", "definition", "big_statement", *EXPLAINER_TEMPLATES}
    for sc in others:
        assert ORDER_LINE not in sg.build_prompts(checked(sc))[0], sc["template"]


# ---- 재요청 흐름 --------------------------------------------------------------------


def run(tmp_path, sc, llm):
    p = tmp_path / "in.json"
    p.write_text(json.dumps({"scenes": [sc]}, ensure_ascii=False), encoding="utf-8")
    result = sg.run_script_gen(p, tmp_path / "out", llm=llm, model_label="fake", say=lambda _m: None)
    return result, json.loads((tmp_path / "out" / "scenes.json").read_text(encoding="utf-8"))["scenes"][0]["script"]


def fit(sc, script):  # 분량이 딱 맞는 씬 (마커 검사만 보이게)
    return {**sc, "target_chars": len(sg.parse_markers(script).clean_text)}


def test_reversed_first_draft_is_retried_with_keywords(tmp_path):
    sc = fit({**OSI, "template": "steps"}, ORDERED)  # steps 는 순서를 지킨다
    llm = FakeLLM(REVERSED, ORDERED)
    result, script = run(tmp_path, sc, llm)
    assert result["scenes"][0]["llm_calls"] == 2 and script == ORDERED
    assert "e1은 네트워크, e2는 데이터 링크, e3은 물리입니다." in llm.calls[1][1]


def test_marker_order_line_comes_before_length_line():
    sc = checked(OSI)
    vs = [*sg.soft_violations(REVERSED, "body", 200, 3), *sg.validate_script(REVERSED, 200, 3)]
    assert {"marker_order", "length_out_of_range"} <= {v.kind for v in vs}
    items = [ln for ln in sg.build_prompts(sc, vs, REVERSED)[1].splitlines() if ln.startswith("- ")]
    assert items[0].startswith("- 마커 순서가 틀렸습니다.") and items[1].startswith("- 분량을 다시 맞추세요.")


# ---- 순서 허용 (ANY_ORDER_TEMPLATES) -------------------------------------------------


def test_any_order_only_for_title_bullets_and_cards():
    assert sg.ANY_ORDER_TEMPLATES == ("title_bullets", "cards")
    assert [v.kind for v in sg.validate_script(REVERSED, 200, 3)] == ["marker_order", "length_out_of_range"]  # 기본은 그대로
    assert [v.kind for v in sg.validate_script(REVERSED, 200, 3, any_order=True)] == ["length_out_of_range"]
    swapped = REVERSED.replace("{{e2}}", "{{e9}}").replace("{{e3}}", "{{e2}}").replace("{{e9}}", "{{e3}}")  # e2, e3, e1
    assert [v.kind for v in sg.validate_script(swapped, 200, 3, any_order=True)] == ["length_out_of_range"]
    missing = REVERSED.replace("{{e2}}", "")
    assert "marker_set" in [v.kind for v in sg.validate_script(missing, 200, 3, any_order=True)]  # 집합은 계속 본다


@pytest.mark.parametrize("template", ["title_bullets", "cards"])
def test_reversed_script_passes_for_any_order_templates(tmp_path, template):
    llm = FakeLLM(REVERSED)
    result, script = run(tmp_path, fit({**OSI, "template": template}, REVERSED), llm)
    assert len(llm.calls) == 1 and result["scenes"][0]["markers"] == ["e3", "e2", "e1"]
    assert sg.parse_markers(script).clean_text == sg.parse_markers(REVERSED).clean_text


def explainer_scene(template):
    sc = next(s for s in explainer_example_scenes() if s["template"] == template)
    return {**sc, "bullets": sc["bullets"][:3], **{k: sc[k][:3] for k in ("icons", "marks", "tones", "cells") if isinstance(sc.get(k), list)}}


@pytest.mark.parametrize("template", ["steps", "checklist", *EXPLAINER_TEMPLATES])
def test_reversed_script_still_rejected_elsewhere(tmp_path, template):
    sc = {**OSI, "template": template} if template in ("steps", "checklist") else explainer_scene(template)
    n = len(sc["bullets"])
    script = " ".join(f"{{{{e{i}}}}}{w} 항목을 풀어서 말해요." for i, w in zip(range(n, 0, -1), ["하나", "둘", "셋", "넷"], strict=False))
    llm = FakeLLM(script, script)
    with pytest.raises(sg.ScriptGenError):
        run(tmp_path, fit(sc, script), llm)
    assert "마커 순서가 틀렸습니다." in llm.calls[1][1]


# 마커가 문장 첫머리(순서 말 앞)에 붙은 대본: 강조 위치 맞춤이 각 마커를 자기 낱말 앞으로 옮긴다
EARLY_REVERSED = "{{e3}}먼저 물리 계층은 신호를 보내요. {{e2}}이어서 데이터 링크 계층은 옆 장비로 넘겨요. {{e1}}마지막으로 네트워크 계층은 길을 찾아요."
EARLY_ORDERED = "{{e1}}먼저 네트워크 계층은 길을 찾아요. {{e2}}이어서 데이터 링크 계층은 옆 장비로 넘겨요. {{e3}}마지막으로 물리 계층은 신호를 보내요."


def test_reversed_markers_move_before_their_own_words(tmp_path):
    _, script = run(tmp_path, fit(OSI, EARLY_REVERSED), FakeLLM(EARLY_REVERSED))
    assert script == "먼저 {{e3}}물리 계층은 신호를 보내요. 이어서 {{e2}}데이터 링크 계층은 옆 장비로 넘겨요. 마지막으로 {{e1}}네트워크 계층은 길을 찾아요."
    # 예전 호출(번호 순서 목록을 그대로 넘김)이었다면 e3 이 "네트워크"를 찾다 못 찾아 제자리에 남는다
    assert align_markers(EARLY_REVERSED, sg.cue_targets(checked(OSI)))[0] != script


def test_ordered_script_aligns_exactly_as_before(tmp_path):
    _, script = run(tmp_path, fit(OSI, EARLY_ORDERED), FakeLLM(EARLY_ORDERED))
    sc = checked(OSI)
    assert script == align_markers(EARLY_ORDERED, dict(zip(sg.scene_markers(sc), sg.cue_targets(sc), strict=True)))[0]
    assert script == "먼저 {{e1}}네트워크 계층은 길을 찾아요. 이어서 {{e2}}데이터 링크 계층은 옆 장비로 넘겨요. 마지막으로 {{e3}}물리 계층은 신호를 보내요."


@pytest.mark.parametrize("template", ["title_bullets", "cards"])
def test_any_order_still_rejects_duplicate_markers(tmp_path, template):
    dup = REVERSED.replace("{{e1}}네트워크", "{{e3}}네트워크") + " 다시 {{e1}}네트워크를 정리해요."  # e3, e2, e3, e1
    assert "marker_duplicate" in [v.kind for v in sg.validate_script(dup, 200, 3, any_order=True)]
    llm = FakeLLM(dup, dup)
    with pytest.raises(sg.ScriptGenError):
        run(tmp_path, fit({**OSI, "template": template}, dup), llm)
    assert len(llm.calls) == 2 and "같은 마커가 중복됐습니다" in llm.calls[1][1]


def test_reversed_markers_give_cues_in_spoken_order(tmp_path):
    # 생성(마커 위치 맞춤) → 음성 글자 위치(발음 사전) → mock 음성 타임스탬프 → 큐: pipeline.scene 과 같은 순서로 잇는다
    _, script = run(tmp_path, fit(OSI, EARLY_REVERSED), FakeLLM(EARLY_REVERSED))
    speech = to_speech(parse_markers(script))
    stamps = MockTTS().synthesize(speech.text, "mock", {}).char_timestamps
    cues = compute_cues(speech.parsed, stamps).cues
    assert [c["target"] for c in cues] == ["e3", "e2", "e1"]  # 시각 순 = 말한 순서 (번호 오름차순이 아니다)
    t = {c["target"]: c["t"] for c in cues}
    assert t["e3"] < t["e2"] < t["e1"]
    text = speech.text  # 각 큐는 자기 낱말을 말하기 시작하는 글자의 시각
    for target, word in (("e3", "물리"), ("e2", "데이터 링크"), ("e1", "네트워크")):
        assert t[target] == round(stamps[text.index(word)].start, 3), target


@pytest.mark.parametrize("template", ["title_bullets", "cards"])
def test_scene_edit_accepts_reordered_markers_on_any_order_templates(template):
    """대본 수정 저장 검사도 생성과 같은 규칙: title_bullets·cards 는 순서 자유 (예전에는 저장 때만 marker_order 로 거절했다)."""
    sc = checked(fit({**OSI, "template": template}, REVERSED))
    res = check_script(REVERSED, {"target_chars": sc["target_chars"], "role": "body"}, sc)
    assert res["hard"] == [] and "marker_order" not in [v.kind for v in res["warnings"]]


def _reversed(n, image=False):
    total = n + int(image)
    return " ".join(f"{{{{e{i}}}}}항목 {i} 이야기를 해요." for i in range(total, 0, -1))


@pytest.mark.parametrize(
    ("template", "bullets"),
    [("steps", ["준비", "실행", "정리"]), ("checklist", ["전원 확인", "케이블 확인", "화면 확인"]), ("definition", ["용어", "정의 문장"]),
     ("explain_lines", ["첫 문장", "둘째 문장"])],  # 설명형은 is_explainer 하나로 정한다 (marker_order_rule 검사는 아래)
)  # fmt: skip
def test_scene_edit_warns_but_saves_reordered_markers(template, bullets):
    """steps·checklist·definition·설명형(explain_*)은 순서를 바꾸면 경고만 (저장은 된다)."""
    script = _reversed(len(bullets))
    sc = {"title": "제목", "bullets": bullets, "template": template, "script": ""}
    res = check_script(script, {"target_chars": len(sg.parse_markers(script).clean_text), "role": "body"}, sc)
    assert res["hard"] == [] and [v.kind for v in res["warnings"]] == ["marker_order"]


def test_scene_edit_still_rejects_reordered_markers_on_other_templates():
    """그 밖(그림 e1 이 있는 image_focus 등)은 예전처럼 거절. 개수·번호가 틀린 것은 어느 템플릿이든 거절."""
    script = _reversed(1, image=True)
    sc = {"title": "제목", "bullets": ["캡션"], "template": "image_focus", "image": "media/x.png", "script": ""}
    res = check_script(script, {"target_chars": len(sg.parse_markers(script).clean_text), "role": "body"}, sc)
    assert [v.kind for v in res["hard"]] == ["marker_order"]
    missing = "{{e3}}물리 계층은 신호를 보내요. {{e1}}네트워크 계층은 길을 찾아요."  # e2 가 없다
    for template in ("cards", "steps"):
        sc = checked(fit({**OSI, "template": template}, missing))
        assert [v.kind for v in check_script(missing, {"target_chars": sc["target_chars"], "role": "body"}, sc)["hard"]] == ["marker_set"]
    assert [marker_order_rule(t) for t in ("title_bullets", "cards", "steps", "explain_table", "image_focus", "big_statement")] == [
        "free", "free", "warn", "warn", "strict", "strict"]


# ---- 평가 입력 ----------------------------------------------------------------------


def test_order_mismatch_input_is_valid_and_reversed():
    data = json.loads(ORDER_INPUT.read_text(encoding="utf-8"))
    scenes = sg.validate_slides(data)
    assert [s["template"] for s in scenes] == ["cards", "title_bullets", "steps", "checklist"]
    assert scenes[0]["bullets"] == OSI["bullets"] and scenes[0]["source_text"].startswith(OSI["source_text"])
    for s in scenes[1:]:  # 원문이 화면 마지막 키워드를 첫 키워드보다 먼저 말한다 (OSI 는 "1계층부터"로 같은 효과)
        first, last = s["bullets"][0], s["bullets"][-1]
        assert s["source_text"].index(last[:2]) < s["source_text"].index(first[:2]), s["title"]


def test_order_mismatch_prompts_fit_input_limit():
    scenes = sg.validate_slides(json.loads(ORDER_INPUT.read_text(encoding="utf-8")))
    for i, s in enumerate(scenes):
        s = {**s, "context": s.get("context") or sg.neighbor_context(scenes, i)}
        system, user = sg.build_prompts(s, [sg.Violation("marker_order")], "가" * 260)
        assert len(system) + len(user) <= sg.DEFAULT_INPUT_LIMIT


# ---- 강조 빼기 (no_cue) ----------------------------------------------------------------


@pytest.mark.parametrize("template", ["explain_lines", "explain_checklist", "explain_table", "explain_flow"])
def test_cue_removal_is_blocked_on_explainer_templates(template):
    """설명형은 강조를 뺄 수 없다 (cue_remove_not_allowed). 검사가 장면 모양(validate_input)보다 먼저 거절해 추가 칸 없이 본다."""
    script = "{{e1}}첫 문장이에요. 둘째 문장이에요."
    sc = {"title": "제목", "bullets": ["첫 문장", "둘째 문장"], "template": template, "script": "", "no_cue": ["e2"]}
    res = check_script(script, {"target_chars": len(sg.parse_markers(script).clean_text), "role": "body"}, sc)
    assert "cue_remove_not_allowed" in [v.kind for v in res["hard"]]
    assert cue_remove_rule(template) == "blocked"


def test_cue_remove_rules_and_expected_set_minus_no_cue():
    """빼기 규칙과 "기대 집합 − no_cue" 검사: 뺀 번호만 없으면 통과, 다른 번호가 빠지면 marker_set."""
    assert [cue_remove_rule(t) for t in ("title_bullets", "cards", "definition", "steps", "checklist", "image_focus", "big_statement")] == [
        "free", "free", "warn", "warn", "warn", "blocked", "blocked"]
    sc = {"title": "제목", "bullets": ["하나", "둘", "셋"], "template": "title_bullets", "script": "", "no_cue": ["e2"]}
    ok = "{{e1}}하나를 봐요. 둘도 있어요. {{e3}}셋도 봐요."
    res = check_script(ok, {"target_chars": len(sg.parse_markers(ok).clean_text), "role": "body"}, sc)
    assert res["hard"] == [] and res["warnings"] == []
    bad = "{{e1}}하나를 봐요. 둘도 있어요. 셋도 봐요."  # e3 도 빠짐 (no_cue 에 없음)
    assert "marker_set" in [v.kind for v in check_script(bad, {"target_chars": len(sg.parse_markers(bad).clean_text), "role": "body"}, sc)["hard"]]
    definition = {"title": "제목", "bullets": ["용어", "정의 문장"], "template": "definition", "script": "", "no_cue": ["e1"]}
    one = "용어부터 봐요. {{e2}}정의 문장이에요."
    res = check_script(one, {"target_chars": len(sg.parse_markers(one).clean_text), "role": "body"}, definition)
    assert res["hard"] == [] and [v.kind for v in res["warnings"]] == ["cue_removed"]  # definition 은 경고만
    assert "no_cue_invalid" in [v.kind for v in check_script(ok, {"target_chars": 99, "role": "body"}, {**sc, "no_cue": ["e7"]})["hard"]]


def test_normalize_markers_rules():
    """저장·렌더 직전 보정: 중복은 첫 것만, no_cue 는 빼고, 그 밖에 빠진 것은 넣고, 모양이 틀리면 그대로 오류."""
    sc = {"title": "제목", "bullets": ["하나", "둘", "셋"], "template": "title_bullets", "no_cue": ["e2"]}
    out, info = sg.normalize_markers("{{e1}}하나를 봐요. {{e2}}둘도 있어요. 셋도 봐요. {{e1}}다시 하나.", sc)
    assert out == "{{e1}}하나를 봐요. 둘도 있어요. {{e3}}셋도 봐요. 다시 하나."
    assert info == {"deduped": 1, "stripped": ["e2"], "autofixed": ["e3"]}
    with pytest.raises(sg.CueMarkerError):
        sg.normalize_markers("{{e1 하나", sc)
    same = "{{e1}}하나를 봐요. 둘도 있어요. {{e3}}셋도 봐요."
    assert sg.normalize_markers(same, sc) == (same, {"deduped": 0, "stripped": [], "autofixed": []})

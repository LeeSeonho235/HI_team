"""마커 순서 (marker_order): 원문 순서와 화면 순서가 엇갈릴 때. 재요청 안내에 마커별 키워드, 화면 순서 규칙(markers:screen_order)이
붙는 템플릿, 평가 입력 quality/inputs/order_mismatch.json. 실제 호출 없음."""

import json
from pathlib import Path

import pytest

from core.config import REPO_ROOT
from media.templates import EXPLAINER_TEMPLATES
from pipeline import script_gen as sg

ORDER_INPUT = Path(__file__).resolve().parents[1] / "quality" / "inputs" / "order_mismatch.json"
EXPLAINER_EXAMPLE = REPO_ROOT / "samples" / "explainer_example.json"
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
    others += [s for s in json.loads(EXPLAINER_EXAMPLE.read_text(encoding="utf-8"))["scenes"] if s["template"] in EXPLAINER_TEMPLATES]
    assert {s["template"] for s in others} >= {"checklist", "definition", "big_statement", *EXPLAINER_TEMPLATES}
    for sc in others:
        assert ORDER_LINE not in sg.build_prompts(checked(sc))[0], sc["template"]


# ---- 재요청 흐름 --------------------------------------------------------------------


def test_reversed_first_draft_is_retried_with_keywords(tmp_path):
    p = tmp_path / "in.json"
    p.write_text(json.dumps({"scenes": [{**OSI, "target_chars": len(sg.parse_markers(ORDERED).clean_text)}]}, ensure_ascii=False), encoding="utf-8")
    llm = FakeLLM(REVERSED, ORDERED)
    result = sg.run_script_gen(p, tmp_path / "out", llm=llm, model_label="fake", say=lambda _m: None)
    assert result["scenes"][0]["llm_calls"] == 2
    assert "e1은 네트워크, e2는 데이터 링크, e3은 물리입니다." in llm.calls[1][1]
    assert json.loads((tmp_path / "out" / "scenes.json").read_text(encoding="utf-8"))["scenes"][0]["script"] == ORDERED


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

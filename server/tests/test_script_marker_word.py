"""마커 뒤 낱말 빠짐 (marker_word_missing): 검출, 재요청, 재요청 뒤 경고 통과, 1차 대본으로 돌아가기, 프롬프트 규칙. 실제 호출 없음."""

import itertools
import json
from pathlib import Path

import pytest

from core.config import REPO_ROOT
from pipeline import script_gen as sg
from providers.llm.claude import LLMResponseError

GOLDEN = json.loads((Path(__file__).parent / "golden" / "script_gen_3items_before.json").read_text(encoding="utf-8"))
GOOD = "{{e1}}랜선부터 볼게요. 이어서 {{e2}}공유기를 볼게요. 마지막은 {{e3}}규칙이에요. 천천히 하나씩 짚어 볼게요. 여기까지 잘 따라오셨어요."
PARTICLE = "{{e1}}랜선부터 볼게요. 이어서 {{e2}}를 볼게요. 마지막은 {{e3}}규칙이에요. 천천히 하나씩 짚어 볼게요. 여기까지 잘 따라오셨어요."
LONG = GOOD + " 이 문장은 분량을 넘기려고 덧붙인 꽤 긴 문장이에요." * 3


def kinds(script, has_image=False):
    return [(v.detail["marker"], v.detail["reason"]) for v in sg.marker_word_violations(script, has_image)]


class FakeLLM:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def generate_json(self, system, user, schema, images=None):
        self.calls.append((system, user))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return schema(script=r)


def scene(**kw):
    return {"section": "S", "title": "제목", "bullets": ["하나", "둘", "셋"], "source_text": "원문 설명입니다.",
            "role": "body", "target_chars": 70, **kw}  # fmt: skip


def run(tmp_path, llm, scenes=None, **kw):
    p = tmp_path / "in.json"
    p.write_text(json.dumps({"scenes": scenes or [scene()]}, ensure_ascii=False), encoding="utf-8")
    lines: list[str] = []
    result = sg.run_script_gen(p, tmp_path / "out", llm=llm, model_label="fake", say=lines.append, **kw)
    return result, lines


# ---- 검출 ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("script", "expected"),
    [("여기서 {{e1}} 역할을 하는 건 손님인 거예요.", [(1, "gap")]),  # 실제 대본: 마커를 빼면 띄어쓰기 두 칸
     ("웨이터 역할을 맡은 {{e2}}가 주문을 받아요. {{e1}}손님이 와요.", [(2, "particle")]),  # 실제 대본: 조사만 남음
     ("핵심은 {{e1}}. 그리고 {{e2}}, 이것도 봐요.", [(1, "alone"), (2, "alone")]),
     ("{{e1}}을 보내면 돼요.", [(1, "particle")]),
     ("{{e1}}요청을 보내면 돼요. 먼저 {{e2}}이름을 봐요.", []),
     ("{{e1}}이라는 말은 {{e2}}에서 왔어요.", [(1, "particle"), (2, "particle")])],
)  # fmt: skip
def test_detects_three_shapes(script, expected):
    assert kinds(script) == expected


def test_image_marker_e1_is_exempt():
    script = "{{e1}}이 그림을 보면 흐름이 보여요. 이어서 {{e2}}가 나와요."
    assert kinds(script, has_image=True) == [(2, "particle")]
    assert kinds(script) == [(1, "particle"), (2, "particle")]


def test_bad_marker_format_is_left_to_validate_script():
    assert sg.marker_word_violations("{{e1 깨진 마커") == []


def test_zero_on_every_mock_script_and_golden():
    """오탐 0: samples 의 mock 대본, 골든 대본(예전·지금), 템플릿·역할·목표·항목 수 조합."""
    checked = 0
    for name in ("slides_example", "templates_example", "explainer_example", "lecture_example"):
        try:
            scenes = sg.validate_slides(json.loads((REPO_ROOT / "samples" / f"{name}.json").read_text(encoding="utf-8")))
        except sg.ScriptInputError:  # 다른 단계의 입력 형식
            continue
        for sc in scenes:
            assert sg.marker_word_violations(sg.template_script(sc), bool(sc.get("image"))) == [], name
            checked += 1
    for g in GOLDEN["template_script"]:
        assert sg.marker_word_violations(g["script"]) == []
        assert sg.marker_word_violations(sg.template_script({**g["scene"], "template": "title_bullets"})) == []
        checked += 2
    shapes = {"title_bullets": ["항목가", "항목나", "항목다", "항목라"], "checklist": ["가" * 24] * 4,
              "definition": ["용어", "정의 문장"], "big_statement": ["핵심 문장"]}  # fmt: skip
    for role, target, n in itertools.product(sg.ROLES, (60, 100, 200, 300), range(5)):
        for template, bullets in shapes.items():
            raw = {"section": "S", "title": "제목", "source_text": "원문", "role": role, "target_chars": target, "template": template,
                   "bullets": bullets[: max(n, 1)] if template != "definition" else bullets}  # fmt: skip
            if n == 0 and template == "title_bullets":
                raw.update(template="section_title", bullets=[])
            try:
                sc = sg.validate_slides({"scenes": [raw]})[0]
            except sg.ScriptInputError:
                continue
            assert sg.marker_word_violations(sg.template_script(sc)) == [], (template, role, target, n)
            checked += 1
    assert checked > 300


# ---- 재요청과 경고 통과 ---------------------------------------------------------


def test_retry_fixes_it_without_warning(tmp_path):
    llm = FakeLLM(PARTICLE, GOOD)
    result, _ = run(tmp_path, llm)
    assert len(llm.calls) == 2 and result["scenes"][0]["llm_calls"] == 2
    assert "{{e2}} 바로 뒤에 키워드 낱말이 없습니다(조사로 시작)" in llm.calls[1][1]
    assert "marker_warnings" not in result["scenes"][0] and "{{e2}}공유기" in (tmp_path / "out" / "scenes.json").read_text()


def test_still_missing_after_retry_passes_with_numbers_only(tmp_path):
    llm = FakeLLM(PARTICLE, PARTICLE)
    result, lines = run(tmp_path, llm)
    st = result["scenes"][0]
    assert st["marker_warnings"] == [{"marker": 2, "reason": "particle"}] and st["llm_calls"] == 2
    assert any("마커 경고" in n for n in result["notes"])
    assert any(ln.startswith("⚠ 마커 경고: 씬 0 — 마커 e2 뒤 낱말 빠짐 (조사로 시작)") for ln in lines)
    assert not (tmp_path / "out" / "errors.json").exists()
    assert "볼게요" not in (tmp_path / "out" / "result.json").read_text(encoding="utf-8")  # 본문 없음


def test_worse_retry_falls_back_to_first_script(tmp_path):
    """1차는 마커 낱말 빠짐만, 재요청은 분량 위반(hard): 예전처럼 통과하던 1차 대본을 경고와 함께 쓴다."""
    llm = FakeLLM(PARTICLE, LONG)
    result, _ = run(tmp_path, llm)
    out = json.loads((tmp_path / "out" / "scenes.json").read_text(encoding="utf-8"))["scenes"][0]["script"]
    assert out == PARTICLE and result["scenes"][0]["marker_warnings"] == [{"marker": 2, "reason": "particle"}]
    assert not (tmp_path / "out" / "errors.json").exists()


def test_json_error_on_retry_falls_back_to_first_script(tmp_path):
    llm = FakeLLM(PARTICLE, LLMResponseError("not json"))
    result, _ = run(tmp_path, llm)
    assert result["scenes"][0]["marker_warnings"] == [{"marker": 2, "reason": "particle"}]


def test_hard_violation_then_marker_only_passes_with_warning(tmp_path):
    llm = FakeLLM(LONG, PARTICLE)
    result, _ = run(tmp_path, llm)
    assert result["scenes"][0]["marker_warnings"] == [{"marker": 2, "reason": "particle"}]


def test_hard_violations_still_abort_and_record_marker_kind(tmp_path):
    bad = PARTICLE + " 이 문장은 분량을 넘기려고 덧붙인 꽤 긴 문장이에요." * 3
    llm = FakeLLM(bad, bad)
    with pytest.raises(sg.ScriptGenError):
        run(tmp_path, llm)
    errs = json.loads((tmp_path / "out" / "errors.json").read_text(encoding="utf-8"))["errors"][0]["violations"]
    assert {"kind": "marker_word_missing", "marker": 2, "reason": "particle"} in errs
    assert any(v["kind"] == "length_out_of_range" for v in errs)


def test_length_warning_and_marker_warning_together(tmp_path):
    bad = PARTICLE + " 이 문장은 분량을 넘기려고 덧붙인 꽤 긴 문장이에요." * 3
    result, _ = run(tmp_path, FakeLLM(bad, bad), allow_length_warning=True)
    st = result["scenes"][0]
    assert [w["kind"] for w in st["length_warnings"]] == ["length_out_of_range"]
    assert st["marker_warnings"] == [{"marker": 2, "reason": "particle"}]
    assert result["length_warning_scenes"] == [0]


def test_image_scene_e1_does_not_trigger_retry(tmp_path):
    (tmp_path / "media").mkdir()  # 그림 파일이 있어야 입력 검사를 통과한다
    (tmp_path / "media" / "a.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    sc = {**scene(bullets=["캡션"], template="image_focus", target_chars=60), "image": {"path": "media/a.png"}}
    script = "{{e1}}이 그림을 보면 흐름이 한눈에 보여요. 이어서 {{e2}}캡션 내용을 볼게요."
    target = len(sg.parse_markers(script).clean_text)
    llm = FakeLLM(script)
    result, _ = run(tmp_path, llm, scenes=[{**sc, "target_chars": target}])
    assert len(llm.calls) == 1 and "marker_warnings" not in result["scenes"][0]


# ---- 프롬프트 -------------------------------------------------------------------

WORD_RULE = "마커를 낱말 자리에 놓고 낱말을 빼먹지 않습니다"
IMAGE_VARY = '"이 그림을 보면"으로 매번 똑같이 시작하지 말고'


@pytest.mark.parametrize(
    ("raw", "word", "vary"),
    [(scene(), True, False), (scene(template="checklist", bullets=["가", "나"]), True, False),
     (scene(template="big_statement", bullets=["핵심"]), True, False),
     (scene(template="definition", bullets=["용어", "정의"]), False, False),  # 자체 규칙이 더 자세하다
     (scene(template="section_title", bullets=[]), False, False),  # 마커 없음
     ({"section": "S", "title": "제목", "template": "explain_lines", "bullets": ["문장"], "role": "body", "target_chars": 80}, False, False)],
)  # fmt: skip
def test_word_rule_is_added_to_existing_templates_with_markers(raw, word, vary):
    system, _ = sg.build_prompts(sg.validate_slides({"scenes": [raw]})[0])
    assert (WORD_RULE in system) is word and (IMAGE_VARY in system) is vary
    if raw.get("template", "").startswith("explain_"):
        assert system.count("마커를 단어 자리에 놓고 단어를 빼먹지 않습니다") == 1  # 설명형은 기존 규칙만 (중복 없음)


def test_image_prompts_get_exception_and_no_repeat_rule(tmp_path):
    base = {"section": "S", "title": "제목", "template": "image_focus", "image": {"path": "media/a.png"}, "role": "body", "target_chars": 80}
    items, _ = sg.build_prompts(sg.validate_slides({"scenes": [{**base, "bullets": ["캡션"]}]})[0])
    only, _ = sg.build_prompts(sg.validate_slides({"scenes": [{**base, "bullets": []}]})[0])
    assert WORD_RULE in items and "그림 마커 e1은 바로 앞 규칙에서 빠집니다" in items and IMAGE_VARY in items
    assert WORD_RULE not in only and IMAGE_VARY in only  # 그림만 있는 씬은 e1 하나뿐이라 낱말 규칙이 필요 없다

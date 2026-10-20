"""S1: big_statement, definition, checklist 의 입력 검증(위치별 글자 한도), 프롬프트, mock 대본."""

import pytest

from pipeline import script_gen as sg

SHAPES = {"big_statement": ["가" * 40], "definition": ["가" * 15, "나" * 45], "checklist": ["가" * 24, "나" * 24]}


def make(template, bullets, **kw):
    return {"section": "S", "title": "제목", "template": template, "bullets": bullets, **kw}


@pytest.mark.parametrize("template", list(SHAPES))
def test_limit_boundaries_pass(template):
    sc = sg.validate_slides({"scenes": [make(template, SHAPES[template])]})[0]
    assert sc["bullets"] == SHAPES[template]


@pytest.mark.parametrize(
    ("template", "bullets", "index", "limit"),
    [("big_statement", ["가" * 41], 0, 40), ("definition", ["가" * 16, "나"], 0, 15),
     ("definition", ["가", "나" * 46], 1, 45), ("checklist", ["가", "나" * 25], 1, 24)],
)  # fmt: skip
def test_limit_exceeded_names_position_and_limit(template, bullets, index, limit):
    with pytest.raises(sg.ScriptInputError, match=rf"bullets\[{index}\] 가 \d+자입니다 \({limit}자 이내여야 함\)"):
        sg.validate_slides({"scenes": [make(template, bullets)]})


def test_old_templates_still_limited_to_15():
    with pytest.raises(sg.ScriptInputError, match=r"\(15자 이내여야 함\)"):
        sg.validate_slides({"scenes": [make("title_bullets", ["가" * 16])]})
    assert sg.MAX_BULLET_CHARS == 15


def _prompt(template, bullets, role="body", src="원문"):
    sc = sg.validate_slides({"scenes": [make(template, bullets, role=role, source_text=src)]})[0]
    return sg.build_prompts(sc)


@pytest.mark.parametrize("template", list(SHAPES))
def test_prompt_uses_template_sections(template):
    system, user = _prompt(template, ["핵심 문장", "정의 문장", "셋째", "넷째"][: len(SHAPES[template])])
    assert "같은 뜻을 풀어 쓰" in system or "같은 뜻으로 풀어 쓰" in system  # definition 은 용어와 정의를 나눠 말한다
    assert "그 뜻을 처음 말하는 구절 바로 앞" in system or "처음 말하는 구절 바로 앞" in system
    assert "e1: " in user and "{{" not in user


def test_definition_prompt_says_e1_term_e2_definition():
    system, user = _prompt("definition", ["용어", "정의"])
    assert "e1은 화면의 용어, e2는 그 용어의 정의" in system
    assert "{{e1}}, {{e2}}를 각각 정확히 한 번씩" in system
    assert "e2: 정의" in user


def test_empty_source_uses_template_specific_text():
    _, user = _prompt("big_statement", ["문장"], src="")
    assert "제목과 핵심 문장 범위 안에서만" in user


@pytest.mark.parametrize("role", ["intro", "body", "outro"])
@pytest.mark.parametrize(
    ("template", "bullets"),
    [("big_statement", ["가" * 40]), ("definition", ["가" * 15, "나" * 45]),
     ("checklist", ["가" * 24, "나" * 24]), ("checklist", ["가" * 24] * 4)],
)  # fmt: skip
def test_mock_script_passes_validation_and_never_embeds_screen_text(template, bullets, role):
    sc = sg.validate_slides({"scenes": [make(template, bullets, role=role, target_chars=200)]})[0]
    script = sg.template_script(sc)
    assert sg.validate_script(script, 200, len(bullets)) == []
    for b in bullets:
        assert b not in script


def test_definition_prompt_requires_saying_the_term_and_paraphrasing_the_definition():
    system, _ = _prompt("definition", ["용어", "정의"])
    assert "용어는 대본에서 반드시 직접 말하고" in system  # screen:definition
    assert "정의 문장은 그대로 읽지 말고 같은 뜻으로 풀어 쓰세요" in system
    assert "{{e1}}은 용어를 처음 말하는 구절 바로 앞에 둡니다. 용어 자체를 반드시 말합니다" in system  # markers:definition
    assert "{{e2}}는 정의를 풀어 말하는 구절 바로 앞에 둡니다" in system
    assert "정의의 핵심 내용은 대본에 반드시 들어가야 합니다" in system
    assert "{{e1}}캐시는" in system and "HTTP" not in system  # 용어가 마커 바로 뒤에 오는 예시, 샘플 용어는 쓰지 않는다


@pytest.mark.parametrize("template", ["big_statement", "checklist"])
def test_other_screen_templates_do_not_get_definition_text(template):
    system, _ = _prompt(template, ["가", "나"][: 1 if template == "big_statement" else 2])
    assert "용어는 대본에서 반드시 직접 말하고" not in system and "{{e1}}캐시는" not in system


# ---------------------------------------------------------------- definition e2: 마커 뒤에 내용이 와야 한다

def _definition_markers_section():
    sec = sg._load_prompt_sections()["markers:definition"]
    return sec


def test_definition_prompt_e2_must_be_followed_by_content_not_particle():
    sec = _definition_markers_section()
    assert "{{e2}} 바로 뒤에는 정의의 핵심 어구(화면의 정의에서 따온 명사구나 서술)가 곧바로 와야 합니다" in sec
    assert '조사("이", "은", "라고" 등)나 "~이라고 생각하시면 돼요"처럼 내용 없는 말로 시작하면 안 됩니다' in sec
    assert '"쉽게 풀면", "다시 말해"처럼 도입하는 말을 써도 됩니다. 다만 마커 뒤는 곧바로 정의 내용입니다' in sec


def test_definition_prompt_examples_have_both_forms_and_not_the_banned_frame():
    sec = _definition_markers_section()
    examples = [ln.strip() for ln in sec.splitlines() if ln.strip().startswith('"{{e1}}')]
    assert len(examples) >= 2
    assert all("{{e2}}" in ex for ex in examples)
    assert any("{{e2}}자주 쓰는 데이터를 가까운 곳에 임시로 저장해 두는 방식이에요" in ex for ex in examples)
    for ex in examples:
        assert "이라고 생각하시면" not in ex and "{{e2}}이라고" not in ex and "HTTP" not in ex
    assert "쉽게 풀면 {{e2}}" not in sec  # 모델이 따라 하던 틀


def test_other_templates_prompts_do_not_get_the_e2_rule():
    for template, bullets in (("big_statement", ["가"]), ("checklist", ["가", "나"])):
        system, _ = _prompt(template, bullets)
        assert "{{e2}} 바로 뒤에는 정의의 핵심 어구" not in system


@pytest.mark.parametrize(
    ("script", "expected"),
    [
        ("먼저 {{e1}}HTTP는 약속이에요. 쉽게 풀면 {{e2}}이라고 생각하시면 돼요.", [2]),
        ("{{e1}}이 용어는 중요해요. {{e2}}웹에서 주고받는 약속이에요.", [1]),
        ("{{e1}}HTTP는 약속이에요. 다시 말해 {{e2}}웹에서 요청과 응답을 주고받는 규칙이에요.", []),
        ("{{e1}}이름 풀이부터 봐요. {{e2}}가격을 봐요. {{e3}}은행도 봐요.", []),  # 단어의 일부(이름, 가격, 은행)는 세지 않는다
        ("{{e1}}라고 해요. {{e2}}에서 시작해요. {{e3}}를 봐요.", [1, 2, 3]),
    ],
)
def test_soft_marker_followed_by_particle(script, expected):
    vs = [v for v in sg.soft_violations(script, "body", 100, 3) if v.kind == "marker_followed_by_particle"]
    assert [v.detail["marker"] for v in vs] == expected
    assert all(v.soft and set(v.detail) == {"marker"} and v.as_dict()["soft"] is True for v in vs)  # 숫자뿐


def test_soft_particle_check_skips_picture_e1_of_image_scene():
    script = "{{e1}}이 그림을 보면 흐름이 보여요. {{e2}}첫 단계부터 볼게요."
    assert all(v.kind != "marker_followed_by_particle" for v in sg.soft_violations(script, "body", 60, 2, has_image=True))
    assert any(v.kind == "marker_followed_by_particle" for v in sg.soft_violations(script, "body", 60, 2))


def test_particle_soft_does_not_change_validate_script_or_fail_the_run():
    script = "{{e1}}HTTP는 약속이에요. 쉽게 풀면 {{e2}}이라고 생각하시면 돼요. 그래서 중요해요."
    assert all(v.kind != "marker_followed_by_particle" for v in sg.validate_script(script, 40, 2))  # hard 에는 없다
    assert sg.describe_numbers(sg.Violation("marker_followed_by_particle", {"marker": 2}, soft=True)).startswith("[참고]")
    assert "e2" in sg._describe(sg.Violation("marker_followed_by_particle", {"marker": 2}, soft=True))


def test_mock_scripts_of_all_templates_have_no_particle_soft():
    shapes = {"title_bullets": ["가나", "다라", "마바"], "steps": ["가", "나"], "cards": ["가", "나", "다", "라"],
              "big_statement": ["문장"], "definition": ["용어", "정의"], "checklist": ["가", "나", "다"]}  # fmt: skip
    for template, bullets in shapes.items():
        for role in ("intro", "body", "outro"):
            sc = sg.validate_slides({"scenes": [make(template, bullets, role=role, target_chars=200)]})[0]
            vs = sg.soft_violations(sg.template_script(sc), role, 200, len(bullets))
            assert all(v.kind != "marker_followed_by_particle" for v in vs), (template, role)


def test_result_json_records_particle_soft_as_numbers_only(tmp_path):
    class Fixed:  # 마커 뒤가 조사인 대본을 돌려주는 가짜 LLM
        def generate_json(self, system, user, schema):
            return schema(script="{{e1}}HTTP는 약속이에요. 쉽게 풀면 {{e2}}이라고 생각하시면 돼요. 그래서 꼭 알아 두세요.")

    import json

    p = tmp_path / "in.json"
    p.write_text(json.dumps({"scenes": [make("definition", ["HTTP", "웹에서 주고받는 약속"], target_chars=40)]}, ensure_ascii=False))
    res = sg.run_script_gen(p, tmp_path / "out", llm=Fixed(), model_label="fake", allow_length_warning=True, say=lambda m: None)
    soft = res["scenes"][0]["soft"]
    entry = [x for x in soft if x["kind"] == "marker_followed_by_particle"]
    assert entry == [{"kind": "marker_followed_by_particle", "marker": 2, "soft": True}]
    assert "HTTP" not in (tmp_path / "out" / "result.json").read_text(encoding="utf-8").split('"scenes"')[1]  # 본문 없음

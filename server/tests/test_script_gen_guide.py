"""script_gen 의 선택 필드 guide (생성 경로의 도입 목차 미리 보기·정리 지시). 없으면 프롬프트가 그대로다."""

import json

import pytest

from pipeline.script_gen import ScriptInputError, build_prompts, run_script_gen, validate_slides

BASE = {"section": "보안", "title": "보안 수칙", "template": "explain_fanout", "hub": "보안", "role": "intro", "target_chars": 160,
        "bullets": ["계정과 비밀번호", "기기와 문서", "메일과 신고"]}  # fmt: skip


def test_guide_appends_section_only_when_given():
    plain = build_prompts(validate_slides({"scenes": [BASE]})[0])
    guided = build_prompts(validate_slides({"scenes": [{**BASE, "guide": "preview"}]})[0])
    assert guided[1] == plain[1]
    assert guided[0].startswith(plain[0]) and guided[0][len(plain[0]):].startswith("\n\n## 이 장면: 강의 목차 미리 보기")
    recap = build_prompts(validate_slides({"scenes": [{**BASE, "role": "outro", "guide": "recap"}]})[0])[0]
    assert recap.endswith("요약과 마무리 문장은 항목 문장과 따로 씁니다. 다음 강의나 후속 내용을 암시하지 않습니다.")


def test_bad_guide_is_rejected():
    with pytest.raises(ScriptInputError, match="guide"):
        validate_slides({"scenes": [{**BASE, "guide": "agenda"}]})


def test_guide_is_not_passed_to_scenes_json(tmp_path):
    p = tmp_path / "in.json"
    p.write_text(json.dumps({"scenes": [{**BASE, "guide": "preview"}]}, ensure_ascii=False), encoding="utf-8")
    run_script_gen(p, tmp_path / "out", llm=None, model_label="mock", say=lambda m: None)
    out = json.loads((tmp_path / "out" / "scenes.json").read_text(encoding="utf-8"))["scenes"][0]
    assert "guide" not in out

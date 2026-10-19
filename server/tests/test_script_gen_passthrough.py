"""script_gen 이 label, theme 을 렌더 입력으로 그대로 넘기는지 (값이 없으면 키도 없다)."""

import json

import pytest

from pipeline import script_gen as sg
from pipeline.lecture import validate_lecture_input

BASE = {"section": "섹션", "title": "제목", "bullets": ["가나다", "라마바", "사아자"], "source_text": "원문"}


def _run(tmp_path, scene):
    src = tmp_path / "in.json"
    src.write_text(json.dumps({"scenes": [scene]}, ensure_ascii=False), encoding="utf-8")
    sg.run_script_gen(src, tmp_path / "o", llm=None, model_label="mock", max_scenes=None, say=lambda m: None)
    return json.loads((tmp_path / "o" / "scenes.json").read_text(encoding="utf-8"))["scenes"][0]


def test_label_and_theme_are_passed_through(tmp_path):
    out = _run(tmp_path, {**BASE, "label": " SECTION 2 · 이름 ", "theme": "teal"})
    assert out["label"] == "SECTION 2 · 이름" and out["theme"] == "teal"
    assert validate_lecture_input({"scenes": [out]})  # 다음 단계(lecture, scene)의 입력 검증을 통과한다


def test_keys_are_absent_when_not_given(tmp_path):
    out = _run(tmp_path, BASE)
    assert "label" not in out and "theme" not in out
    assert list(out) == ["section", "title", "bullets", "template", "script", "voice_id"]  # 기존 출력 모양 그대로


@pytest.mark.parametrize("key,value", [("label", ""), ("label", "  "), ("label", 3), ("label", "가" * 41),
                                       ("theme", ""), ("theme", 3), ("theme", ["teal"])])
def test_invalid_label_or_theme_is_rejected(key, value):
    with pytest.raises(sg.ScriptInputError, match=key):
        sg.validate_slides({"scenes": [{**BASE, key: value}]})


def test_label_limit_matches_scene_validation():
    from media.templates import MAX_LABEL_CHARS
    from pipeline import scene

    assert scene.MAX_LABEL_CHARS == MAX_LABEL_CHARS == 40
    assert sg.validate_slides({"scenes": [{**BASE, "label": "가" * 40}]})

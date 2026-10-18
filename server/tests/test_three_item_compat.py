"""항목 수 일반화(1~4개) 뒤에도 기존 3개짜리 샘플과 mock 파이프라인이 그대로 통과하는지 확인한다. 실제 호출 없음."""

import json

import pytest

from core.config import REPO_ROOT
from pipeline import script_gen as sg
from pipeline import slides_to_scenes as s2s
from pipeline.lecture import validate_lecture_input
from pipeline.scene import validate_input as validate_scene

SAMPLES = REPO_ROOT / "samples"


def _load(name):
    return json.loads((SAMPLES / name).read_text(encoding="utf-8"))


def test_sample_scene_json_passes_unchanged():
    data = _load("scene_example.json")
    assert len(data["bullets"]) == 3 and "template" not in data  # 기존 형식 그대로
    validate_scene(data)


def test_sample_lecture_json_passes_unchanged():
    scenes = validate_lecture_input(_load("lecture_example.json"))
    assert all(len(s["bullets"]) == 3 for s in scenes)


def test_sample_slides_json_passes_and_gets_default_template(tmp_path):
    data = _load("slides_example.json")
    scenes = sg.validate_slides(data)
    assert all(len(s["bullets"]) == 3 and s["template"] == "title_bullets" for s in scenes)
    result = sg.run_script_gen(SAMPLES / "slides_example.json", tmp_path, llm=None, model_label="mock",
                               max_scenes=None, say=lambda m: None)
    assert all(x["markers"] == ["e1", "e2", "e3"] for x in result["scenes"])  # 3개짜리는 마커 3개 그대로


@pytest.mark.parametrize("deck", ["good_deck", "bad_deck"])
def test_deck_to_script_runs_end_to_end_in_mock(deck, tmp_path):
    """import -> slides_to_scenes -> script_gen(mock) 이 끝까지 통과한다 (bad_deck 의 mock 실패가 사라졌는지 포함)."""
    from pipeline.import_ import import_pptx

    slides = import_pptx(SAMPLES / f"{deck}.pptx", tmp_path / "import")
    s2s.run_slides_to_scenes(slides, tmp_path / "scenes_in", llm=None, model_label="mock", say=lambda m: None)
    scenes_in = json.loads((tmp_path / "scenes_in" / "scenes_input.json").read_text(encoding="utf-8"))["scenes"]
    result = sg.run_script_gen(tmp_path / "scenes_in" / "scenes_input.json", tmp_path / "script", llm=None,
                               model_label="mock", max_scenes=None, say=lambda m: None)
    assert result["scene_count"] == len(scenes_in)
    assert not (tmp_path / "script" / "errors.json").exists()
    out = json.loads((tmp_path / "script" / "scenes.json").read_text(encoding="utf-8"))["scenes"]
    for sc in out:
        validate_scene(sc)
    lecture_scenes = validate_lecture_input({"scenes": out})
    assert [len(s["bullets"]) for s in lecture_scenes] == [len(s["bullets"]) for s in scenes_in]

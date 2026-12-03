"""설명형 배치 버전 (scene layout_version -> props.layoutVersion). 문서 흐름 새 작업만 LAYOUT_VERSION_DOC(3), PPT 흐름·옛 결과는 키가 없어 props 가 예전과 같다. 실제 API 호출 없음."""

import json
from pathlib import Path

import pytest

from media.templates import LAYOUT_VERSION_DOC
from pipeline.edit_scene import LAYOUT_DOC, apply_scene_edit
from pipeline.scene import SceneInputError, validate_input
from tests.test_deck_to_video import run as run_deck
from tests.test_outline_to_video import FakeRender, outline_path, run  # noqa: F401  (fixture)
from tests.test_outline_to_scenes import sources_path  # noqa: F401  (fixture)

EXPLAINER = ("explain_lines", "explain_fanout", "explain_table", "explain_flow", "explain_callout", "explain_contrast", "explain_checklist")


def props_of(lecture_dir: Path) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(lecture_dir.glob("scenes/*/props.json"))]


def test_doc_flow_new_job_has_layout_version_doc_end_to_end(tmp_path, outline_path, sources_path):  # noqa: F811
    run(tmp_path, outline_path, sources_path)
    out = tmp_path / "out"
    scenes_in = json.loads((out / "1_scenes" / "scenes_input.json").read_text())["scenes"]
    script = json.loads((out / "2_script" / "scenes.json").read_text())["scenes"]
    assert LAYOUT_VERSION_DOC == 3
    assert all(s["layout_version"] == LAYOUT_VERSION_DOC for s in scenes_in + script)
    props = props_of(out / "3_lecture")
    assert props and all(p["layoutVersion"] == LAYOUT_VERSION_DOC for p in props if p["template"] in EXPLAINER)


def test_ppt_flow_has_no_layout_version(tmp_path):
    run_deck(tmp_path)
    out = tmp_path / "out"
    for name in ("2_scenes/scenes_input.json", "3_script/scenes.json"):
        assert all("layout_version" not in s for s in json.loads((out / name).read_text())["scenes"])
    props = props_of(out / "4_lecture")
    assert props and all("layoutVersion" not in p for p in props)


def test_scene_edit_keeps_layout_version(tmp_path, outline_path, sources_path):  # noqa: F811
    run(tmp_path, outline_path, sources_path)
    out = tmp_path / "out"
    cur = json.loads((out / "2_script" / "scenes.json").read_text())["scenes"][1]["script"]
    render = FakeRender()
    apply_scene_edit(out, 2, {"script": cur.replace("요.", "요!", 1) if "요." in cur else cur + " "}, render=render, probe=render.probe,
                     concat=render.concat, say=lambda m: None, layout=LAYOUT_DOC)  # fmt: skip
    script = json.loads((out / "2_script" / "scenes.json").read_text())["scenes"]
    assert all(s.get("layout_version") == LAYOUT_VERSION_DOC for s in script)
    assert json.loads((out / "3_lecture" / "scenes" / "02" / "props.json").read_text())["layoutVersion"] == LAYOUT_VERSION_DOC


BASE = {"title": "제목", "script": "{{e1}}가나다 라마바.", "template": "explain_lines", "bullets": ["가나다"]}


@pytest.mark.parametrize("value", [1, 2, 3, 4, None])
def test_layout_version_accepted(value):
    validate_input({**BASE, **({} if value is None else {"layout_version": value})})


@pytest.mark.parametrize("value", [0, 5, "2", True, 2.0])
def test_layout_version_rejected(value):
    with pytest.raises(SceneInputError, match="layout_version"):
        validate_input({**BASE, "layout_version": value})


def test_script_prompts_ignore_layout_version():
    from pipeline.script_gen import build_prompts, validate_slides

    raw = {"section": "섹션", "title": "제목", "template": "explain_lines", "bullets": ["가나다", "라마바"], "role": "body", "target_chars": 120}
    a = validate_slides({"scenes": [raw]})[0]
    b = validate_slides({"scenes": [{**raw, "layout_version": 2}]})[0]
    assert b["layout_version"] == 2 and "layout_version" not in a
    assert build_prompts(a) == build_prompts(b)  # 대본 프롬프트(=LLM 캐시 키)는 그대로


def test_script_input_rejects_bad_layout_version():
    from pipeline.script_gen import ScriptInputError, validate_slides

    with pytest.raises(ScriptInputError, match="layout_version"):
        validate_slides({"scenes": [{"section": "s", "title": "t", "template": "explain_lines", "bullets": ["a"], "layout_version": 9}]})

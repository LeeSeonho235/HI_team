"""배치 버전 4 (v4 벤토 어댑터) 서버 계약 허용 검증. 기본값 LAYOUT_VERSION_DOC·LAYOUT_VERSION_PPT 는 4. 실제 API 호출 없음."""

import json
from pathlib import Path

import pytest

from media.explainer import check_explainer
from media.screen_text import check_screen_text
from media.templates import EXPLAINER_FIELDS, LAYOUT_VERSIONS, LAYOUT_VERSION_DOC, LAYOUT_VERSION_PPT
from pipeline.scene import run_scene, validate_input
from pipeline.script_gen import build_prompts, validate_slides


def test_layout_version_4_is_registered_and_default():
    assert 4 in LAYOUT_VERSIONS
    assert LAYOUT_VERSION_DOC == 4
    assert LAYOUT_VERSION_PPT == 4


@pytest.mark.parametrize(
    ("template", "extra", "bullets", "script"),
    [
        ("section_title", {}, [], "교육용 영상 스튜디오 사용 제한을 안내합니다."),
        ("explain_lines", {}, ["첫째 문장이에요", "둘째 문장이에요", "셋째 문장이에요"], "{{e1}}첫째. {{e2}}둘째. {{e3}}셋째."),
        ("explain_flow", {}, ["자료 올리기", "대본 확인", "영상 생성"], "{{e1}}하나. {{e2}}둘. {{e3}}셋."),
        ("explain_contrast", {"labels": ["전", "후"]}, ["수작업으로 오래 걸려요", "자동으로 빨리 만들어요"], "{{e1}}전이에요. {{e2}}후예요."),
        ("explain_callout", {"badge": "핵심"}, ["바꾼 장면만 다시 그려요"], "{{e1}}바꾼 장면만 그려요."),
        ("explain_checklist", {}, ["항목 하나", "항목 둘", "항목 셋"], "{{e1}}하나. {{e2}}둘. {{e3}}셋."),
    ],
)
def test_validate_input_accepts_layout_version_4(template, extra, bullets, script):
    data = {"title": "제목", "template": template, "bullets": bullets, "script": script, "layout_version": 4, **extra}
    validate_input(data)


def test_section_title_emits_layout_version_only_for_v4(tmp_path):
    from tests.test_outline_to_video import FakeRender

    for lv, want_key in [(3, False), (4, True)]:
        d = tmp_path / f"v{lv}"
        d.mkdir()
        inp = d / "in.json"
        inp.write_text(
            json.dumps({"title": "표지 제목", "template": "section_title", "bullets": [], "script": "안내합니다.", "layout_version": lv}, ensure_ascii=False),
            encoding="utf-8",
        )
        out = d / "out"
        render = FakeRender()
        run_scene(inp, out, render=render, tts_mode="mock")
        props = json.loads((out / "props.json").read_text(encoding="utf-8"))
        assert ("layoutVersion" in props) is want_key
        if want_key:
            assert props["layoutVersion"] == 4


def test_script_gen_accepts_layout_version_4_and_keeps_prompt_identical():
    raw = {"section": "섹션", "title": "제목", "template": "explain_lines", "bullets": ["가나다", "라마바"], "role": "body", "target_chars": 120}
    base = validate_slides({"scenes": [raw]})[0]
    v4 = validate_slides({"scenes": [{**raw, "layout_version": 4}]})[0]
    assert v4["layout_version"] == 4
    assert build_prompts(base) == build_prompts(v4)


def test_ppt_explainer_flow_uses_layout_version_ppt_and_keeps_image_scenes(tmp_path):
    """PPT 설명형(--style explainer) 흐름은 v4 배치를 적용하고, 원본 그림(slide_image·image_focus)은 건드리지 않으며, 편집 후에도 유지된다."""
    from pipeline.edit_scene import LAYOUT_DECK, apply_scene_edit
    from tests.test_deck_to_video import FakeRender, run as run_deck

    assert LAYOUT_VERSION_PPT == 4
    run_deck(tmp_path, style="explainer")
    out = tmp_path / "out"
    for name in ("2_scenes/scenes_input.json", "3_script/scenes.json"):
        scenes = json.loads((out / name).read_text(encoding="utf-8"))["scenes"]
        assert scenes and all(s.get("layout_version") == LAYOUT_VERSION_PPT for s in scenes)

    props = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((out / "4_lecture").glob("scenes/*/props.json"))]
    assert props
    v4_templates = {"section_title", "explain_lines", "explain_fanout", "explain_table", "explain_flow", "explain_callout", "explain_contrast", "explain_checklist"}
    for p in props:
        if p["template"] in v4_templates:
            assert p.get("layoutVersion") == LAYOUT_VERSION_PPT
        else:
            assert "layoutVersion" not in p

    # 대본 수정 후에도 layout_version 유지
    scenes = json.loads((out / "3_script/scenes.json").read_text(encoding="utf-8"))["scenes"]
    target_idx = next(i for i, s in enumerate(scenes, 1) if s["template"] in v4_templates and s["template"] != "section_title")
    cur = scenes[target_idx - 1]["script"]
    render = FakeRender()
    apply_scene_edit(
        out,
        target_idx,
        {"script": cur.replace("요.", "요!", 1) if "요." in cur else cur + " "},
        render=render,
        probe=render.probe,
        concat=render.concat,
        say=lambda m: None,
        layout=LAYOUT_DECK,
    )
    edited_props = json.loads((out / "4_lecture" / "scenes" / f"{target_idx:02d}" / "props.json").read_text(encoding="utf-8"))
    assert edited_props["layoutVersion"] == LAYOUT_VERSION_PPT


V4_ADAPTER_FIXTURES = sorted((Path(__file__).resolve().parents[2] / "renderer" / "fixtures" / "v4_adapter").glob("*.json"))


def test_v4_adapter_fixtures_exist():
    assert len(V4_ADAPTER_FIXTURES) >= 20


@pytest.mark.parametrize("path", V4_ADAPTER_FIXTURES, ids=lambda p: p.stem)
def test_v4_adapter_fixtures_are_valid_server_props(path):
    """renderer/fixtures/v4_adapter/*.json 은 서버가 실제로 보낼 수 있는 props 다 (v4 키 없이 adapter.ts 를 거친다).

    설명형은 계약 검사(check_explainer)와 화면 글 한도(check_screen_text)를 경고 없이 통과해야 한다. 전/후 비교 입력으로 쓴다."""
    p = json.loads(path.read_text(encoding="utf-8"))
    assert p["layoutVersion"] == 4 and "v4" not in p
    if p["template"] == "section_title":
        assert p["bullets"] == []
        return
    chk = check_explainer(p["template"], p)
    assert chk.error is None and not chk.warnings, (chk.error, chk.warnings)
    fields = {k: p[k] for k in EXPLAINER_FIELDS[p["template"]] if k in p}
    assert check_screen_text(p["template"], p["title"], p["bullets"], fields, has_image=False).ok

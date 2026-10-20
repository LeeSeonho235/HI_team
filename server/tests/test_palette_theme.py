"""D2-S: 서버가 섹션 번호로 팔레트 ID(theme)를 배정한다. 허용 목록은 PALETTE_IDS 한 곳, 렌더러 palettes.ts 와 같아야 한다. 합성 입력만 쓴다."""

import json
import re

import pytest

from core.config import REPO_ROOT
from media.templates import PALETTE_IDS
from pipeline import script_gen as sg
from pipeline import slides_to_scenes as s2s
from pipeline.lecture import validate_lecture_input
from pipeline.scene import SceneInputError, run_scene
from tests.test_scene import SAMPLE, FakeRender, _write
from tests.test_section_title_scenes import body, convert, cover, divider, plan_of

BASE = {"section": "섹션", "title": "제목", "bullets": ["가나다", "라마바", "사아자"], "source_text": "원문"}


def themes(scenes):
    return [s["theme"] for s in scenes]


# ---------------------------------------------------------------- 허용 목록


def test_palette_ids_match_renderer_palettes_text():
    text = (REPO_ROOT / "renderer" / "src" / "theme" / "palettes.ts").read_text(encoding="utf-8")
    default = re.search(r'DEFAULT_THEME_ID = "(\w+)"', text).group(1)
    line = next(ln for ln in text.splitlines() if ln.startswith("export const PALETTES"))
    others = re.findall(r"\b(\w+): [A-Z]+\b", line.split("{", 1)[1])
    assert PALETTE_IDS == (default, *others)  # 순환 순서도 같다: 기본 팔레트가 첫째
    assert PALETTE_IDS == ("burgundy", "teal", "navy", "orange")


# ---------------------------------------------------------------- scene.py 검증과 props


@pytest.mark.parametrize("theme", ["#800020", "red", "Teal", "", " teal", 3, ["teal"], {"teal": 1}, True])
def test_scene_rejects_theme_outside_the_palette_list(tmp_path, theme):
    render = FakeRender()
    with pytest.raises(SceneInputError, match="theme"):
        run_scene(_write(tmp_path, theme=theme), tmp_path / "out", render=render)
    assert render.calls == []


@pytest.mark.parametrize("theme", PALETTE_IDS)
def test_scene_accepts_each_palette_id_and_places_it_after_label(tmp_path, theme):
    render = FakeRender()
    run_scene(_write(tmp_path, theme=theme, label="SECTION 1 · 이름"), tmp_path / "out", render=render)
    props = render.calls[0]["props"]
    assert props["theme"] == theme
    assert list(props)[:4] == ["template", "title", "label", "theme"]
    assert json.loads((tmp_path / "out" / "props.json").read_text(encoding="utf-8")) == props


def test_scene_props_without_theme_have_no_theme_key_and_keep_order(tmp_path):
    render = FakeRender()
    run_scene(SAMPLE, tmp_path / "out", render=render)
    assert list(render.calls[0]["props"]) == ["template", "title", "bullets", "audioSrc", "durationInSeconds", "cues"]
    run_scene(_write(tmp_path, label="SECTION 1 · 이름"), tmp_path / "out2", render=render)
    assert list(render.calls[1]["props"])[:3] == ["template", "title", "label"]


def test_scene_theme_without_label_goes_after_title(tmp_path):
    render = FakeRender()
    run_scene(_write(tmp_path, theme="navy"), tmp_path / "out", render=render)
    assert list(render.calls[0]["props"])[:3] == ["template", "title", "theme"]


# ---------------------------------------------------------------- script_gen 검증


def _gen(tmp_path, scene):
    src = tmp_path / "in.json"
    src.write_text(json.dumps({"scenes": [scene]}, ensure_ascii=False), encoding="utf-8")
    sg.run_script_gen(src, tmp_path / "o", llm=None, model_label="mock", max_scenes=None, say=lambda m: None)
    return json.loads((tmp_path / "o" / "scenes.json").read_text(encoding="utf-8"))["scenes"][0]


@pytest.mark.parametrize("theme", PALETTE_IDS)
def test_script_gen_accepts_palette_ids_and_passes_them_to_lecture_input(tmp_path, theme):
    out = _gen(tmp_path, {**BASE, "theme": theme})
    assert out["theme"] == theme and validate_lecture_input({"scenes": [out]})


@pytest.mark.parametrize("theme", ["#800020", "red", "Teal", "", "  ", 3, ["teal"]])
def test_script_gen_rejects_theme_outside_the_palette_list(theme):
    with pytest.raises(sg.ScriptInputError, match="theme"):
        sg.validate_slides({"scenes": [{**BASE, "theme": theme}]})


def test_direct_input_json_without_theme_passes_through_unchanged(tmp_path):
    out = _gen(tmp_path, BASE)
    assert "theme" not in out
    assert list(out) == ["section", "title", "bullets", "template", "script", "voice_id"]
    assert "theme" not in sg.validate_slides({"scenes": [BASE]})[0]


# ---------------------------------------------------------------- slides_to_scenes 배정


def test_cover_is_burgundy_and_first_section_is_also_burgundy():
    _, scenes = convert(cover(("강의 제목", 40), ("발표자", 20)), body(2, "가", "하나"), body(3, "나", "둘"))
    assert scenes[0]["template"] == "section_title" and "label" not in scenes[0]
    assert themes(scenes) == ["burgundy", "burgundy", "teal"]


def test_every_scene_has_an_explicit_theme_even_burgundy():
    _, scenes = convert(body(1, "가", "하나"), body(2, "나", "둘"))
    assert all("theme" in s for s in scenes) and themes(scenes) == ["burgundy", "teal"]


def test_themes_cycle_and_fifth_section_is_burgundy_again():
    slides = [body(i, f"제목{i}", f"섹션{i}") for i in range(1, 7)]
    _, scenes = convert(*slides)
    assert themes(scenes) == ["burgundy", "teal", "navy", "orange", "burgundy", "teal"]


def test_divider_scene_uses_the_theme_of_the_next_section_not_the_previous():
    slides = [body(1, "가", "하나"), divider(2, "새 주제"), body(3, "나", "둘")]
    _, scenes = convert(*slides)
    assert scenes[1]["template"] == "section_title"
    assert scenes[1]["section"] == "둘" and scenes[1]["label"].startswith("SECTION 2")
    assert themes(scenes) == ["burgundy", "teal", "teal"]


def test_all_scenes_of_a_split_section_share_one_theme():
    many = body(2, "항목 많음", "둘")
    paras = [{"text": f"항목 {i}번", "level": 0, "bullet": True, "font_pt": None} for i in range(1, 8)]
    many["elements"][-1] = {"type": "text", "name": "t", "box": [100, 300, 800, 100],
                            "text": "\n".join(p["text"] for p in paras), "paragraphs": paras}  # fmt: skip
    _, scenes = convert(body(1, "가", "하나"), many)
    assert [s["section"] for s in scenes] == ["하나", "둘", "둘"] and themes(scenes) == ["burgundy", "teal", "teal"]


def test_a_section_name_that_comes_back_later_keeps_its_theme():
    slides = [body(1, "가", "인수 와 값"), body(2, "나", "반환값"), body(3, "다", "라이브러리"), body(4, "라", "인수와 값")]
    _, scenes = convert(*slides)
    assert themes(scenes) == ["burgundy", "teal", "navy", "burgundy"]  # 다시 나온 이름(공백만 다름)은 첫 순번의 theme


def test_theme_follows_the_same_n_as_the_divider_label():
    slides = [cover(("강의 제목", 40)), divider(2, "구분"), body(3, "가", "하나"), body(4, "나", "둘"), body(5, "다", "하나")]
    outcomes, scenes = convert(*slides)
    for sc, n in zip(scenes, [None, 1, 1, 2, 1], strict=True):
        assert sc["theme"] == ("burgundy" if n is None else PALETTE_IDS[(n - 1) % 4])
        if sc["template"] == "section_title" and n:
            assert sc["label"].startswith(f"SECTION {n}")


def test_scenes_with_theme_still_validate_for_script_gen():
    _, scenes = convert(cover(("강의 제목", 40)), body(2, "가", "하나"), body(3, "나", "둘"))
    assert [s["theme"] for s in sg.validate_slides({"scenes": scenes})] == themes(scenes)


# ---------------------------------------------------------------- plan.json


def test_plan_records_section_numbers_and_theme_ids_but_no_names(tmp_path):
    names = ["유일한고유섹션이름알파", "유일한고유섹션이름베타"]
    slides = [cover(("고유한표지제목", 40)), body(2, "고유본문제목일", names[0]), body(3, "고유본문제목이", names[1])]
    src = tmp_path / "s.json"
    src.write_text(json.dumps({"slides": slides}, ensure_ascii=False), encoding="utf-8")
    plan = s2s.run_slides_to_scenes(src, tmp_path / "o", llm=None, model_label="mock", say=lambda m: None)
    by = {s["index"]: s for s in plan["slides"]}
    assert (by[1]["section_numbers"], by[1]["themes"]) == ([None], ["burgundy"])
    assert (by[2]["section_numbers"], by[2]["themes"]) == ([1], ["burgundy"])
    assert (by[3]["section_numbers"], by[3]["themes"]) == ([2], ["teal"])
    assert plan["constants"]["theme"] == {"palette_ids": list(PALETTE_IDS), "cover": "burgundy"}
    raw = (tmp_path / "o" / "plan.json").read_text(encoding="utf-8")
    for text in [*names, "고유한표지제목", "고유본문제목일", "고유본문제목이"]:
        assert text not in raw
    scenes = json.loads((tmp_path / "o" / "scenes_input.json").read_text(encoding="utf-8"))["scenes"]
    assert themes(scenes) == ["burgundy", "burgundy", "teal"]  # scenes_input.json 에 항상 들어간다


def test_plan_of_skipped_slides_has_no_theme_entries():
    outcomes, scenes = convert(body(1, "가", "하나"), divider(2, "끝 구분"))
    entry = {s["index"]: s for s in plan_of(outcomes, scenes)["slides"]}[2]
    assert entry["action"] == "skipped" and "themes" not in entry and "section_numbers" not in entry

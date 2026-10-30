"""slide_image: 표·도형이 많아 다시 그리기 어려운 슬라이드를 원본 슬라이드 그림으로 살리기 (가져오기 -> 씬 -> 대본 -> 렌더 입력).

LibreOffice 렌더는 무거워서 실제로 그리는 테스트는 bad_deck 한 번뿐이다 (나머지는 단색 png). 외부 API 호출 없음.
"""

import json
import shutil
import socket
import urllib.request
from pathlib import Path

import pytest
from PIL import Image

from media.pptx_parse import parse_pptx
from media.slide_render import SLIDE_PX, render_slide_pngs
from pipeline import script_gen as sg
from pipeline import slides_to_scenes as s2s
from pipeline.import_ import import_pptx, slide_image_candidates
from pipeline.scene import SceneInputError, run_scene

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
GOOD, BAD = SAMPLES / "good_deck.pptx", SAMPLES / "bad_deck.pptx"
needs_office = pytest.mark.skipif(not (shutil.which("soffice") and shutil.which("pdftoppm")), reason="LibreOffice/pdftoppm 없음")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("테스트에서 실제 네트워크 접근 시도")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)


class FakeRender:
    def __init__(self):
        self.calls = []

    def __call__(self, props_path, public_dir, out_mp4):
        self.calls.append(json.loads(props_path.read_text(encoding="utf-8")))


def png(path, size=(1920, 1080)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, (240, 240, 240)).save(path)


def tx(text, x, y, w=300, h=100):
    return {"type": "text", "name": "t", "box": [x, y, w, h], "text": text,
            "paragraphs": [{"text": text, "level": 0, "bullet": False, "font_pt": None}]}  # fmt: skip


def plain(n):
    return {"index": n, "notes": "", "stats": {"empty_shape_count": 0},
            "elements": [tx(f"본문 {n}", 100, 60, 800), {**tx("가", 100, 300, 800), "text": "첫째 항목\n둘째 항목",
                         "paragraphs": [{"text": t, "level": 0, "bullet": True, "font_pt": None} for t in ("첫째 항목", "둘째 항목")]}]}  # fmt: skip


def diagram(n, image=True, title="캡슐화 과정"):
    """도형이 많은 슬라이드 (empty_shape_count 12) + 짧은 글 상자 5개 + 긴 설명 1개."""
    els = [tx(title, 58, 29, 1700)] if title else []
    els += [tx(t, x, y) for t, x, y in (("데이터", 86, 216), ("+TCP헤더", 446, 446), ("+IP헤더", 806, 216),
                                         ("+MAC헤더", 1166, 446), ("비트", 1526, 216))]  # fmt: skip
    els.append(tx("송신 측에서 헤더가 붙고 수신 측에서 떨어진다", 100, 880, 1500))
    s = {"index": n, "notes": "헤더는 계층마다 붙어요.", "stats": {"empty_shape_count": 12}, "elements": els}
    return {**s, "slide_image": f"media/slide_{n:02d}.png"} if image else s


def table_slide(n):
    rows = [["구분", "TCP", "UDP"], ["연결", "먼저 확인", "바로 전송"], ["속도", "느림", "빠름"]]
    return {"index": n, "notes": "", "stats": {"empty_shape_count": 0, "table_count": 1}, "slide_image": f"media/slide_{n:02d}.png",
            "elements": [tx("TCP와 UDP", 58, 29, 1700), {"type": "table", "box": [100, 200, 1700, 600], "rows": rows}]}  # fmt: skip


def run(tmp_path, *slides, style="classic"):
    for s in slides:
        if s.get("slide_image"):
            png(tmp_path / s["slide_image"])
    deck = {"source": "x.pptx", "slide_size": {"canvas": [1920, 1080]}, "slides": [plain(1), *slides, plain(9)]}
    return s2s.convert_deck(deck, s2s.Chooser(), base_dir=tmp_path, style=style)


# ---------------------------------------------------------------- 가져오기


def test_candidates_are_skipped_table_and_shape_slides():
    assert slide_image_candidates(parse_pptx(GOOD).data) == [5]  # 3열 비교표
    assert slide_image_candidates(parse_pptx(BAD).data) == [5, 6]  # 도형 많은 도식, 비교표


def test_hidden_and_handled_tables_are_not_candidates():
    two_col = {"type": "table", "box": [0, 0, 10, 10], "rows": [["파트", "담당"], ["웹", "윤서"], ["대본", "은석"]]}
    data = {"slides": [{**diagram(2, image=False), "hidden": True},
                       {"index": 3, "stats": {}, "elements": [tx("역할", 0, 0), two_col]}]}  # fmt: skip
    assert slide_image_candidates(data) == []


@needs_office
def test_import_renders_only_candidate_slides(tmp_path):
    out = import_pptx(BAD, tmp_path / "a", slide_images=True, say=lambda m: None)
    data = json.loads(out.read_text(encoding="utf-8"))
    assert {s["index"]: s.get("slide_image") for s in data["slides"] if s.get("slide_image")} == {
        5: "media/slide_05.png", 6: "media/slide_06.png"}
    with Image.open(tmp_path / "a" / "media" / "slide_06.png") as im:
        assert im.size == (SLIDE_PX, 1080)


def test_import_without_slide_images_keeps_slides_json(tmp_path):
    out = import_pptx(BAD, tmp_path / "a", slide_images=False)
    assert all("slide_image" not in s for s in json.loads(out.read_text(encoding="utf-8"))["slides"])


def test_missing_tools_give_a_reason_not_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    res = render_slide_pngs(BAD, tmp_path, [5], 8)
    assert res.images == {} and res.reason == "renderer_missing"


# ---------------------------------------------------------------- 씬


def test_shape_slide_becomes_slide_image_scene_with_regions(tmp_path):
    outcomes, scenes = run(tmp_path, diagram(2))
    sc = scenes[1]
    assert outcomes[1].action == "converted" and {"code": "slide_image_shapes", "count": 1} in outcomes[1].warnings
    assert sc["template"] == "slide_image" and sc["title"] == "캡슐화 과정" and sc["image"] == {"path": "media/slide_02.png"}
    # 짧은 글 5개를 읽는 순서(위 줄 먼저)로 놓고 고르게 3개: [데이터, +IP헤더, 비트, +TCP헤더, +MAC헤더] 의 0·2·4번째
    assert sc["bullets"] == ["데이터", "비트", "+MAC헤더"]
    assert sc["regions"] == [[86, 216, 300, 100], [1526, 216, 300, 100], [1166, 446, 300, 100]]
    assert sc["source_text"].startswith("헤더는 계층마다 붙어요.") and "송신 측에서 헤더가 붙고" in sc["source_text"]


def test_table_slide_uses_table_rows_as_source(tmp_path):
    outcomes, scenes = run(tmp_path, table_slide(2))
    sc = scenes[1]
    assert sc["template"] == "slide_image" and sc["bullets"] == [] and sc["regions"] == []
    assert "연결 | 먼저 확인 | 바로 전송." in sc["source_text"] and {"code": "slide_image_table", "count": 1} in outcomes[1].warnings


def test_without_picture_file_the_slide_is_still_skipped(tmp_path):
    deck = {"slides": [plain(1), diagram(2), plain(9)]}  # slide_image 경로는 있지만 파일이 없다
    outcomes, _ = s2s.convert_deck(deck, s2s.Chooser(), base_dir=tmp_path)
    assert outcomes[1].reason == "complex_shapes"
    outcomes, _ = s2s.convert_deck({"slides": [plain(1), diagram(2, image=False), plain(9)]}, s2s.Chooser(), base_dir=tmp_path)
    assert outcomes[1].reason == "complex_shapes"


def test_slide_without_title_is_still_skipped(tmp_path):
    outcomes, _ = run(tmp_path, {**diagram(2), "elements": []})
    assert outcomes[1].reason == "no_text"


def test_explainer_keeps_slide_image(tmp_path):
    outcomes, scenes = run(tmp_path, diagram(2), style="explainer")
    assert scenes[1]["template"] == "slide_image" and outcomes[1].ex_rejects == [[]]


# ---------------------------------------------------------------- 대본, 렌더 입력


def test_script_gen_passes_regions_to_scenes_json(tmp_path):
    _, scenes = run(tmp_path, diagram(2))
    src = tmp_path / "scenes_input.json"
    src.write_text(json.dumps({"scenes": scenes}, ensure_ascii=False), encoding="utf-8")
    sg.run_script_gen(src, tmp_path / "s", llm=None, model_label="mock", max_scenes=None, say=lambda m: None)
    out = json.loads((tmp_path / "s" / "scenes.json").read_text(encoding="utf-8"))["scenes"][1]
    assert out["template"] == "slide_image" and out["regions"] == scenes[1]["regions"] and out["image"]["path"].startswith("media/")
    assert sg.parse_markers(out["script"]).markers[0].id == "e1"  # 그림이 e1, 항목이 e2..


@pytest.mark.parametrize("regions", [[[1, 2, 3]], [[1, 2, 0, 4]], [[1, 2, 3, 4], [1, 2, 3, 4]], "x"])
def test_bad_regions_are_rejected(regions):
    scene = {"section": "S", "title": "T", "template": "slide_image", "bullets": ["데이터"], "image": {"path": "media/a.png"},
             "regions": regions, "source_text": "x", "target_chars": 60}  # fmt: skip
    with pytest.raises(sg.ScriptInputError):
        sg.validate_slides({"scenes": [scene]})


def test_scene_props_carry_regions(tmp_path):
    png(tmp_path / "media" / "slide_02.png")
    data = {"title": "캡슐화 과정", "template": "slide_image", "bullets": ["데이터"], "image": {"path": "media/slide_02.png"},
            "regions": [[86, 216, 300, 100]], "script": "{{e1}}이 화면을 보면 흐름이 보여요. {{e2}}데이터부터 볼게요.", "voice_id": "mock"}  # fmt: skip
    p = tmp_path / "in.json"
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    render = FakeRender()
    run_scene(p, tmp_path / "out", render=render)
    props = render.calls[0]
    assert props["template"] == "slide_image" and props["regions"] == [[86, 216, 300, 100]]
    assert list(props)[:5] == ["template", "title", "bullets", "image", "regions"] and props["image"]["width"] == 1920
    p.write_text(json.dumps({**data, "regions": [[1, 2]]}, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(SceneInputError):
        run_scene(p, tmp_path / "out2", render=FakeRender())

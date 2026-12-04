"""배치 버전 4 장면 모양 (media/v4_shape.py): 렌더러 adapter.ts 와 같은 첫 후보, 이웃과 같은 모양 연속 금지, 장면 하나 편집.

shared/v4_shape_cases.json 을 renderer/scripts/check-v4-adapter.mjs 와 같이 읽는다. 실제 API 호출 없음.
"""

import json
from pathlib import Path

import pytest

from media import v4_shape as vs
from pipeline.scene import run_scene

ROOT = Path(__file__).resolve().parents[2]
CASES = json.loads((ROOT / "shared" / "v4_shape_cases.json").read_text(encoding="utf-8"))
FIXTURES = ROOT / "renderer" / "fixtures" / "v4_adapter"


def _first(scene: dict) -> list:
    c = vs.candidates(scene)[0]
    return [c["kind"], *([c["variant"]] if "variant" in c else [])]


def _want(expect: list) -> list:
    """공용 표의 [kind, 변형] 중 서버가 고르는 부분: fanout·timeline 은 변형까지, compare 의 칸 모양(change 등)은 렌더러가 라벨로 정한다."""
    return expect[:2] if expect[0] in vs.VARIANTS else expect[:1]


@pytest.mark.parametrize("name", sorted(CASES["fixtures"]))
def test_first_candidate_matches_renderer_for_fixtures(name):
    scene = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    assert _first(scene) == _want(CASES["fixtures"][name])


@pytest.mark.parametrize("case", CASES["cases"], ids=[c["id"] for c in CASES["cases"]])
def test_first_candidate_matches_renderer_for_cases(case):
    assert _first(case["scene"]) == _want(case["expect"])


def _lines(label: str = "01 · 가", n: int = 3, lv: int = 4) -> dict:
    return {"template": "explain_lines", "label": label, "bullets": [f"항목 {i}" for i in range(n)], "layout_version": lv}


def test_assign_avoids_same_shape_next_to_each_other():
    scenes = [_lines() for _ in range(4)]
    assert vs.assign_shapes(scenes) == []
    shapes = [sc["v4_shape"]["kind"] for sc in scenes]
    assert all(a != b for a, b in zip(shapes, shapes[1:]))
    assert shapes[0] == "columns"  # 첫 장면은 렌더러 규칙 그대로 (후보 순서 비용)
    again = [_lines() for _ in range(4)]
    vs.assign_shapes(again)
    assert [sc["v4_shape"] for sc in again] == [sc["v4_shape"] for sc in scenes]  # 결정적


def test_assign_variants_and_unavoidable_repeat():
    flows = [{"template": "explain_flow", "label": "01 · 가", "bullets": ["가", "나"], "layout_version": 4} for _ in range(2)]
    vs.assign_shapes(flows)
    assert [sc["v4_shape"] for sc in flows] == [{"kind": "timeline", "variant": "horizontal"}, {"kind": "timeline", "variant": "vertical"}]
    callouts = [{"template": "explain_callout", "bullets": ["가"], "badge": "핵심", "layout_version": 4} for _ in range(2)]
    assert vs.assign_shapes(callouts) == [{"scene": 2, "shape": {"kind": "callout"}}]  # 후보가 하나뿐이면 경고만
    assert vs.shape_repeats(callouts) == [{"scene": 2, "shape": {"kind": "callout"}}]


def test_assign_skips_non_v4_and_breaks_adjacency():
    scenes = [_lines(), {"template": "image_focus", "bullets": [], "layout_version": 4}, _lines(), _lines(lv=3)]
    vs.assign_shapes(scenes)
    assert scenes[0]["v4_shape"] == {"kind": "columns"} and scenes[2]["v4_shape"] == {"kind": "columns"}  # 그림 장면이 사이에 있으면 같아도 된다
    assert "v4_shape" not in scenes[1] and "v4_shape" not in scenes[3]


def test_refit_only_the_edited_scene():
    scenes = [_lines() for _ in range(3)]
    vs.assign_shapes(scenes)
    before = [dict(sc["v4_shape"]) for sc in scenes]
    assert vs.refit_shape(scenes, 1) is False  # 아직 그릴 수 있으면 그대로
    scenes[1]["bullets"] = ["PPT 파일 30MB", "PDF 파일 20MB", "그림 10MB"]  # 수치 항목으로 고침 -> 막대 그래프만 그릴 수 있다
    assert vs.refit_shape(scenes, 1) is True and scenes[1]["v4_shape"] == {"kind": "bar_chart"}
    assert scenes[0]["v4_shape"] == before[0] and scenes[2]["v4_shape"] == before[2]
    scenes[1]["bullets"] = ["가", "나", "다"]  # 다시 글 항목 -> 이웃(columns·columns)과 다른 후보
    vs.refit_shape(scenes, 1)
    assert scenes[1]["v4_shape"]["kind"] not in (scenes[0]["v4_shape"]["kind"], scenes[2]["v4_shape"]["kind"])


def test_valid_ignores_unknown_values():
    assert vs.valid({"kind": "bento"}) and vs.valid({"kind": "fanout", "variant": "top"})
    assert not vs.valid({"kind": "nope"}) and not vs.valid({"kind": "fanout", "variant": "x"}) and not vs.valid("bento")


def _props(tmp_path: Path, scene: dict) -> dict:
    tmp_path.mkdir(parents=True, exist_ok=True)
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps({"title": "제목", "script": "{{e1}}가. {{e2}}나. {{e3}}다.", **scene}, ensure_ascii=False), encoding="utf-8")
    from tests.test_outline_to_video import FakeRender

    run_scene(inp, tmp_path / "out", render=FakeRender(), tts_mode="mock")
    return json.loads((tmp_path / "out" / "props.json").read_text(encoding="utf-8"))


def test_scene_props_carry_v4_shape_only_for_v4(tmp_path):
    scene = {"template": "explain_lines", "bullets": ["가나다", "라마바", "사아자"], "layout_version": 4, "v4_shape": {"kind": "bento"}}
    assert _props(tmp_path / "a", scene)["v4Shape"] == {"kind": "bento"}
    assert "v4Shape" not in _props(tmp_path / "b", {**scene, "layout_version": 3})
    assert "v4Shape" not in _props(tmp_path / "c", {**scene, "v4_shape": {"kind": "nope"}})  # 틀린 값은 무시 (렌더하지 못하게 막지 않는다)
    assert "v4Shape" not in _props(tmp_path / "d", {k: v for k, v in scene.items() if k != "v4_shape"})  # 옛 작업: 키 없음, props 예전과 같음


def test_pptx_export_ignores_v4_shape(tmp_path):
    """PPT 내보내기(scenes_to_pptx)는 v4_shape 키가 있어도 그대로 만든다 (layout_version·v4_shape 를 보지 않는다)."""
    from pipeline.scenes_to_pptx import build_pptx

    sc = {"title": "제목", "template": "explain_lines", "bullets": ["가나다", "라마바"], "script": "{{e1}}가. {{e2}}나.", "theme": "navy",
          "layout_version": 4, "v4_shape": {"kind": "columns"}}  # fmt: skip
    build_pptx([sc], tmp_path / "out.pptx")
    assert (tmp_path / "out.pptx").stat().st_size > 0

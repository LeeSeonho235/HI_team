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


def _shape_list(sc: dict) -> list:
    v = sc["v4_shape"]
    return [v["kind"], *([v["variant"]] if "variant" in v else [])]


@pytest.mark.parametrize("case", CASES["group_cases"], ids=[c["id"] for c in CASES["group_cases"]])
def test_group_cases_from_shared_table(case):
    scenes = [{**sc, "layout_version": 4} for sc in case["scenes"]]
    warns = vs.assign_shapes(scenes)
    assert [_shape_list(sc) for sc in scenes] == case["expect"]
    assert [[w["scene"], w["code"]] for w in warns] == case["warnings"]


def test_every_shape_has_a_group_except_cover():
    shapes = [(k, v) for k in vs.KINDS for v in (vs.VARIANTS.get(k) or (None,))]
    assert {s for s in shapes if s[0] != "cover"} == set(vs.SHAPE_GROUP)
    assert set(vs.SHAPE_GROUP.values()) == set(vs.GROUPS)
    assert vs.group({"kind": "cover"}) is None and vs.group({"kind": "timeline"}) is None and vs.group("bento") is None
    assert vs.group({"kind": "fanout", "variant": "left"}) == "rows" and vs.group({"kind": "fanout", "variant": "top"}) == "cards"


def test_group_rule_beats_same_kind_rule():
    """같은 그룹 연속을 같은 모양 연속보다 먼저 피한다: 피할 수 없는 그룹 반복이면 그 안에서 다른 모양을 고른다."""
    table = {"template": "explain_table", "label": "01 · 가", "bullets": ["가", "나"], "columns": ["항목", "설명"],
             "texts": [["가", "설명 가"], ["나", "설명 나"]], "layout_version": 4}  # fmt: skip
    scenes = [table, _lines(n=2), dict(table)]
    warns = vs.assign_shapes(scenes)
    assert [vs.group(sc["v4_shape"]) for sc in scenes] == ["rows", "cards", "rows"] and warns == []
    flows = [{"template": "explain_flow", "label": "02 · 가", "bullets": ["가", "나"], "layout_version": 4}, dict(table)]
    vs.assign_shapes(flows)
    assert flows[0]["v4_shape"] == {"kind": "timeline", "variant": "horizontal"}  # 규칙은 vertical(줄)인데 표(줄) 앞이라 가로(카드)


def test_refit_avoids_neighbor_groups():
    table = {"template": "explain_table", "label": "01 · 가", "bullets": ["가", "나"], "columns": ["항목", "설명"],
             "texts": [["가", "설명 가"], ["나", "설명 나"]], "layout_version": 4}  # fmt: skip
    scenes = [table, _lines(), {"template": "explain_contrast", "label": "01 · 가", "bullets": ["가", "나"], "layout_version": 4}]
    vs.assign_shapes(scenes)
    scenes[1]["bullets"] = ["가", "나", "다", "라"]  # 4항목: 저장된 columns 는 아직 그릴 수 있다 -> 그대로
    scenes[1]["v4_shape"] = {"kind": "nope"}  # 저장값이 틀려 다시 고른다
    assert vs.refit_shape(scenes, 1) is True
    assert scenes[1]["v4_shape"]["kind"] in ("bento", "columns", "list_red")  # 이웃이 줄(표)·카드(비교)라 어느 쪽이든 한쪽과 같은 그룹
    scenes[2] = {"template": "explain_callout", "bullets": ["가"], "badge": "핵심", "layout_version": 4, "v4_shape": {"kind": "callout"}}
    scenes[1]["v4_shape"] = {"kind": "nope"}
    vs.refit_shape(scenes, 1)
    assert vs.group(scenes[1]["v4_shape"]) == "cards"  # 이웃: 줄(표)·가운데(강조) -> 카드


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
    want = [{"scene": 2, "code": "v4_shape_repeat", "shape": {"kind": "callout"}, "group": "center"}]
    assert vs.assign_shapes(callouts) == want  # 후보가 하나뿐이면 경고만
    assert vs.shape_repeats(callouts) == want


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


def test_donut_first_and_old_shapes_stay_candidates():
    """합계 100% 비율: 도넛이 첫 후보, 도넛 전에 저장된 모양(막대·목록·표)도 계속 후보라 refit_shape 가 바꾸지 않는다."""
    lines = {"template": "explain_lines", "label": "01 · 가", "bullets": ["대본 작성 45%", "음성 만들기 35%", "화면 다듬기 20%"], "layout_version": 4}
    assert vs.candidates(lines) == [{"kind": "donut_chart"}, {"kind": "bar_chart"}]
    half = {**lines, "bullets": ["온라인 수업 50%", "오프라인 실습 50%"]}
    assert vs.candidates(half) == [{"kind": "donut_chart"}, {"kind": "list_red"}, {"kind": "columns"}, {"kind": "bento"}]
    table = {"template": "explain_table", "label": "01 · 가", "bullets": ["온라인 학습", "오프라인 실습"], "columns": ["구분", "비중"],
             "texts": [["65%"], ["35%"]], "layout_version": 4}  # fmt: skip
    assert vs.candidates(table) == [{"kind": "donut_chart"}, {"kind": "bar_chart"}]
    assert vs.candidates({**table, "texts": [["50%"], ["50%"]]}) == [{"kind": "donut_chart"}, {"kind": "table"}]
    assert vs.candidates({**lines, "bullets": ["만족도 개선 60%", "시간 단축 30%", "재사용률 20%"]}) == [{"kind": "bar_chart"}]  # 합계 110
    assert vs.candidates({**lines, "preview": True})[0] == {"kind": "list_red"}  # 목차 미리 보기는 수치를 보지 않는다
    for sc, old in ((lines, "bar_chart"), (half, "list_red"), (table, "bar_chart"), ({**table, "texts": [["50%"], ["50%"]]}, "table")):
        scenes = [{**sc, "v4_shape": {"kind": old}}]
        assert vs.refit_shape(scenes, 0) is False and scenes[0]["v4_shape"] == {"kind": old}
    assert vs.valid({"kind": "donut_chart"}) and vs.group({"kind": "donut_chart"}) == "chart"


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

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


def test_line_units_are_metric_units():
    """꺾은선 수치 단위 목록은 기존 METRIC_RE 의 단위 목록 그대로다 (따로 적어 두었으므로 어긋나지 않게)."""
    assert f"({vs.LINE_UNITS})" in vs.METRIC_RE.pattern


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("1분기 12건", ("quarter", 1, "1분기", 12.0, "12", "건", "")),
        ("1분기에는 문의 12건", ("quarter", 1, "1분기", 12.0, "12", "건", "문의")),
        ("1분기 - 12건", ("quarter", 1, "1분기", 12.0, "12", "건", "")),  # 띄어 쓴 줄표는 구분 기호
        ("12월 180명", ("month", 12, "12월", 180.0, "180", "명", "")),
        ("2024년 매출 1,250,000원", ("year", 2024, "2024년", 1250000.0, "1,250,000", "원", "매출")),
        ("2024년도 5건", ("year", 2024, "2024년도", 5.0, "5", "건", "")),
        ("1주차 3.5시간", ("week", 1, "1주차", 3.5, "3.5", "시간", "")),
        ("2주 차 4시간", ("week", 2, "2주 차", 4.0, "4", "시간", "")),
        ("1일차 40명", ("day", 1, "1일차", 40.0, "40", "명", "")),
        ("3회차 0명", ("round", 3, "3회차", 0.0, "0", "명", "")),  # 0 도 그릴 수 있다 (세로축이 0부터)
        ("1분기12건", None),  # 시기 바로 뒤에 숫자가 붙으면 시기로 보지 않는다
        ("1월10일", None),
        ("1단계 12건", None),  # 순서는 시기가 아니다
        ("13월 5건", None),
        ("5분기 5건", None),
        ("1주 5건", None),  # "주차" 가 아니면 기간
        ("1월 10일", None),  # 월 + 일 = 날짜
        ("1월 2주", None),
        ("1주차 3단계", None),  # 단계는 수치가 아니다
        ("1월 -3%", None),  # 부호를 버리고 읽지 않는다
        ("1월 +3%", None),
        ("1분기 문의 12건 해결 10건", None),  # 숫자 두 개
        ("2024년 3월 5건", None),  # 연도 뒤 나머지에 숫자 두 개 (복합 시기는 지금 규칙)
        ("1분기 12", None),  # 단위 없음
        ("문의 1분기 12건", None),  # 시기가 맨 앞이 아니다
    ],
)
def test_period_point_reads_period_first(text, want):
    p = vs._period_point(text)
    got = None if p is None else (p["kind"], p["order"], p["label"], p["value"], p["num"], p["unit"], p["caption"])
    assert got == want


def test_existing_metric_reading_is_unchanged():
    """기존 수치 읽기(_metric)는 그대로: "1분기"의 "1분", "1주차"의 "1주"를 수치로 읽어 둘이 되면 포기, 연도가 있으면 포기."""
    assert vs._metric("1분기 12건") is None and vs._metric("1주차 3시간") is None and vs._metric("2024년 1,200명") is None
    assert vs._metric("1월 120명") == {"value": 120.0, "unit": "명"}  # "1월" 은 캡션 (월은 수치 단위가 아니다)


def test_line_first_and_old_shapes_stay_candidates():
    """시기별 수치: 꺾은선이 첫 후보, 꺾은선 전에 저장된 모양(막대·카드·표)도 계속 후보라 refit_shape 가 바꾸지 않는다."""
    quarters = {"template": "explain_lines", "label": "01 · 가", "bullets": ["1분기 12건", "2분기 18건", "3분기 15건", "4분기 31건"], "layout_version": 4}
    assert vs.candidates(quarters) == [{"kind": "line_chart"}, {"kind": "bento"}, {"kind": "list_red"}, {"kind": "columns"}]
    months = {**quarters, "bullets": ["1월 120명", "2월 150명", "3월 180명"]}
    assert vs.candidates(months) == [{"kind": "line_chart"}, {"kind": "bar_chart"}]
    table = {"template": "explain_table", "label": "01 · 가", "bullets": ["1분기", "2분기", "3분기"], "columns": ["구분", "건수"],
             "texts": [["고객 문의", "12건"], ["고객 문의", "18건"], ["고객 문의", "15건"]], "layout_version": 4}  # fmt: skip
    assert vs.candidates(table) == [{"kind": "line_chart"}, {"kind": "bar_chart"}]
    # 합계 100% 이면 도넛이 먼저이고 꺾은선은 후보가 아니다 (도넛 조건은 지금 그대로)
    assert vs.candidates({**months, "bullets": ["1월 30%", "2월 30%", "3월 40%"]}) == [{"kind": "donut_chart"}, {"kind": "bar_chart"}]
    for sc, old in ((quarters, "bento"), (quarters, "columns"), (months, "bar_chart"), (table, "bar_chart")):
        scenes = [{**sc, "v4_shape": {"kind": old}}]
        assert vs.refit_shape(scenes, 0) is False and scenes[0]["v4_shape"] == {"kind": old}
    assert vs.valid({"kind": "line_chart"}) and vs.group({"kind": "line_chart"}) == "chart"
    # 저장된 꺾은선인데 글을 고쳐 더 그릴 수 없으면 그 장면만 다시 고른다
    scenes = [{**quarters, "bullets": ["가", "나", "다", "라"], "v4_shape": {"kind": "line_chart"}}]
    assert vs.refit_shape(scenes, 0) is True and scenes[0]["v4_shape"] == {"kind": "bento"}


def test_table_line_needs_period_row_names_and_same_note():
    """표: 행 이름이 시기 그 자체, 값은 마지막 칸 (서버 계약의 2열 표는 행마다 [설명, 값]). 설명 칸은 모든 행에서 같거나 비어 있어야 한다."""
    table = {"template": "explain_table", "bullets": ["1분기", "2분기", "3분기"], "columns": ["구분", "건수"],
             "texts": [["고객 문의", "12건"], ["고객 문의", "18건"], ["고객 문의", "15건"]]}  # fmt: skip
    assert [p["value"] for p in vs._table_period_series(table)] == [12.0, 18.0, 15.0]
    assert vs._table_period_series({**table, "texts": [["", "12건"], ["", "18건"], ["", "15건"]]}) is not None  # 빈 설명
    assert vs._table_period_series({**table, "texts": [["12건"], ["18건"], ["15건"]]}) is not None  # 값 칸만 (adapter 가 읽는 모양)
    assert vs._table_period_series({**table, "bullets": ["1분기 실적", "2분기 실적", "3분기 실적"]}) is None  # 행 이름이 시기 그 자체가 아니다
    assert vs._table_period_series({**table, "texts": [["신제품", "12건"], ["휴가철", "18건"], ["연말", "15건"]]}) is None  # 행마다 다른 설명
    assert vs._table_period_series({**table, "texts": [["12건", "x"], ["18건", "y"], ["15건", "z"]]}) is None  # 값이 둘째 칸이 아니다
    assert vs._table_period_series({**table, "bullets": ["1월", "2월", "3월"], "texts": [["마감", "10일"], ["마감", "12일"], ["마감", "15일"]]}) is None  # 날짜
    assert vs._table_period_series({**table, "texts": [["가", "12건", "x"], ["가", "18건", "y"], ["가", "15건", "z"]]}) is None  # 3칸 표
    assert vs._table_period_series({**table, "bullets": ["1분기", "2분기"], "texts": [["가", "12건"], ["가", "18건"]]}) is None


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

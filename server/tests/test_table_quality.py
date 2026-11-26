"""표 품질 (fix/table-quality): 문서 흐름의 글 칸 표(texts), 같은 값 표 거절, 수치어 열 경고, 평평한 texts 보정.
같은 값 표 거절은 문서 흐름(check_scene)에만 있고 공용 계약(check_explainer, scene.validate_input)은 그대로인지도 본다. 실제 API 호출 없음."""

import json

import pytest

from media.explainer import check_explainer
from pipeline import outline_to_scenes as ots
from pipeline.outline_to_scenes import check_scene, table_problems, table_warnings
from pipeline.scene import validate_input

HAY = "영상 한 편에는 최대 12장면까지 넣을 수 있습니다. 수정은 5번까지, 한 계정당 하루에 3편만 제작할 수 있습니다."
ROWS = ["영상 한 편", "수정", "하루 제작"]


def table(**kw) -> dict:
    return {"role": "body", "points": ["S1.P1"], "template": "explain_table", "title": "영상 제작 한도", "bullets": ROWS, **kw}


def response(sc: dict) -> dict:
    return {"scenes": [
        {"role": "intro", "points": [], "template": "explain_lines", "title": "도입", "bullets": ["하나"]},
        sc,
        {"role": "outro", "points": [], "template": "explain_lines", "title": "정리", "bullets": ["둘"]},
    ]}


# ---------------------------------------------------------------- table_problems / table_warnings


@pytest.mark.parametrize("cells", [
    [["check", "check"], ["check", "check"], ["check", "check"]],
    [["none", "none"], ["none", "none"], ["none", "none"]],
    [["x", "x"], ["x", "x"], ["x", "x"]],
])
def test_all_same_marks_is_a_problem(cells):
    assert table_problems(table(columns=["가", "나"], cells=cells))


@pytest.mark.parametrize("cells", [
    [["check", "none"], ["check", "none"], ["check", "none"]],  # 2:30 작업의 표: 열마다 다르니 거절하지 않는다 (수치어 열 경고로 잡는다)
    [["check", "x"], ["x", "check"], ["check", "check"]],
])
def test_mixed_marks_pass(cells):
    assert table_problems(table(columns=["가", "나"], cells=cells)) == []


def test_texts_table_and_other_templates_pass():
    assert table_problems(table(columns=["지금", "나중"], texts=[["12장면", "12장면"], ["5번", "5번"], ["3편", "3편"]])) == []
    assert table_problems({"template": "explain_lines", "bullets": ["하나"]}) == []


def test_number_word_columns_with_marks_warn_only():
    sc = table(columns=["최대", "단위"], cells=[["check", "none"], ["check", "none"], ["check", "none"]])
    assert table_warnings(sc) == [{"code": "table_number_columns", "columns": ["최대", "단위"]}]
    assert table_warnings(table(columns=["지금", "나중"], cells=sc["cells"])) == []
    assert table_warnings({**sc, "texts": [["12장면", "-"]] * 3}) == []  # 글 칸 표는 숫자가 이미 글로 나온다


# ---------------------------------------------------------------- check_scene (문서 흐름)


def test_check_scene_rejects_all_same_table_as_contract():
    chk = check_scene(table(columns=["현재 한도", "조정 후"], cells=[["check", "check"]] * 3), HAY)
    assert chk.scene is None and chk.violations[0]["code"] == "contract"
    assert "texts" in chk.violations[0]["detail"]  # 재요청 글에 고치는 방법이 들어간다


def test_check_scene_keeps_texts_table_with_numbers():
    chk = check_scene(table(columns=["지금", "도입 후"], texts=[["12장면", "조정"], ["5번", "조정"], ["3편", "조정"]]), HAY)
    assert chk.violations == [] and chk.scene["texts"][0] == ["12장면", "조정"] and "cells" not in chk.scene


def test_check_scene_grounds_numbers_in_texts():
    chk = check_scene(table(columns=["지금", "도입 후"], texts=[["15장면", "조정"], ["5번", "조정"], ["3편", "조정"]]), HAY)
    assert chk.violations[0]["code"] == "ungrounded" and chk.violations[0]["words"][0].startswith("15")  # 근거에 없는 숫자


def test_check_scene_prefers_texts_when_both_given():
    chk = check_scene(table(columns=["지금", "도입 후"], cells=[["check", "x"]] * 3, texts=[["12장면", "조정"], ["5번", "조정"], ["3편", "조정"]]), HAY)
    assert chk.scene is not None and "cells" not in chk.scene and chk.scene["texts"]
    assert {"code": "field_dropped", "field": "cells"} in chk.warnings


def test_check_scene_mixed_mark_table_with_number_columns_passes_with_warning():
    chk = check_scene(table(columns=["최대", "단위"], cells=[["check", "none"]] * 3), HAY)
    assert chk.scene is not None and {"code": "table_number_columns", "columns": ["최대", "단위"]} in chk.warnings


def test_one_column_table_is_still_a_contract_violation():
    chk = check_scene(table(columns=["현재 한도"], texts=[["12장면"], ["5번"], ["3편"]]), HAY)
    assert chk.scene is None and "2~4" in chk.violations[0]["detail"]


# ---------------------------------------------------------------- 응답 스키마: texts, 평평한 목록 보정


def test_scene_out_accepts_texts_and_raw_drops_missing_texts():
    out = ots.ScenesOut.model_validate(response(table(columns=["지금", "도입 후"], texts=[["12장면", "조정"]] * 3)))
    assert out.scenes[1].texts == [["12장면", "조정"]] * 3
    assert ots._raw(out.scenes[1])["texts"] == [["12장면", "조정"]] * 3
    assert "texts" not in ots._raw(out.scenes[0])  # 쓰지 않는 장면의 재요청 글(이전 응답)은 예전과 같다
    assert "labels" not in ots._raw(out.scenes[0])


def test_flat_texts_are_reshaped_without_changing_values(caplog):
    flat = ["12장면", "조정", "5번", "조정", "3편", "조정"]
    with caplog.at_level("INFO", logger="pipeline.outline_to_scenes"):
        out = ots.ScenesOut.model_validate(response(table(columns=["지금", "도입 후"], texts=flat)))
    assert out.scenes[1].texts == [["12장면", "조정"], ["5번", "조정"], ["3편", "조정"]]
    assert any("texts reshaped" in r.getMessage() for r in caplog.records)


def test_nested_texts_and_cells_pass_unchanged():
    nested_t = [["12장면", "조정"], ["5번", "조정"], ["3편", "조정"]]
    nested_c = [["check", "x"], ["x", "check"], ["check", "check"]]
    for sc in (table(columns=["가", "나"], texts=nested_t), table(columns=["가", "나"], cells=nested_c)):
        resp = response(sc)
        assert ots.reshape_table_cells(resp) is resp


def test_flat_cells_still_reshaped_and_wrong_length_texts_left_for_validation():
    out = ots.ScenesOut.model_validate(response(table(columns=["가", "나"], cells=["check", "x", "x", "check", "none", "check"])))
    assert out.scenes[1].cells == [["check", "x"], ["x", "check"], ["none", "check"]]
    with pytest.raises(Exception) as ei:
        ots.ScenesOut.model_validate(response(table(columns=["가", "나"], texts=["12장면", "조정", "5번"])))
    assert "texts" in str(ei.value)


def test_retry_prompt_shows_nested_example_for_texts_path(tmp_path):
    sec = ots.load_prompt_sections()
    assert "texts" in sec["violation:invalid_cells"]


def test_prompt_has_texts_example_and_rules():
    text = ots.PROMPT_PATH.read_text(encoding="utf-8")
    assert "texts [[" in text  # 글 칸 표 예시가 있다 (cells 예시만 있으면 체크 표로 쏠린다)
    assert "비교 기준이 하나뿐이면 explain_table 대신 explain_lines" in text
    assert "모든 칸이 같은 값인 표" in text
    assert "기업 도입 후" not in text  # 특정 원문 문구를 박지 않는다


# ---------------------------------------------------------------- 공용 계약은 그대로 (기존 영상·장면 수정 경로)


def test_shared_contract_still_accepts_all_same_mark_table():
    data = {"title": "영상 제작 한도", "bullets": ROWS, "columns": ["현재 한도", "조정 후"], "cells": [["check", "check"]] * 3}
    assert check_explainer("explain_table", data).error is None  # 이미 만든 영상의 같은 값 표도 수정·재렌더가 막히지 않는다
    validate_input({**data, "template": "explain_table", "script": "{{e1}}하나, {{e2}}둘, {{e3}}셋이에요."})


def test_edit_path_accepts_texts_table():
    scene_out = {"template": "explain_table", "title": "영상 제작 한도", "bullets": ROWS, "columns": ["지금", "도입 후"],
                 "texts": [["12장면", "조정"], ["5번", "조정"], ["3편", "조정"]]}
    validate_input({**scene_out, "script": "{{e1}}12장면, {{e2}}5번, {{e3}}3편이에요."})  # edit_scene.check_script 가 마지막에 부르는 검사
    assert json.loads(json.dumps(check_explainer("explain_table", scene_out).fields))["texts"] == scene_out["texts"]

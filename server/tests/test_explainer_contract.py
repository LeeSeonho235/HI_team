"""설명형 5종 계약: 항목 수, 추가 필드, 줄 수 한도, 아이콘·밑줄 경고, 다른 템플릿의 설명형 키 거절, scene props."""

import json
from pathlib import Path

import pytest

from media import templates as t
from media.explainer import check_explainer, foreign_keys, icon_names
from pipeline import scene
from pipeline.scene import SceneInputError, run_scene, validate_input

REPO = Path(__file__).resolve().parents[2]
EXAMPLE = REPO / "samples" / "explainer_example.json"

BASE = {
    "explain_lines": {"bullets": ["API는 프로그램끼리 주고받는 창구예요"]},
    "explain_fanout": {"hub": "API 요청", "bullets": ["메서드", "주소"]},
    "explain_table": {"columns": ["가능", "불가"], "bullets": ["행 하나", "행 둘"], "cells": [["check", "x"], ["none", "check"]]},
    "explain_flow": {"bullets": ["요청", "응답"]},
    "explain_callout": {"badge": "주의", "bullets": ["키는 비밀번호처럼 다뤄요"]},
    "explain_contrast": {"bullets": ["모니터에 비밀번호 메모를 붙여 둔다", "회사 비밀번호 관리 도구에 저장한다"]},
    "explain_checklist": {"bullets": ["안건을 정리했는지 확인한다", "자료를 미리 공유했는지 확인한다", "회의실을 예약했는지 확인한다"]},
}


def sc(template, **kw):
    return {"title": "제목", "template": template, **BASE[template], **kw}


def check(template, **kw):
    return check_explainer(template, sc(template, **kw))


@pytest.mark.parametrize(
    ("template", "n", "ok"),
    [
        ("explain_lines", 0, False), ("explain_lines", 1, True), ("explain_lines", 4, True), ("explain_lines", 5, False),
        ("explain_fanout", 1, False), ("explain_fanout", 2, True), ("explain_fanout", 4, True), ("explain_fanout", 5, False),
        ("explain_table", 1, False), ("explain_table", 4, True), ("explain_table", 5, False),
        ("explain_flow", 1, False), ("explain_flow", 2, True), ("explain_flow", 5, False),
        ("explain_callout", 0, False), ("explain_callout", 2, True), ("explain_callout", 3, False),
        ("explain_contrast", 1, False), ("explain_contrast", 2, True), ("explain_contrast", 3, False),
        ("explain_checklist", 2, False), ("explain_checklist", 3, True), ("explain_checklist", 5, True), ("explain_checklist", 6, False),
    ],
)  # fmt: skip
def test_item_counts_and_no_image(template, n, ok):
    assert (t.check_shape(template, n, False) is None) is ok
    assert t.check_shape(template, max(n, 1), True) is not None


def test_registry():
    assert t.EXPLAINER_TEMPLATES == ("explain_lines", "explain_fanout", "explain_table", "explain_flow", "explain_callout",
                                     "explain_contrast", "explain_checklist")
    assert set(t.EXPLAINER_TEMPLATES) <= t.RENDERABLE and t.MAX_ITEMS == 4  # 2026-11-07: explain_checklist(최대 5)는 MAX_ITEMS 에 넣지 않는다
    assert t.EXPLAINER_DEFAULT_THEME == "navy" and t.EXPLAINER_DEFAULT_THEME in t.PALETTE_IDS
    assert t.expected_markers(3) == ["e1", "e2", "e3"]  # 마커 수 = bullets 개수 (hub·badge·columns 는 마커 없음)
    assert len(icon_names()) == 271 and {"key", "server", "triangle-alert"} <= icon_names()


@pytest.mark.parametrize("template", t.EXPLAINER_TEMPLATES)
def test_minimal_scene_passes(template):
    res = check(template)
    assert res.error is None and res.warnings == []


@pytest.mark.parametrize(
    ("template", "kw", "needle"),
    [
        ("explain_fanout", {"hub": " "}, "'hub'"),
        ("explain_callout", {"badge": None}, "'badge'"),
        ("explain_table", {"columns": ["가능", ""]}, "'columns'"),
        ("explain_table", {"columns": ["가", "나", "다", "라", "마"], "cells": [["x"] * 5] * 2}, "columns 는 2~4개"),
        ("explain_table", {"cells": [["check"], ["x", "x"]]}, "cells 는 2행 x 2열"),
        ("explain_table", {"cells": [["yes", "x"], ["x", "x"]]}, "cells 는"),
        ("explain_callout", {"tone": "danger"}, "'tone'"),
        ("explain_lines", {"tones": ["loud"]}, "'tones'"),
        ("explain_lines", {"icons": ["key", "lock"]}, "같은 길이"),
        ("explain_lines", {"icons": [3]}, "icons[0]"),
        ("explain_lines", {"slideIn": "yes"}, "'slideIn'"),
        ("explain_lines", {"hub": "중심"}, "받지 않는 필드: hub"),
        ("explain_flow", {"marks": ["요청", None]}, "받지 않는 필드: marks"),
    ],
)  # fmt: skip
def test_contract_violations(template, kw, needle):
    err = check(template, **kw).error
    assert err and needle in err, err


@pytest.mark.parametrize(
    ("template", "kw"),
    [
        ("explain_lines", {"bullets": ["가" * 65, "가" * 64, "가" * 32, "가" * 32]}),  # 합계 7줄
        ("explain_fanout", {"hub": "관계형데이터베이스관리체계"}),  # 42px 한 줄 초과
        ("explain_fanout", {"bullets": ["가" * 17, "지도"]}),
        ("explain_table", {"bullets": ["가" * 16, "지도"]}),
        ("explain_table", {"columns": ["가" * 10, "나"]}),
        ("explain_flow", {"bullets": ["가" * 13, "나"]}),
        ("explain_callout", {"badge": "가" * 13}),
        ("explain_callout", {"bullets": ["가" * 65, "가"]}),
        ("explain_lines", {"title": "가" * 31}),  # 제목 한 줄(60px, 26.7em) 초과
    ],
)
def test_text_budget_rejects_at_smallest_step(template, kw):
    assert check(template, **kw).error is not None


def test_text_budget_accepts_long_sentences_beyond_15_chars():
    assert check("explain_lines", bullets=["가" * 64, "가" * 64, "가" * 32, "가" * 32]).error is None
    assert check("explain_lines", title="가" * 30).error is None


def test_unknown_icon_becomes_null_with_warning():
    res = check("explain_flow", icons=["server", "not-an-icon"])
    assert res.error is None
    assert res.fields["icons"] == ["server", None]
    assert res.warnings == [{"code": "icon_unknown", "field": "icons", "index": 1, "value": "not-an-icon"}]
    res = check("explain_flow", icons=["", None])  # 빈 값과 null 은 경고 없이 아이콘 없음
    assert res.fields["icons"] == [None, None] and res.warnings == []


def test_bad_mark_becomes_null_with_warning():
    res = check("explain_callout", bullets=["키는 비밀번호처럼 다뤄요", "공유하지 마세요"], marks=["비밀번호", "없는 말"])
    assert res.fields["marks"] == ["비밀번호", None]
    assert res.warnings == [{"code": "mark_dropped", "field": "marks", "index": 1}]
    res = check("explain_lines", marks=["가" * 13])  # 12자 초과
    assert res.fields["marks"] == [None] and res.warnings[0]["code"] == "mark_dropped"


def test_fields_are_normalized_in_fixed_order():
    res = check("explain_callout", marks=[None], tone="warn", badge=" 주의 ")
    assert list(res.fields) == ["badge", "tone", "marks"] and res.fields["badge"] == "주의"


def test_other_templates_reject_explainer_keys():
    assert foreign_keys("title_bullets", {"hub": "x", "slideIn": True}) == ["hub", "slideIn"]
    base = {"title": "제목", "script": "{{e1}}하나예요.", "bullets": ["하나"]}
    with pytest.raises(SceneInputError, match="받지 않는 필드: icons"):
        validate_input({**base, "icons": ["key"]})
    validate_input(base)  # 설명형 키가 없으면 그대로


# ---------------------------------------------------------------- scene props


def fake_render(props_path, public_dir, out_mp4):
    out_mp4.write_bytes(b"")


def _scene(tmp_path, data):
    p = tmp_path / "in.json"
    p.write_text(json.dumps({"script": "{{e1}}첫 문장을 풀어 볼게요. {{e2}}둘째도요.", "voice_id": "mock", **data}, ensure_ascii=False))
    res = run_scene(p, tmp_path / "out", render=fake_render)
    return json.loads((tmp_path / "out/props.json").read_text(encoding="utf-8")), res


def test_explainer_props_defaults_navy_and_no_slide(tmp_path):
    props, res = _scene(tmp_path, sc("explain_flow", icons=["server", "nope"]))
    assert list(props) == ["template", "title", "theme", "bullets", "icons", "audioSrc", "durationInSeconds",
                           "slideIn", "slideOut", "cues"]  # fmt: skip
    assert props["theme"] == "navy" and props["icons"] == ["server", None]
    assert props["slideIn"] is False and props["slideOut"] is False  # 씬 하나만 렌더하면 이웃이 없다
    assert any(w.startswith("icon_unknown: icons[1]") for w in res["warnings"])


def test_explainer_props_keep_given_theme_and_slide(tmp_path):
    props, _ = _scene(tmp_path, sc("explain_table", theme="teal", slideIn=True, tones=["warn", "normal"]))
    assert props["theme"] == "teal" and props["slideIn"] is True and props["slideOut"] is False
    assert [k for k in props if k in ("columns", "cells", "tones")] == ["columns", "cells", "tones"]


def test_non_explainer_props_have_no_new_keys(tmp_path):
    props, _ = _scene(tmp_path, {"title": "제목", "bullets": ["하나", "둘"]})
    assert list(props) == ["template", "title", "bullets", "audioSrc", "durationInSeconds", "cues"]


def test_all_explainers_pass_the_renderer_gate():
    for name in t.EXPLAINER_TEMPLATES:
        scene.check_renderable(scene.remotion_render, name)


def test_example_file_is_valid_and_covers_all_five():
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    names = [s["template"] for s in data["scenes"]]
    # 2026-11-07: explain_checklist 는 이 샘플(이미 8장면)이 아니라 samples/explainer_checklist_example.json 에 있다 (test_explain_checklist.py)
    assert set(t.EXPLAINER_TEMPLATES) - {"explain_checklist"} <= set(names) and "section_title" in names and 6 <= len(names) <= 8
    assert {s["theme"] for s in data["scenes"]} == {"navy"}
    for s in data["scenes"]:
        if s["template"] in t.EXPLAINER_TEMPLATES:
            res = check_explainer(s["template"], s)
            assert res.error is None and res.warnings == [], (s["title"], res)

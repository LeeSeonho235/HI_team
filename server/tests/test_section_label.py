"""섹션 라벨 (배치 버전 3): 문서 흐름 본문 장면에만 기존 필드 label = "02 · 섹션 제목". 도입·정리는 없음. 실제 API 호출 없음."""

import json

from media.templates import LAYOUT_VERSION_DOC, MAX_LABEL_CHARS
from pipeline.outline_to_scenes import section_label
from tests.test_layout_version import props_of
from tests.test_outline_to_scenes import sources_path  # noqa: F401  (fixture)
from tests.test_outline_to_video import outline_path, run  # noqa: F401  (fixture)


def test_section_label_format():
    assert section_label(0, "사용 제한") == "01 · 사용 제한"
    assert section_label(11, " 상업 이용 ") == "12 · 상업 이용"
    assert section_label(0, "") is None


def test_section_label_length_limit():
    fits = "가" * (MAX_LABEL_CHARS - len("01 · "))
    assert section_label(0, fits) == f"01 · {fits}"
    assert section_label(0, fits + "가") is None  # 40자를 넘으면 생략


def test_section_label_off_below_version_3():
    # 되돌리기(LAYOUT_VERSION_DOC = 2)면 라벨도 넣지 않아 장면 입력이 예전과 같다
    assert section_label(0, "사용 제한", version=2) is None
    assert section_label(0, "사용 제한", version=3) == "01 · 사용 제한"


def test_doc_flow_body_scenes_have_section_label(tmp_path, outline_path, sources_path):  # noqa: F811
    assert LAYOUT_VERSION_DOC == 4
    run(tmp_path, outline_path, sources_path)
    out = tmp_path / "out"
    scenes = json.loads((out / "1_scenes" / "scenes_input.json").read_text())["scenes"]
    outline = json.loads(outline_path.read_text())
    titles = [s["title"] for s in outline["sections"]]
    bodies = [s for s in scenes if s["role"] == "body"]
    assert bodies
    for s in scenes:
        if s["role"] == "body":
            assert s["label"] == f"{titles.index(s['section']) + 1:02d} · {s['section']}"
        else:
            assert "label" not in s
    script = json.loads((out / "2_script" / "scenes.json").read_text())["scenes"]
    assert [s.get("label") for s in script] == [s.get("label") for s in scenes]
    props = props_of(out / "3_lecture")
    assert [p.get("label") for p in props] == [s.get("label") for s in scenes]


def test_script_prompts_ignore_label():
    from pipeline.script_gen import build_prompts, validate_slides

    raw = {"section": "섹션", "title": "제목", "template": "explain_lines", "bullets": ["가나다", "라마바"], "role": "body", "target_chars": 120}
    a = validate_slides({"scenes": [raw]})[0]
    b = validate_slides({"scenes": [{**raw, "label": "01 · 섹션"}]})[0]
    assert b["label"] == "01 · 섹션" and "label" not in a
    assert build_prompts(a) == build_prompts(b)  # 대본 프롬프트(=LLM 캐시 키)는 그대로

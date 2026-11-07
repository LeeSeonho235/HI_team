"""설명형 장면의 대본 생성: 입력 전달, 프롬프트 섹션, mock 대본, --dry-run, lecture 의 slideIn·slideOut."""

import json
from pathlib import Path

import pytest

from media.cues import parse_markers
from media.templates import EXPLAINER_TEMPLATES
from pipeline import lecture
from pipeline import script_gen as sg
from pipeline.lecture import run_lecture, slide_flags
from providers.tts.mock import MockTTS

REPO = Path(__file__).resolve().parents[2]
EXAMPLE = REPO / "samples" / "explainer_example.json"


def example_scenes():
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))["scenes"]


CHECKLIST_EXAMPLE = REPO / "samples" / "explainer_checklist_example.json"  # 2026-11-07: explain_checklist 장면은 별도 샘플 파일에 있다


def by_template(name):
    scenes = example_scenes() + json.loads(CHECKLIST_EXAMPLE.read_text(encoding="utf-8"))["scenes"]
    return next(s for s in scenes if s["template"] == name)


def test_validate_passes_explainer_fields_and_skips_15_char_limit():
    sc = sg.validate_slides({"scenes": [by_template("explain_callout")]})[0]
    assert sc["badge"] == "주의" and sc["tone"] == "warn" and sc["marks"] == ["비밀번호", "그대로 붙여 넣지"]
    assert len(sc["bullets"][0]) > 15
    with pytest.raises(sg.ScriptInputError, match="받지 않는 필드: hub"):
        sg.validate_slides({"scenes": [{"section": "S", "title": "T", "bullets": ["하나"], "hub": "x"}]})


def test_validate_reports_warnings_and_nulls():
    raw = {**by_template("explain_flow"), "icons": ["smartphone", "no-such-icon", "server"]}
    warnings: list[dict] = []
    sc = sg.validate_slides({"scenes": [raw]}, warnings)[0]
    assert sc["icons"] == ["smartphone", None, "server"]
    assert warnings == [{"scene_index": 0, "code": "icon_unknown", "field": "icons", "index": 1, "value": "no-such-icon"}]


@pytest.mark.parametrize("template", EXPLAINER_TEMPLATES)
def test_prompt_uses_explainer_sections_and_common_marker_rules(template):
    sec = sg._load_prompt_sections()
    sc = sg.validate_slides({"scenes": [by_template(template)]})[0]
    system, user = sg.build_prompts(sc)
    assert sec[f"screen:{template}"].split("{{")[0][:20] in system
    assert sec[f"markers:{template}"].splitlines()[1].strip() in system
    for line in sec["markers:explain_common"].splitlines():
        assert line.strip() in system
    assert "밑줄 핵심어(밑줄: …)가 있으면 마커 바로 뒤에 그 핵심어를 그대로 말합니다" in system
    assert "마커 바로 뒤에 조사" in system and "예를 들 때도 원문과 노트에 있는 내용 안에서만" in system
    items = [f"e{i + 1}: {b}" for i, b in enumerate(sc["bullets"])]
    for it in items:
        assert it in user
    retry = sg.build_prompts(sc, [sg.Violation("marker_order")], "이전")[1]
    assert "직전 대본" in retry


def test_unmarked_texts_are_listed_without_marker():
    _, user = sg.build_prompts(sg.validate_slides({"scenes": [by_template("explain_fanout")]})[0])
    assert "중심 개념(마커 없음, 화면 왼쪽): API 요청" in user
    _, user = sg.build_prompts(sg.validate_slides({"scenes": [by_template("explain_table")]})[0])
    assert "열 이름(마커 없음, 표 위쪽): 빌려 쓸 때, 공개할 때" in user
    assert "e1: 개발 기간과 비용 절약 (빌려 쓸 때 ✓, 공개할 때 -)" in user
    _, user = sg.build_prompts(sg.validate_slides({"scenes": [by_template("explain_callout")]})[0])
    assert "강조 라벨(마커 없음, 상자 위쪽): 주의 (경고 표시)" in user
    _, user = sg.build_prompts(sg.validate_slides({"scenes": [example_scenes()[-1]]})[0])
    assert "e3: API 키는 비밀번호처럼 지켜야 해요 (밑줄: 비밀번호) (경고 표시)" in user
    assert "e1: API는 프로그램끼리 정해진 규칙대로 주고받는 창구예요 (밑줄: 창구)" in sg.build_prompts(
        sg.validate_slides({"scenes": [example_scenes()[0]]})[0])[1]


def test_null_or_dropped_mark_is_not_listed():
    raw = {**example_scenes()[0], "marks": [None, "없는 말", "통로"]}
    _, user = sg.build_prompts(sg.validate_slides({"scenes": [raw]})[0])
    assert "e1: API는 프로그램끼리 정해진 규칙대로 주고받는 창구예요\n" in user
    assert "e2: 사람이 쓰는 화면이 아니라 프로그램이 쓰는 통로예요\n" in user  # 문장 안에 없는 핵심어는 null -> 표시 안 함
    assert "e3: 정해 둔 규칙대로만 요청과 응답을 주고받아요" in user and "(밑줄: 통로)" not in user


def test_prompt_sections_for_explainers_exist_and_old_sections_unchanged():
    sec = sg._load_prompt_sections()
    for name in EXPLAINER_TEMPLATES:
        for kind in ("screen", "markers", "source:empty"):
            key = f"{kind}:{name}" if kind != "source:empty" else f"source:empty_{name}"
            assert sec[key]
    text = sg.PROMPT_PATH.read_text(encoding="utf-8")
    assert text.index("<!-- screen:explain_lines -->") > text.index("<!-- source:empty_checklist -->")  # 끝에 추가


@pytest.mark.parametrize("index", range(8))  # 2026-11-06: explain_contrast 장면 추가로 7 -> 8
def test_mock_script_is_valid_for_every_example_scene(index):
    sc = sg.validate_slides({"scenes": [example_scenes()[index]]})[0]
    script = sg.template_script(sc)
    n = len(sc["bullets"])
    assert sg.validate_script(script, sc["target_chars"], n) == []
    parsed = parse_markers(script)
    assert [m.id for m in parsed.markers] == [f"e{i}" for i in range(1, n + 1)]
    if sc["template"] in EXPLAINER_TEMPLATES:
        for b in sc["bullets"]:
            assert b not in script  # 화면 글을 그대로 읽지 않는다
        for m in parsed.markers:  # 마커 바로 뒤가 조사가 아니다
            after = parsed.clean_text[m.char_index:m.char_index + 3]
            assert after[0] not in "이가은는을를" and after.strip(), after
        for m, mark in zip(parsed.markers, sc.get("marks") or [], strict=False):  # 밑줄 핵심어는 마커 바로 뒤에 그대로
            if mark:
                assert parsed.clean_text[m.char_index:].startswith(mark), (mark, script)


def test_run_script_gen_writes_explainer_fields(tmp_path):
    raw = {"scenes": [*example_scenes()[:2], {**by_template("explain_flow"), "icons": ["x-icon", None, "server"]}]}
    p = tmp_path / "in.json"
    p.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    res = sg.run_script_gen(p, tmp_path / "out", llm=None, model_label="mock", say=lambda _: None)
    out = json.loads((tmp_path / "out/scenes.json").read_text(encoding="utf-8"))["scenes"]
    assert out[1]["hub"] == "API 요청" and out[0]["marks"] == ["창구", "통로", "요청과 응답"]
    assert out[2]["icons"] == [None, None, "server"] and "slideIn" not in out[2]
    assert res["explainer_warnings"] == [{"scene_index": 2, "code": "icon_unknown", "field": "icons", "index": 0, "value": "x-icon"}]


def test_result_has_no_explainer_warnings_key_when_none(tmp_path):
    p = tmp_path / "in.json"
    p.write_text(json.dumps({"scenes": [{"section": "S", "title": "T", "bullets": ["하나"]}]}), encoding="utf-8")
    res = sg.run_script_gen(p, tmp_path / "out", llm=None, model_label="mock", say=lambda _: None)
    assert "explainer_warnings" not in res


def test_dry_run_counts_without_writing(tmp_path, capsys):
    out = tmp_path / "out"
    assert sg.main([str(EXAMPLE), "--out", str(out), "--dry-run"]) == 0
    assert not out.exists()
    text = capsys.readouterr().out
    assert "예상 Claude 호출 8회 (재요청 포함 최대 16회)" in text  # 2026-11-06: 샘플 7 -> 8장면 (explain_contrast)
    assert "예상 ElevenLabs 글자 수 약 1110자 (합격 범위 999~1221자" in text
    summary = sg.dry_run(EXAMPLE, say=lambda _: None)
    assert summary["llm_calls"] == 8 and summary["tts_chars_target"] == 1110


# ---------------------------------------------------------------- lecture: 덱 순서로 slideIn·slideOut


def test_slide_flags_follow_deck_neighbours_only():
    names = ["explain_lines", "explain_fanout", "explain_flow", "section_title", "explain_table", "explain_callout", "explain_lines"]
    assert slide_flags(names) == [
        {"slideIn": False, "slideOut": True},
        {"slideIn": True, "slideOut": True},
        {"slideIn": True, "slideOut": False},
        {},
        {"slideIn": False, "slideOut": True},
        {"slideIn": True, "slideOut": True},
        {"slideIn": True, "slideOut": False},
    ]
    assert slide_flags(["explain_lines"]) == [{"slideIn": False, "slideOut": False}]
    assert slide_flags(["title_bullets", "cards"]) == [{}, {}]


def test_run_lecture_writes_slide_flags_and_ignores_input_values(tmp_path):
    scenes = [
        {"section": "A", "title": "하나", "template": "explain_flow", "bullets": ["요청", "응답"],
         "script": "{{e1}}요청을 보내요. {{e2}}응답이 와요.", "voice_id": "mock", "slideIn": True},
        {"section": "A", "title": "둘", "template": "explain_lines", "bullets": ["짧은 문장이에요"],
         "script": "{{e1}}짧은 문장을 풀어요.", "voice_id": "mock"},
        {"section": "B", "title": "셋", "bullets": ["하나"], "script": "{{e1}}하나예요.", "voice_id": "mock"},
    ]  # fmt: skip
    p = tmp_path / "in.json"
    p.write_text(json.dumps({"scenes": scenes}, ensure_ascii=False), encoding="utf-8")
    props = []

    def render(props_path, public_dir, out_mp4):
        props.append(json.loads(Path(props_path).read_text(encoding="utf-8")))
        out_mp4.write_text(str(props[-1]["durationInSeconds"]))

    def probe(path):
        d = float(Path(path).read_text())
        return {"video": {"codec": "h264", "duration": d}, "audio": {"codec": "aac", "duration": d}, "duration": d}

    def concat(clips, list_path, out_mp4, reencode):
        out_mp4.write_text(str(sum(d for _, d in clips)))

    run_lecture(p, tmp_path / "out", tts=MockTTS(), render=render, probe=probe, concat=concat)
    assert [(q.get("slideIn"), q.get("slideOut")) for q in props] == [(False, True), (True, False), (None, None)]
    in1 = json.loads((tmp_path / "out/scenes/01/in.json").read_text(encoding="utf-8"))
    assert in1["slideIn"] is False and in1["slideOut"] is True
    in3 = (tmp_path / "out/scenes/03/in.json").read_text(encoding="utf-8")
    assert "slide" not in in3  # 설명형이 아닌 씬의 in.json 은 예전과 같다
    assert lecture.slide_flags is slide_flags

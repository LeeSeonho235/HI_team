"""목차 미리 보기 도입(explain_lines + preview): 섹션 이름을 처음부터 다 보여 주는 표시.

preview 는 true 일 때만 키가 생기고, 없거나 false 면 장면·props 가 예전과 바이트까지 같다 (렌더 캐시 지문 그대로, RENDER_EPOCH 안 올림).
"""

import json

from media.explainer import check_explainer
from pipeline import outline_to_scenes as ots
from pipeline import script_gen as sg
from pipeline.scene import run_scene

SECTIONS = ["계정과 비밀번호", "문서와 출력물"]
LINES = {"title": "오늘 배울 내용", "template": "explain_lines", "bullets": list(SECTIONS)}


# ---------------------------------------------------------------- check_explainer


def test_preview_true_is_kept():
    res = check_explainer("explain_lines", {**LINES, "preview": True})
    assert res.error is None and res.fields == {"preview": True}


def test_preview_false_or_missing_adds_no_key():
    assert check_explainer("explain_lines", {**LINES, "preview": False}).fields == {}
    assert check_explainer("explain_lines", LINES).fields == {}


def test_preview_must_be_bool():
    for bad in ("true", 1, 0, None, []):
        assert "'preview' 는 true 또는 false" in check_explainer("explain_lines", {**LINES, "preview": bad}).error, bad


def test_preview_comes_last_in_field_order():
    res = check_explainer("explain_lines", {**LINES, "preview": True, "tones": ["normal", "normal"], "icons": ["key", None]})
    assert list(res.fields) == ["icons", "tones", "preview"]


def test_other_templates_reject_preview():
    fanout = {"title": "제목", "template": "explain_fanout", "hub": "보안", "bullets": list(SECTIONS)}
    assert "받지 않는 필드: preview" in check_explainer("explain_fanout", {**fanout, "preview": True}).error


# ---------------------------------------------------------------- add_guide


def intro(template="explain_lines", bullets=SECTIONS, **kw):
    return {"role": "intro", "template": template, "bullets": list(bullets), **kw}


def test_add_guide_marks_only_explain_lines_preview_intro():
    sc = intro()
    assert ots.add_guide(sc, SECTIONS) and sc["guide"] == "preview" and sc["preview"] is True
    assert not ots.add_guide(sc, SECTIONS)  # 두 번째는 바뀐 것 없음

    fan = intro("explain_fanout", hub="보안")
    assert ots.add_guide(fan, SECTIONS) and fan["guide"] == "preview" and "preview" not in fan


def test_add_guide_removes_stale_preview():
    not_sections = intro(bullets=["다른 말"], guide="preview", preview=True)  # 섹션 목록이 아닌 도입
    assert ots.add_guide(not_sections, SECTIONS) and "guide" not in not_sections and "preview" not in not_sections

    outro = {"role": "outro", "template": "explain_lines", "bullets": ["정리"], "preview": True}
    assert ots.add_guide(outro, SECTIONS) and outro["guide"] == "recap" and "preview" not in outro

    body = {"role": "body", "template": "explain_lines", "bullets": ["x"]}
    assert not ots.add_guide(body, SECTIONS) and "preview" not in body


def test_add_guide_fills_preview_on_old_stage1_result():
    old = intro(guide="preview")  # preview 표시가 생기기 전의 1단계 결과
    assert ots.add_guide(old, SECTIONS) and old["preview"] is True


# ---------------------------------------------------------------- 대본 단계 -> 렌더 입력


def raw_scene(**kw):
    return {"section": SECTIONS[0], "title": "오늘 배울 내용", "template": "explain_lines", "bullets": list(SECTIONS),
            "role": "intro", "guide": "preview", **kw}  # fmt: skip


def test_script_gen_passes_preview_through():
    assert sg.validate_slides({"scenes": [raw_scene(preview=True)]})[0]["preview"] is True
    assert "preview" not in sg.validate_slides({"scenes": [raw_scene()]})[0]
    assert "preview" not in sg.validate_slides({"scenes": [raw_scene(preview=False)]})[0]


def fake_render(props_path, public_dir, out_mp4):
    out_mp4.write_bytes(b"")


def props_of(tmp_path, name, **kw):
    p = tmp_path / f"{name}.json"
    data = {"script": "{{e1}}계정부터 볼게요. {{e2}}문서도 봐요.", "voice_id": "mock", **LINES, **kw}
    p.write_text(json.dumps(data, ensure_ascii=False))
    run_scene(p, tmp_path / name, render=fake_render)
    return (tmp_path / name / "props.json").read_bytes()


def test_props_get_preview_only_when_true(tmp_path):
    plain = props_of(tmp_path, "plain")
    assert props_of(tmp_path, "false", preview=False) == plain  # false 면 바이트까지 같다
    on = json.loads(props_of(tmp_path, "on", preview=True))
    assert on["preview"] is True and "preview" not in json.loads(plain)

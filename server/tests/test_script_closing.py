"""영상 끝 인사 (11/27): AI 로 만든 마무리(outro) 씬 대본은 늘 sg.CLOSING_LINE 으로 끝난다. mock(템플릿) 대본은 그대로다."""

import json

from test_script_flow import DECK, GOOD, FakeLLM, run

from pipeline import script_gen as sg


def test_closing_is_formal_and_two_short_sentences():
    parts = sg.split_sentences(sg.CLOSING_LINE)
    assert len(parts) == 2 and all(len(p) <= 50 for p in parts)
    assert parts[0].endswith("마치겠습니다.") and parts[1].endswith("감사합니다.")  # 마무리 씬 말투(합니다체)


def test_with_closing_keeps_adds_or_replaces_the_last_greeting():
    body = "{{e1}}랜선과 {{e2}}공유기를 정리했습니다."
    assert sg.with_closing(f"{body} {sg.CLOSING_LINE}") == f"{body} {sg.CLOSING_LINE}"  # 이미 있으면 그대로
    assert sg.with_closing(body) == f"{body} {sg.CLOSING_LINE}"  # 없으면 붙인다
    assert sg.with_closing(f"{body} 오늘도 수고하셨습니다. 감사합니다.") == f"{body} {sg.CLOSING_LINE}"  # 다른 끝인사는 바꾼다
    assert sg.with_closing("{{e1}}끝까지 감사합니다.") == f"{{{{e1}}}}끝까지 감사합니다. {sg.CLOSING_LINE}"  # 마커가 있는 문장은 빼지 않는다


def test_prompt_asks_for_the_exact_closing_only_in_outro():
    scenes = sg.validate_slides({"scenes": DECK})
    systems = [sg.build_prompts(s)[0] for s in scenes]
    assert sg.CLOSING_LINE in systems[2] and "다른 끝인사는 쓰지 않습니다" in systems[2]
    assert sg.CLOSING_LINE not in systems[0] and sg.CLOSING_LINE not in systems[1]


def test_ai_outro_ends_with_the_closing_and_other_scenes_do_not(tmp_path):
    run(tmp_path, DECK, FakeLLM(GOOD))  # 가짜 AI 는 끝인사 없이 답한다
    scenes = json.loads((tmp_path / "out" / "scenes.json").read_text(encoding="utf-8"))["scenes"]
    assert scenes[2]["script"].endswith(sg.CLOSING_LINE)
    assert not scenes[0]["script"].endswith(sg.CLOSING_LINE) and not scenes[1]["script"].endswith(sg.CLOSING_LINE)


def test_mock_outro_is_unchanged(tmp_path):
    p = tmp_path / "in.json"
    p.write_text(json.dumps({"scenes": DECK}, ensure_ascii=False), encoding="utf-8")
    sg.run_script_gen(p, tmp_path / "out", llm=None, model_label="mock", say=lambda _: None)
    scenes = json.loads((tmp_path / "out" / "scenes.json").read_text(encoding="utf-8"))["scenes"]
    assert sg.CLOSING_LINE not in scenes[2]["script"] and "지금까지 핵심을 짚어 봤어요." in scenes[2]["script"]

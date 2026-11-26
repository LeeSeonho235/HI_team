"""pipeline.outline_to_video: dry-run, 안전장치(확인, 상한, 보이스), mock 끝까지, 재사용, 가짜 real. 렌더·API 는 가짜."""

import json

import pytest
from pydantic import SecretStr

from pipeline import outline_to_video as o2v
from pipeline.deck_to_video import DeckAborted, DeckError, DeckParamError, DeckSettings
from pipeline.outline_md import OutlineNotApproved
from pipeline.outline_to_scenes import load_context, make_scenes
from pipeline.outline_to_video import run_outline_to_video
from pipeline.script_gen import ScriptOut, template_script, validate_slides
from tests.test_deck_to_video import FakeRender, FakeTTS
from tests.test_outline_to_scenes import FakeLLM, good_response, make_outline, write_outline
from tests.test_outline_to_scenes import sources_path  # noqa: F401  (fixture)

SETTINGS = DeckSettings(_env_file=None, anthropic_api_key=SecretStr("sk-ant-SECRET"), elevenlabs_api_key=SecretStr("el-SECRET"))


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 네트워크 호출 시도")

    monkeypatch.setattr("providers.llm.claude._urllib_post", boom)
    monkeypatch.setattr("providers.tts.elevenlabs._urllib_post", boom)


@pytest.fixture
def outline_path(tmp_path, sources_path):  # noqa: F811
    return write_outline(tmp_path, make_outline(sources_path))


def run(tmp, outline_path, sources_path, out="out", render=None, **kw):  # noqa: F811
    render = render or FakeRender()
    kw.setdefault("settings", SETTINGS)
    kw.setdefault("say", lambda m: None)
    res = run_outline_to_video(outline_path, tmp / out, sources_path=sources_path, render=render, probe=render.probe,
                               concat=render.concat, **kw)  # fmt: skip
    return res, render


class ScriptLLM:
    """장면 입력 순서대로 mock 대본을 돌려준다 (1차 통과)."""

    def __init__(self, scenes: list[dict]):
        self.scripts = [template_script(sc) for sc in validate_slides({"scenes": scenes})]
        self.calls = 0
        self.last_cached = None

    def generate_json(self, system, prompt, schema, images=None):
        self.calls += 1
        return ScriptOut(script=self.scripts[self.calls - 1])


def test_dry_run_estimate_and_no_files(tmp_path, outline_path, sources_path):  # noqa: F811
    lines: list[str] = []
    res, render = run(tmp_path, outline_path, sources_path, llm_mode="real", tts_mode="real", voice="V1", dry_run=True,
                      say=lines.append)  # fmt: skip
    est = res["estimate"]
    assert res["dry_run"] and len(res["scenes"]) == 9 and render.calls == 0
    assert est["llm"]["min_calls"] == 1 + 9 and est["llm"]["max_calls"] == 3 + 18 + 9 and est["llm"]["scene_calls"] == 1 and est["llm"]["fit_calls"] == 9  # 분량 맞춤 다시 쓰기(장면당 최대 1회)가 최대 호출에 든다
    assert est["tts"]["estimated_chars"] == 100 + 8 * 180  # 도입 100
    assert est["exceeded"] == []
    assert not (tmp_path / "out").exists()
    assert any("장면 구성 1회(최대 3회)" in ln for ln in lines)


def test_dry_run_reports_scene_limit(tmp_path, outline_path, sources_path):  # noqa: F811
    lines: list[str] = []
    res, _ = run(tmp_path, outline_path, sources_path, llm_mode="real", max_scenes=8, dry_run=True, say=lines.append)
    assert res["estimate"]["exceeded"] == ["max_scenes_exceeded"]
    assert any("상한 초과" in ln for ln in lines)


def test_mock_end_to_end(tmp_path, outline_path, sources_path):  # noqa: F811
    res, render = run(tmp_path, outline_path, sources_path)
    out = tmp_path / "out"
    assert render.calls == 9 and res["stages"]["scenes"]["scene_count"] == 9
    assert res["calls"]["llm"]["external_calls"] == 0 and res["calls"]["tts"]["external_calls"] == 0
    assert all(lec["file"].startswith("3_lecture/") for lec in res["lectures"])
    assert (out / "video_result.json").is_file() and (out / "1_scenes" / "plan.json").is_file()
    status = json.loads((out / "status.json").read_text())
    assert status["state"] == "done" and list(status["stages"]) == ["scenes", "script", "lecture"]
    props = [json.loads(p.read_text()) for p in sorted((out / "3_lecture" / "scenes").glob("*/in.json"))]
    assert len(props) == 9  # 전환은 lecture 가 덱 순서로 정한다 (모두 설명형: 처음은 들어오기 없음, 끝은 나가기 없음)
    assert [(p["slideIn"], p["slideOut"]) for p in props] == [(False, True)] + [(True, True)] * 7 + [(True, False)]
    text = (out / "video_result.json").read_text()
    assert "비밀번호는" not in text and str(tmp_path) not in text  # 본문·절대경로 없음


def test_rerun_reuses_stages(tmp_path, outline_path, sources_path):  # noqa: F811
    run(tmp_path, outline_path, sources_path)
    res, render = run(tmp_path, outline_path, sources_path)
    assert res["reused_stages"] == ["scenes", "script", "lecture"] and render.calls == 0


def test_other_outline_in_same_folder_is_refused(tmp_path, outline_path, sources_path):  # noqa: F811
    run(tmp_path, outline_path, sources_path)
    o = make_outline(sources_path)
    o["title"] = "다른 강의"
    from pipeline.outline import content_sha256

    o["review"]["content_sha256"] = content_sha256(o)
    with pytest.raises(DeckParamError) as e:
        run(tmp_path, write_outline(tmp_path, o, "other.json"), sources_path)
    assert e.value.code == "input_mismatch"


def test_draft_outline_refused_before_anything(tmp_path, sources_path):  # noqa: F811
    p = write_outline(tmp_path, make_outline(sources_path, approve=False))
    with pytest.raises(OutlineNotApproved):
        run(tmp_path, p, sources_path)
    assert not (tmp_path / "out").exists()


def test_voice_required_for_real_tts(tmp_path, outline_path, sources_path):  # noqa: F811
    with pytest.raises(DeckParamError) as e:
        run(tmp_path, outline_path, sources_path, tts_mode="real")
    assert e.value.code == "voice_required" and not (tmp_path / "out").exists()


def test_real_needs_confirmation(tmp_path, outline_path, sources_path):  # noqa: F811
    scenes_llm = FakeLLM(good_response())
    with pytest.raises(DeckAborted) as e:
        run(tmp_path, outline_path, sources_path, llm_mode="real", scenes_llm=scenes_llm, llm=FakeLLM(), confirm=lambda est: False)
    assert e.value.code == "user_aborted" and scenes_llm.calls == []


def test_real_over_scene_limit_calls_nothing(tmp_path, outline_path, sources_path):  # noqa: F811
    scenes_llm = FakeLLM(good_response())
    with pytest.raises(DeckError) as e:
        run(tmp_path, outline_path, sources_path, llm_mode="real", scenes_llm=scenes_llm, llm=FakeLLM(), yes=True, max_scenes=8)
    assert e.value.code == "max_scenes_exceeded" and scenes_llm.calls == []


def test_real_tts_over_char_limit_calls_nothing(tmp_path, outline_path, sources_path):  # noqa: F811
    tts = FakeTTS()
    with pytest.raises(DeckError) as e:
        run(tmp_path, outline_path, sources_path, tts_mode="real", voice="V1", tts=tts, yes=True, max_chars=1000)
    assert e.value.code == "max_chars_exceeded" and tts.voices == []


def test_fake_real_end_to_end(tmp_path, outline_path, sources_path):  # noqa: F811
    ctx = load_context(outline_path, sources_path)
    scenes, _ = make_scenes(ctx, FakeLLM(good_response()), "claude-haiku-5-5")
    script_llm = ScriptLLM(scenes)
    scenes_llm = FakeLLM(good_response())
    tts = FakeTTS()
    res, render = run(tmp_path, outline_path, sources_path, llm_mode="real", tts_mode="real", voice="V1", llm=script_llm,
                      scenes_llm=scenes_llm, tts=tts, yes=True)  # fmt: skip
    assert len(scenes_llm.calls) == 1 and script_llm.calls == 8 and render.calls == 8
    assert res["calls"]["llm"]["requests"] == 9 and set(tts.voices) == {"V1"}
    assert res["stages"]["scenes"]["origins"] == {"llm": 8}


def test_cli_dry_run(tmp_path, outline_path, sources_path, capsys):  # noqa: F811
    rc = o2v.main(["--outline", str(outline_path), "--sources", str(sources_path), "--out", str(tmp_path / "out"),
                   "--llm", "real", "--dry-run"])  # fmt: skip
    assert rc == 0 and "호출 10회" in capsys.readouterr().out and not (tmp_path / "out").exists()


class TitleScriptLLM:
    """프롬프트의 제목으로 장면을 찾아 mock 대본을 돌려준다. bad(scene) 이 참이면 마커 1개짜리 대본."""

    def __init__(self, scenes_path, bad):
        self.path, self.bad, self.calls, self.last_cached = scenes_path, bad, 0, None

    def generate_json(self, system, prompt, schema, images=None):
        self.calls += 1
        title = next(ln[4:] for ln in prompt.splitlines() if ln.startswith("제목: "))
        scenes = validate_slides(json.loads(self.path.read_text(encoding="utf-8")))
        sc = next(s for s in scenes if s["title"] == title)
        if self.bad(sc):
            return ScriptOut(script="{{e1}}" + "가나다라마바사아자차 " * 14 + ".")
        return ScriptOut(script=template_script(sc))


def test_intro_marker_failure_is_simplified_and_retried(tmp_path, outline_path, sources_path):  # noqa: F811
    llm = TitleScriptLLM(tmp_path / "out" / "1_scenes" / "scenes_input.json", lambda sc: sc["role"] == "intro" and sc["template"] == "explain_fanout")
    lines: list[str] = []
    res, _ = run(tmp_path, outline_path, sources_path, llm_mode="real", llm=llm, scenes_llm=FakeLLM(good_response()), yes=True,
                 say=lines.append)  # fmt: skip
    plan = json.loads((tmp_path / "out" / "1_scenes" / "plan.json").read_text())
    intro = json.loads((tmp_path / "out" / "1_scenes" / "scenes_input.json").read_text())["scenes"][0]
    # 1단계 단순화: 섹션 제목 explain_lines (항목 수 = 섹션 수 2, preview)
    assert intro["template"] == "explain_lines" and intro["bullets"] == ["계정과 비밀번호", "기기와 문서"] and intro["guide"] == "preview"
    assert plan["scenes"][0]["origin"] == "simplified" and "script_simplified" in plan["summary"]["warnings"]
    assert res["stages"]["script"]["simplified_scenes"] == [0] and res["stages"]["scenes"]["origins"]["simplified"] == 1
    assert llm.calls == 2 + 1 + 7  # 도입 2회(1차 + 재요청) 실패 → 단순화한 도입 1회 + 본문 6씬과 정리 1씬
    assert any("항목 2개 explain_lines" in ln for ln in lines)


def test_intro_simplified_twice_ends_with_one_item(tmp_path, outline_path, sources_path):  # noqa: F811
    llm = TitleScriptLLM(tmp_path / "out" / "1_scenes" / "scenes_input.json", lambda sc: sc["role"] == "intro" and len(sc["bullets"]) > 1)
    lines: list[str] = []
    res, _ = run(tmp_path, outline_path, sources_path, llm_mode="real", llm=llm, scenes_llm=FakeLLM(good_response()), yes=True,
                 say=lines.append)  # fmt: skip
    plan = json.loads((tmp_path / "out" / "1_scenes" / "plan.json").read_text())
    intro = json.loads((tmp_path / "out" / "1_scenes" / "scenes_input.json").read_text())["scenes"][0]
    assert intro["template"] == "explain_lines" and len(intro["bullets"]) == 1 and "guide" not in intro
    assert res["stages"]["script"]["simplified_scenes"] == [0]
    assert [w["code"] for w in plan["warnings"]].count("script_simplified") == 2
    assert llm.calls == 2 + 2 + 1 + 7  # 도입 2회 → 섹션 제목 2회(1차 + 재요청) 실패 → 항목 1개 1회 + 나머지 7씬
    assert any("항목 2개 explain_lines" in ln for ln in lines) and any("항목 1개 explain_lines" in ln for ln in lines)


def test_body_marker_failure_still_stops(tmp_path, outline_path, sources_path):  # noqa: F811
    from pipeline.script_gen import ScriptGenError

    llm = TitleScriptLLM(tmp_path / "out" / "1_scenes" / "scenes_input.json", lambda sc: sc["role"] == "body")
    with pytest.raises(ScriptGenError):
        run(tmp_path, outline_path, sources_path, llm_mode="real", llm=llm, scenes_llm=FakeLLM(good_response()), yes=True)
    status = json.loads((tmp_path / "out" / "status.json").read_text())
    assert status["stages"]["script"]["state"] == "failed"


def test_simplified_intro_failing_again_stops(tmp_path, outline_path, sources_path):  # noqa: F811
    from pipeline.script_gen import ScriptGenError

    llm = TitleScriptLLM(tmp_path / "out" / "1_scenes" / "scenes_input.json", lambda sc: sc["role"] == "intro")
    with pytest.raises(ScriptGenError):
        run(tmp_path, outline_path, sources_path, llm_mode="real", llm=llm, scenes_llm=FakeLLM(good_response()), yes=True)


def test_pptx_option_writes_deck_and_result_key(tmp_path, outline_path, sources_path):  # noqa: F811
    res, _ = run(tmp_path, outline_path, sources_path, pptx=True)
    out = tmp_path / "out"
    assert (out / "deck.pptx").is_file() and res["pptx"]["file"] == "deck.pptx" and res["pptx"]["slides"] == 9
    assert json.loads((out / "video_result.json").read_text())["pptx"]["slides"] == 9
    from media.pptx_parse import parse_pptx

    slides = parse_pptx(out / "deck.pptx").data["slides"]
    script_scenes = json.loads((out / "2_script" / "scenes.json").read_text())["scenes"]
    assert [s["notes"] for s in slides] == [o2v_notes(sc) for sc in script_scenes]


def test_without_pptx_option_no_deck_no_key(tmp_path, outline_path, sources_path):  # noqa: F811
    res, _ = run(tmp_path, outline_path, sources_path)
    assert "pptx" not in res and not (tmp_path / "out" / "deck.pptx").exists()


def o2v_notes(sc):
    from pipeline.scenes_to_pptx import notes_text

    return notes_text(sc)

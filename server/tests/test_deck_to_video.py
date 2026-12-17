"""deck_to_video: 가짜 provider 와 가짜 렌더러만 쓴다. 실제 API 호출 없음 (네트워크 함수는 autouse 로 막는다)."""

import json
import os
import re
import shutil
import sys
from pathlib import Path

import pytest
from pydantic import SecretStr

from pipeline import deck_to_video as d2v
from pipeline.deck_to_video import (
    RESULT_KEYS,
    STAGE_KEYS,
    STAGES,
    STATUS_KEYS,
    DeckAborted,
    DeckError,
    DeckParamError,
    DeckSettings,
    run_deck_to_video,
)
from pipeline.scene import RenderError
from pipeline.script_gen import ScriptGenError, ScriptOut, template_script
from pipeline.slides_to_scenes import run_slides_to_scenes
from providers.llm.claude import LLMError
from providers.tts.mock import MockTTS

SERVER = Path(__file__).resolve().parents[1]
SAMPLES = SERVER.parent / "samples"
GOOD, BAD = SAMPLES / "good_deck.pptx", SAMPLES / "bad_deck.pptx"
pytestmark = pytest.mark.skipif(not GOOD.exists(), reason="samples/ missing")

KEY = "sk-ant-SECRET123"
SETTINGS = DeckSettings(_env_file=None, anthropic_api_key=SecretStr(KEY), elevenlabs_api_key=SecretStr("el-SECRET456"))


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 네트워크 호출 시도")

    monkeypatch.setattr("providers.llm.claude._urllib_post", boom)
    monkeypatch.setattr("providers.tts.elevenlabs._urllib_post", boom)


# ---------------------------------------------------------------- 가짜들


class FakeRender:
    """test_lecture.Fakes 와 같은 방식: 가짜 mp4 에 길이를 적는다."""

    def __init__(self, fail_on: int | None = None):
        self.calls = 0
        self.fail_on = fail_on

    def __call__(self, props_path, public_dir, out_mp4):
        self.calls += 1
        if self.fail_on == self.calls:
            raise RenderError("가짜 렌더 실패")
        out_mp4.write_text(str(json.loads(props_path.read_text(encoding="utf-8"))["durationInSeconds"]))

    @staticmethod
    def probe(path):
        dur = float(Path(path).read_text())
        return {"video": {"codec": "h264", "width": 1920, "height": 1080, "fps": "30/1", "duration": dur},
                "audio": {"codec": "aac", "sample_rate": "48000", "channels": 2, "duration": dur + 0.015}, "duration": dur}  # fmt: skip

    @staticmethod
    def concat(clips, list_path, out_mp4, reencode):
        out_mp4.write_text(str(round(sum(d for _, d in clips), 6)))


class FakeTTS(MockTTS):
    def __init__(self):
        self.seen: set[tuple[str, str]] = set()
        self.voices: list[str] = []
        self.last_cached = None

    def synthesize(self, text, voice_id, settings):
        self.voices.append(voice_id)
        self.last_cached = (text, voice_id) in self.seen
        self.seen.add((text, voice_id))
        return super().synthesize(text, voice_id, settings)


class FakeLLM:
    """씬 순서대로 미리 정한 대본을 돌려준다 (1차에 통과하는 대본). 같은 프롬프트면 캐시 적중으로 표시."""

    def __init__(self, scripts: list[str], error: Exception | None = None, repeat: int = 1):
        self.scripts, self.error, self.calls, self.seen, self.repeat = scripts, error, 0, set(), repeat  # repeat: 씬당 호출 수(재요청 포함)
        self.last_cached = None

    def generate_json(self, system, prompt, schema, images=None):
        self.calls += 1
        if self.error:
            raise self.error
        self.last_cached = prompt in self.seen
        self.seen.add(prompt)
        return ScriptOut(script=self.scripts[((self.calls - 1) // self.repeat) % len(self.scripts)])


def scenes_of(deck: Path, tmp: Path) -> list[dict]:
    imp = tmp / "pre_imp"
    from pipeline.import_ import import_pptx

    run_slides_to_scenes(import_pptx(deck, imp), tmp / "pre_sc", llm=None, model_label="mock", say=lambda m: None)
    return json.loads((tmp / "pre_sc" / "scenes_input.json").read_text(encoding="utf-8"))["scenes"]


def good_llm(tmp: Path, deck: Path = GOOD, pad: int = 0) -> FakeLLM:
    scripts = []
    for sc in scenes_of(deck, tmp):
        s = template_script(sc)
        scripts.append(s + " 이 문장은 길이를 늘리기 위한 문장이에요." * pad)
    return FakeLLM(scripts, repeat=2 if pad else 1)  # 길이 위반 대본은 재요청까지 2번 같은 씬


def run(tmp, out="out", deck=GOOD, render=None, **kw):
    render = render or FakeRender()
    kw.setdefault("settings", SETTINGS)
    kw.setdefault("say", lambda m: None)
    res = run_deck_to_video(deck, tmp / out, render=render, probe=render.probe, concat=render.concat, **kw)
    return res, render


def status_of(tmp, out="out") -> dict:
    return json.loads((tmp / out / "status.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 단계 순서와 파일


def test_stages_run_in_order_and_write_outputs(tmp_path):
    events = []
    res, render = run(tmp_path, on_progress=lambda s, st, info: events.append((s, st)))
    order = [s for s, st in events if st == "running" and s != "lecture" or (s == "lecture" and st == "running")]
    firsts = [s for s in dict.fromkeys(s for s, _ in events)]
    assert firsts == list(STAGES)
    assert order[0] == "import"
    out = tmp_path / "out"
    for name in ("1_import/slides.json", "2_scenes/scenes_input.json", "2_scenes/plan.json", "3_script/scenes.json",
                 "4_lecture/lectures.json", "4_lecture/lecture_1.mp4", "status.json", "deck_result.json"):  # fmt: skip
        assert (out / name).is_file(), name
    assert status_of(tmp_path)["state"] == "done"
    assert res["lectures"] and res["total_duration_sec"] > 0
    assert render.calls == 7


def test_good_and_bad_deck_mock_end_to_end(tmp_path):
    for name, deck in (("good", GOOD), ("bad", BAD)):
        res, _ = run(tmp_path, out=name, deck=deck)
        assert res["stages"]["lecture"]["warning_count"] == 0
        assert res["stages"]["script"]["length_warning_scenes"] == 0
        assert sum(lec["duration_sec"] for lec in res["lectures"]) == pytest.approx(res["total_duration_sec"], abs=0.01)
        for lec in res["lectures"]:
            assert (tmp_path / name / lec["file"]).is_file()
        assert res["calls"]["llm"]["external_calls"] == 0 and res["calls"]["tts"]["external_calls"] == 0


# ---------------------------------------------------------------- 실패, 이어 하기

def test_stage_failure_stops_and_records_status(tmp_path):
    llm = FakeLLM(["x"], error=LLMError("boom"))
    render = FakeRender()
    with pytest.raises(ScriptGenError):
        run(tmp_path, llm_mode="real", llm=llm, yes=True, render=render)
    st = status_of(tmp_path)
    assert st["state"] == "failed" and st["stage"] == "script"
    assert st["stages"]["script"]["state"] == "failed" and st["stages"]["script"]["error"] == "script_gen_failed"
    assert st["stages"]["lecture"]["state"] == "pending"
    assert not (tmp_path / "out" / "4_lecture").exists() and render.calls == 0
    assert st["stages"]["import"]["state"] == "done" and st["stages"]["scenes"]["state"] == "done"


def test_render_failure_marks_lecture_failed(tmp_path):
    with pytest.raises(RenderError):
        run(tmp_path, render=FakeRender(fail_on=2))
    st = status_of(tmp_path)
    assert st["stages"]["lecture"]["state"] == "failed" and st["stages"]["lecture"]["error"] == "render_failed"
    assert st["state"] == "failed" and not (tmp_path / "out" / "deck_result.json").exists()


def test_rerun_after_failure_reuses_done_stages(tmp_path):
    with pytest.raises(RenderError):
        run(tmp_path, render=FakeRender(fail_on=2))
    res, _ = run(tmp_path)
    assert res["reused_stages"] == ["import", "scenes", "script"]
    assert status_of(tmp_path)["state"] == "done"


def test_different_input_in_same_out_is_refused(tmp_path):
    run(tmp_path)
    before = (tmp_path / "out" / "status.json").read_text(encoding="utf-8")
    with pytest.raises(DeckParamError) as ei:
        run(tmp_path, deck=BAD)
    assert ei.value.code == "input_mismatch" and "새 --out" in str(ei.value)
    assert (tmp_path / "out" / "status.json").read_text(encoding="utf-8") == before


def test_completed_stages_are_reused_when_input_same(tmp_path):
    run(tmp_path)
    res, render = run(tmp_path)
    assert res["reused_stages"] == list(STAGES) and render.calls == 0
    assert all(s["reused"] for s in status_of(tmp_path)["stages"].values())


def test_changed_script_params_rerun_script_and_lecture_only(tmp_path):
    run(tmp_path)
    res, _ = run(tmp_path, allow_length_warning=True)
    assert res["reused_stages"] == ["import", "scenes"]


def test_out_folder_with_foreign_files_is_refused(tmp_path):
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "notes.txt").write_text("x")
    with pytest.raises(DeckParamError) as ei:
        run(tmp_path)
    assert ei.value.code == "out_not_empty"
    assert (tmp_path / "out" / "notes.txt").read_text() == "x"


# ---------------------------------------------------------------- 안전: real 은 명시해야, 호출 전에 막는다


def test_tts_real_without_voice_exits_before_any_stage(tmp_path):
    for voice in (None, "", "mock"):
        with pytest.raises(DeckParamError) as ei:
            run(tmp_path, tts_mode="real", voice=voice)
        assert ei.value.code == "voice_required"
    assert not (tmp_path / "out").exists()


def test_real_without_yes_noninteractive_makes_zero_calls(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "stdin", open(os.devnull))  # 터미널이 아님
    llm, tts, render = good_llm(tmp_path), FakeTTS(), FakeRender()
    with pytest.raises(DeckAborted) as ei:
        run(tmp_path, llm_mode="real", tts_mode="real", voice="V1", llm=llm, tts=tts, render=render)
    assert ei.value.code == "confirm_required"
    assert llm.calls == 0 and tts.voices == [] and render.calls == 0
    assert status_of(tmp_path)["stages"]["script"]["error"] == "confirm_required"


def test_confirm_no_aborts_with_zero_calls(tmp_path):
    llm, tts, render = good_llm(tmp_path), FakeTTS(), FakeRender()
    asked = []
    with pytest.raises(DeckAborted) as ei:
        run(tmp_path, llm_mode="real", tts_mode="real", voice="V1", llm=llm, tts=tts, render=render,
            confirm=lambda est: asked.append(est) or False)  # fmt: skip
    assert ei.value.code == "user_aborted" and len(asked) == 1
    assert llm.calls == 0 and tts.voices == [] and render.calls == 0


def test_cli_confirm_no_exits_with_code_2_and_zero_network(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setenv("ELEVENLABS_API_KEY", "el-SECRET456")
    monkeypatch.setattr(d2v, "cli_confirm", lambda est: False)
    code = d2v.main([str(GOOD), "--out", str(tmp_path / "o"), "--llm", "real", "--tts", "real", "--voice", "V1"])
    assert code == 2  # 네트워크 함수는 autouse 가 막고 있어, 불렀다면 AssertionError 로 실패한다


def test_cli_noninteractive_without_yes_exits_2(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setattr(sys, "stdin", open(os.devnull))
    code = d2v.main([str(GOOD), "--out", str(tmp_path / "o"), "--llm", "real"])
    err = capsys.readouterr().err
    assert code == 2 and "--yes" in err and KEY not in err


def test_confirm_prompt_text_has_estimate_and_copyright_line(tmp_path):
    lines: list[str] = []
    with pytest.raises(DeckAborted):
        run(tmp_path, llm_mode="real", tts_mode="real", voice="V1", llm=good_llm(tmp_path), tts=FakeTTS(), say=lines.append,
            confirm=lambda est: False, settings=DeckSettings(_env_file=None, elevenlabs_remaining_chars=8850,
            anthropic_api_key=SecretStr(KEY)))  # fmt: skip
    text = "\n".join(lines)
    assert "호출 7회" in text and "최대 14회" in text and "claude-haiku-5-5" in text
    assert "근사" in text and "남은 한도의 약 15%" in text and "$" not in text
    assert "저작권 자료가 아닌지 확인하세요" in text and KEY not in text


def _confirm_text(tmp_path, **settings) -> str:
    lines: list[str] = []
    with pytest.raises(DeckAborted):
        run(tmp_path, tts_mode="real", voice="V1", tts=FakeTTS(), say=lines.append, confirm=lambda e: False,
            settings=DeckSettings(_env_file=None, **settings))  # fmt: skip
    return "\n".join(lines)


def test_no_dollar_estimate_by_default_only_chars_and_ratio(tmp_path):
    text = _confirm_text(tmp_path, elevenlabs_remaining_chars=8867)
    assert "$" not in text and "추정(" not in text
    assert "약 1,330자" in text and "남은 한도의 약 15%" in text
    assert "$" not in _confirm_text(tmp_path / "x")


def test_dollar_estimate_only_when_price_env_is_set(tmp_path):
    text = _confirm_text(tmp_path, elevenlabs_price_per_1k_chars=0.08)
    assert "$0.1064" in text and "남은 한도" not in text
    assert DeckSettings(_env_file=None).elevenlabs_price_per_1k_chars is None


def test_price_setting_is_read_from_env(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_PRICE_PER_1K_CHARS", "0.3")
    assert DeckSettings(_env_file=None).elevenlabs_price_per_1k_chars == 0.3


def test_remaining_quota_not_shown_when_unknown(tmp_path):
    lines: list[str] = []
    with pytest.raises(DeckAborted):
        run(tmp_path, tts_mode="real", voice="V1", tts=FakeTTS(), say=lines.append, confirm=lambda e: False)
    assert "남은 한도" not in "\n".join(lines)


def test_max_scenes_exceeded_makes_zero_calls(tmp_path):
    llm, render = good_llm(tmp_path), FakeRender()
    with pytest.raises(DeckError) as ei:
        run(tmp_path, llm_mode="real", llm=llm, yes=True, max_scenes=3, render=render)
    assert ei.value.code == "max_scenes_exceeded" and llm.calls == 0 and render.calls == 0
    assert status_of(tmp_path)["stages"]["script"]["error"] == "max_scenes_exceeded"


def _thirteen_scene_deck(monkeypatch, tmp_path):
    """good_deck 의 씬을 13개로 늘려(스토리: script_gen 기본 상한 10 초과) script_gen 에 실제로 가는 max_scenes 를 기록한다. 가짜 LLM 용 대본도 돌려준다."""
    seen: dict = {"scripts": []}  # 씬 단계가 끝나면 채워진다 (같은 리스트 객체를 FakeLLM 이 계속 본다)
    real_scenes, real_script = d2v.run_slides_to_scenes, d2v.run_script_gen

    def scenes13(slides_json, out_dir, **kw):
        plan = real_scenes(slides_json, out_dir, **kw)
        path = out_dir / "scenes_input.json"
        base = json.loads(path.read_text(encoding="utf-8"))["scenes"]
        wide = [dict(base[i % len(base)]) for i in range(13)]
        for i, sc in enumerate(wide):
            sc["role"] = "intro" if i == 0 else "outro" if i == 12 else "body"
        path.write_text(json.dumps({"scenes": wide}, ensure_ascii=False), encoding="utf-8")
        seen["scripts"][:] = [template_script(sc) for sc in wide]
        return plan

    def spy_script(*a, **kw):
        seen["max_scenes"] = kw.get("max_scenes", "missing")
        return real_script(*a, **kw)

    monkeypatch.setattr(d2v, "run_slides_to_scenes", scenes13)
    monkeypatch.setattr(d2v, "run_script_gen", spy_script)
    return seen


def test_max_scenes_value_reaches_script_gen_unchanged(monkeypatch, tmp_path):
    seen = _thirteen_scene_deck(monkeypatch, tmp_path)
    llm = FakeLLM(seen["scripts"])  # 씬 순서대로 한 번씩 부르므로 13개 대본이 차례로 나간다
    res, _ = run(tmp_path, llm_mode="real", llm=llm, yes=True, max_scenes=13)
    assert seen["max_scenes"] == 13  # deck_to_video 의 --max-scenes 가 script_gen 에 그대로 간다 (기본 10 이 아니다)
    assert res["stages"]["scenes"]["scene_count"] == 13 and res["stages"]["script"]["scene_count"] == 13


def test_max_scenes_below_scene_count_stops_before_script_gen(monkeypatch, tmp_path):
    seen = _thirteen_scene_deck(monkeypatch, tmp_path)
    llm = FakeLLM([])
    with pytest.raises(DeckError) as ei:
        run(tmp_path, llm_mode="real", llm=llm, yes=True, max_scenes=12)
    assert ei.value.code == "max_scenes_exceeded" and llm.calls == 0 and "max_scenes" not in seen


def test_mock_mode_passes_no_scene_limit_to_script_gen(monkeypatch, tmp_path):
    seen = _thirteen_scene_deck(monkeypatch, tmp_path)
    res, _ = run(tmp_path)  # 기본 mock: 13씬이어도 script_gen 상한 없음 (plan 의 exceeds_script_gen_default_max 는 경고일 뿐)
    assert seen["max_scenes"] is None and res["stages"]["script"]["scene_count"] == 13


def test_max_chars_exceeded_makes_zero_calls(tmp_path):
    tts, render = FakeTTS(), FakeRender()
    with pytest.raises(DeckError) as ei:
        run(tmp_path, tts_mode="real", voice="V1", tts=tts, yes=True, max_chars=100, render=render)
    assert ei.value.code == "max_chars_exceeded" and tts.voices == [] and render.calls == 0


def test_max_chars_default_is_2500_and_only_for_real(tmp_path):
    run(tmp_path, max_chars=1)  # mock 이면 글자 상한은 적용하지 않는다
    res, _ = run(tmp_path, out="r", tts_mode="real", voice="V1", tts=FakeTTS(), yes=True)  # 샘플 1,330자 < 기본 2,500
    assert res["models"]["voice_id"] == "V1"


def test_max_lectures_exceeded_is_checked_before_calls(tmp_path, monkeypatch):
    tts = FakeTTS()
    monkeypatch.setattr(d2v, "plan_lectures", lambda scenes, mx, mn: {"lectures": [{}, {}, {}]})
    with pytest.raises(DeckError) as ei:
        run(tmp_path, tts_mode="real", voice="V1", tts=tts, yes=True, max_lectures=2)
    assert ei.value.code == "max_lectures_exceeded" and tts.voices == []


def test_dry_run_makes_no_external_calls_and_skips_later_stages(tmp_path):
    llm, tts, render = good_llm(tmp_path), FakeTTS(), FakeRender()
    lines: list[str] = []
    res, _ = run(tmp_path, llm_mode="real", tts_mode="real", voice="V1", llm=llm, tts=tts, render=render, dry_run=True, say=lines.append)
    assert res["dry_run"] is True and len(res["scenes"]) == 7
    assert llm.calls == 0 and tts.voices == [] and render.calls == 0
    assert (tmp_path / "out" / "2_scenes" / "plan.json").is_file()
    assert not (tmp_path / "out" / "3_script").exists() and not (tmp_path / "out" / "4_lecture").exists()
    assert not (tmp_path / "out" / "deck_result.json").exists()
    text = "\n".join(lines)
    assert "section_title" in text and "목표" in text and "예상 호출" in text
    assert status_of(tmp_path)["state"] == "pending"


def test_dry_run_then_real_run_reuses_conversion(tmp_path):
    run(tmp_path, dry_run=True)
    res, _ = run(tmp_path)
    assert res["reused_stages"] == ["import", "scenes"]


# ---------------------------------------------------------------- real 경로 (가짜 provider)


def test_real_with_fakes_counts_calls_cache_hits_and_voice(tmp_path):
    llm, tts = good_llm(tmp_path), FakeTTS()
    res, _ = run(tmp_path, out="a", llm_mode="real", tts_mode="real", voice="V1", llm=llm, tts=tts, yes=True)
    assert res["calls"]["llm"] == {"mode": "real", "requests": 7, "cache_hits": 0, "external_calls": 7}
    assert res["calls"]["tts"]["requests"] == 7 and res["calls"]["tts"]["external_calls"] == 7
    assert res["models"] == {"llm": "claude-haiku-5-5", "tts": "real", "voice_id": "V1"}
    assert set(tts.voices) == {"V1"}
    res2, _ = run(tmp_path, out="b", llm_mode="real", tts_mode="real", voice="V1", llm=llm, tts=tts, yes=True)
    assert res2["calls"]["llm"]["cache_hits"] == 7 and res2["calls"]["llm"]["external_calls"] == 0
    assert res2["calls"]["tts"]["cache_hits"] == 7


def test_script_gen_error_message_is_passed_through(tmp_path):
    llm = FakeLLM(["{{e1}}"])  # 마커 개수가 맞지 않는 대본 -> 재요청 -> 실패
    with pytest.raises(ScriptGenError) as ei:
        run(tmp_path, llm_mode="real", llm=llm, yes=True)
    assert "대본 생성 실패" in str(ei.value) and "errors.json" in str(ei.value)
    assert llm.calls == 2  # 1회 재요청까지만


def test_allow_length_warning_is_forwarded_and_counted(tmp_path):
    llm = good_llm(tmp_path, pad=12)
    with pytest.raises(ScriptGenError):
        run(tmp_path, out="strict", llm_mode="real", llm=llm, yes=True)
    llm = good_llm(tmp_path, pad=12)
    res, _ = run(tmp_path, out="lenient", llm_mode="real", llm=llm, yes=True, allow_length_warning=True)
    n = res["stages"]["script"]["length_warning_scenes"]
    assert isinstance(n, int) and n >= 1 and res["stages"]["script"]["allow_length_warning"] is True
    assert status_of(tmp_path, "lenient")["stages"]["script"]["warning_count"] == n


# ---------------------------------------------------------------- 파일 내용 규칙


def _all_text(tmp_path, out="out") -> str:
    return (tmp_path / out / "deck_result.json").read_text(encoding="utf-8") + (tmp_path / out / "status.json").read_text(encoding="utf-8")


def test_result_and_status_have_no_body_keys_or_absolute_paths(tmp_path):
    llm, tts = good_llm(tmp_path), FakeTTS()
    scripts = list(llm.scripts)
    res, _ = run(tmp_path, llm_mode="real", tts_mode="real", voice="V1", llm=llm, tts=tts, yes=True)
    text = _all_text(tmp_path)
    for secret in (KEY, "el-SECRET456", "sk-ant", "xi-api"):
        assert secret not in text
    assert str(tmp_path) not in text and not re.search(r'"/(home|tmp|var|Users)', text) and "\\\\" not in text
    for s in scripts:  # 대본 본문 없음 (섹션 이름은 짧은 제목이라 들어 있을 수 있어 문장 단위로 확인)
        for sentence in re.split(r"(?<=[.?!])\s*", re.sub(r"\{\{e\d\}\}", "", s)):
            assert len(sentence) < 20 or sentence not in text
    scenes = json.loads((tmp_path / "out" / "2_scenes" / "scenes_input.json").read_text(encoding="utf-8"))["scenes"]
    for sc in scenes:
        for b in sc["bullets"]:
            assert b not in text
        assert sc.get("source_text", "")[:15] not in text or not sc.get("source_text")
    assert set(res) == set(RESULT_KEYS)


def test_status_key_set_is_fixed_and_state_values_valid(tmp_path):
    states = []
    run(tmp_path, on_progress=lambda s, st, i: states.append(status_of(tmp_path)))
    for st in states:
        assert set(st) == set(STATUS_KEYS) and set(st["stages"]) == set(STAGES)
        assert st["state"] in d2v.STATES
        for rec in st["stages"].values():
            assert set(rec) == set(STAGE_KEYS) and rec["state"] in d2v.STATES
    assert any(s["state"] == "running" for s in states) and states[-1]["state"] == "done"


def test_status_write_is_atomic_no_temp_file_left(tmp_path):
    run(tmp_path)
    assert not list((tmp_path / "out").glob("*.tmp"))


def test_scrub_hides_keys():
    assert KEY not in d2v._scrub(f"boom {KEY} end", SETTINGS) and "***" in d2v._scrub(f"x {KEY}", SETTINGS)


# ---------------------------------------------------------------- 실제 Remotion 렌더 (opt-in: 수 분 걸린다)


@pytest.mark.skipif(not os.environ.get("RUN_REAL_RENDER"), reason="RUN_REAL_RENDER=1 로 켠다 (Remotion 실제 렌더, 수 분)")
def test_real_remotion_render_good_deck(tmp_path):
    res = run_deck_to_video(GOOD, tmp_path / "o", settings=SETTINGS, say=lambda m: None)
    assert res["stages"]["lecture"]["warning_count"] == 0
    assert (tmp_path / "o" / res["lectures"][0]["file"]).stat().st_size > 10_000
    shutil.rmtree(tmp_path / "o")


def test_lecture_progress_weighs_scenes_by_script_length():
    """남은 시간 어림: 끝난 씬까지의 일의 양 = 대본 글자 + 씬마다 SCENE_OVERHEAD_CHARS. 짧은 씬과 긴 씬이 같은 몫이 아니다."""
    scenes = [{"script": "가" * 60}, {"script": "나" * 260}, {"script": "다" * 260}]
    k = d2v.SCENE_OVERHEAD_CHARS
    total = 580 + 3 * k
    assert d2v.lecture_progress(scenes, 0) == {"scene": 0, "scene_count": 3, "work_done": 0, "work_total": total}
    assert d2v.lecture_progress(scenes, 1) == {"scene": 1, "scene_count": 3, "work_done": 60 + k, "work_total": total}
    assert d2v.lecture_progress(scenes, 3)["work_done"] == total

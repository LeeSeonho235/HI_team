"""script_gen 테스트. 실제 호출 없음 (가짜 LLM + 소켓 차단)."""

import copy
import json
import socket
import urllib.request
from pathlib import Path

import pytest

from core.config import REPO_ROOT, Settings
from pipeline import script_gen as sg
from pipeline.scene import validate_input as validate_scene
from providers.llm.claude import LLMLimitError, LLMResponseError, LLMTruncatedError

SAMPLE = REPO_ROOT / "samples" / "slides_example.json"
GOOD = (  # 마커 3개, 문장 50자 이내, 분량 70±7
    "{{e1}}랜선부터 볼게요. 이어서 {{e2}}공유기를 볼게요. 마지막은 {{e3}}규칙이에요. "
    "천천히 하나씩 짚어 볼게요. 여기까지는 정말 괜찮죠?"
)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("테스트에서 실제 네트워크 접근 시도")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)


class FakeLLM:
    """응답 목록을 차례로 돌려준다. Exception 이면 raise."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls: list[tuple[str, str]] = []

    def generate_json(self, system, prompt, schema, images=None):
        self.calls.append((system, prompt))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return schema(script=r)


def scene(**kw):
    base = {
        "section": "S",
        "title": "제목",
        "bullets": ["하나", "둘", "셋"],
        "source_text": "원문 설명입니다.",
        "role": "body",
        "target_chars": 70,
    }
    return {**base, **kw}


def write_input(tmp_path, scenes) -> Path:
    p = tmp_path / "in.json"
    p.write_text(json.dumps({"scenes": scenes}, ensure_ascii=False), encoding="utf-8")
    return p


def run(tmp_path, scenes, llm, **kw):
    return sg.run_script_gen(
        write_input(tmp_path, scenes), tmp_path / "out", llm=llm, model_label="claude-haiku-5-5",
        say=lambda s: None, **kw,
    )


# ---- 검증 ----------------------------------------------------------------


def kinds(script, target=70):
    return [v.kind for v in sg.validate_script(script, target)]


def test_good_script_passes():
    assert sg.validate_script(GOOD, 70) == []


def test_marker_order_count_and_format():
    assert "marker_order" in kinds(GOOD.replace("{{e1}}", "{{eX}}").replace("{{eX}}", "").replace("{{e2}}", "{{e1}}").replace("랜선", "{{e2}}랜선"))
    assert "marker_set" in kinds(GOOD.replace("{{e3}}", ""))
    assert "marker_set" in kinds(GOOD + "{{e4}}")
    assert "marker_duplicate" in kinds(GOOD + "{{e1}}")
    assert kinds(GOOD.replace("{{e1}}", "{{ e1 }}")) == ["marker_format"]
    assert kinds("") == ["empty_script"]


def test_swapped_order_detected():
    swapped = GOOD.replace("{{e1}}", "{{e9}}").replace("{{e2}}", "{{e1}}").replace("{{e9}}", "{{e2}}")
    assert kinds(swapped) == ["marker_order"]


def test_sentence_over_50():
    long_sentence = "가" * 51 + "."
    script = GOOD + " " + long_sentence
    vs = [v for v in sg.validate_script(script, len(sg.parse_markers(script).clean_text)) if v.kind == "sentence_too_long"]
    assert len(vs) == 1 and vs[0].detail["chars"] == 52 and "text" not in vs[0].detail


def test_length_bounds_are_ten_percent():
    n = len(sg.parse_markers(GOOD).clean_text)
    assert sg.validate_script(GOOD, n) == []
    assert "length_out_of_range" in kinds(GOOD, int(n / 1.1) - 2)
    assert "length_out_of_range" in kinds(GOOD, int(n / 0.9) + 2)
    assert sg.length_range(70) == pytest.approx((63, 77))


# ---- 입력 검증 -------------------------------------------------------------


def test_input_defaults():
    s = sg.validate_slides({"scenes": [{"section": "a", "title": "b", "bullets": ["1", "2", "3"]}]})[0]
    assert s["role"] == "body" and s["target_chars"] == 70 and s["source_text"] == ""


@pytest.mark.parametrize(
    ("patch", "needle"),
    [
        ({"bullets": []}, "1~4개"),
        ({"bullets": ["a", "b", "c", "d", "e"]}, "1~4개"),
        ({"bullets": "abc"}, "목록"),
        ({"template": "poster"}, "template"),
        ({"template": "steps", "bullets": ["a"]}, "steps"),
        ({"template": "section_title"}, "section_title"),
        ({"image": {"path": "media/a.png"}}, "image"),
        ({"bullets": ["a", "b", "가" * 16]}, "16자"),
        ({"bullets": ["a", "", "c"]}, r"bullets\[1\]"),
        ({"role": "middle"}, "role"),
        ({"target_chars": 0}, "target_chars"),
        ({"target_chars": True}, "target_chars"),
        ({"title": " "}, "title"),
        ({"source_text": 5}, "source_text"),
    ],
)
def test_input_validation(patch, needle):
    with pytest.raises(sg.ScriptInputError, match=needle):
        sg.validate_slides({"scenes": [scene(**patch)]})


def test_input_bullet_15_chars_ok():
    sg.validate_slides({"scenes": [scene(bullets=["가" * 15, "b", "c"])]})


@pytest.mark.parametrize("data", [[], {}, {"scenes": []}, {"scenes": ["x"]}])
def test_input_shape(data):
    with pytest.raises(sg.ScriptInputError):
        sg.validate_slides(data)


# ---- 프롬프트 ---------------------------------------------------------------


def test_prompt_contains_required_rules():
    system, user = sg.build_prompts(scene())
    assert "원문" in system and "새로 만들지 마세요" in system  # 사실·숫자·용어
    assert "처음 말하는 구절 바로 앞" in system  # 마커 위치
    assert "{{e1}}" in system and "50자" in system and "63자 이상 77자 이하" in system
    assert "e1: 하나" in user and "원문 설명입니다." in user


def test_prompt_roles():
    intro = sg.build_prompts(scene(role="intro"))[0]
    outro = sg.build_prompts(scene(role="outro"))[0]
    body = sg.build_prompts(scene(role="body"))[0]
    assert "공감 질문(훅)" in intro and "마무리 문장" not in intro
    assert sg.CLOSING_LINE in outro and "공감 질문(훅)" not in outro  # 끝인사는 정해 둔 문구 (11/27)
    assert "공감 질문" not in body and "마무리 문장" not in body


def test_prompt_injection_in_source_not_expanded():
    _, user = sg.build_prompts(scene(source_text="{{TITLE}} {{MIN}}"))
    assert "{{TITLE}} {{MIN}}" in user


def test_retry_prompt_lists_violations():
    vs = sg.validate_script("가" * 60 + ".", 70)
    _, user = sg.build_prompts(scene(), vs, "가" * 60 + ".")
    assert "마커가 0개" in user and "{{e1}}" in user


# ---- mock -------------------------------------------------------------------


def test_mock_is_deterministic_and_valid(tmp_path):
    scenes = sg.validate_slides(json.loads(SAMPLE.read_text()))
    a = [sg.template_script(s) for s in scenes]
    assert a == [sg.template_script(s) for s in scenes]
    for s, script in zip(scenes, a, strict=True):
        assert sg.validate_script(script, s["target_chars"]) == []


@pytest.mark.parametrize("role", ["intro", "body", "outro"])
@pytest.mark.parametrize("target", [70, 100, 150, 300])
def test_mock_various_targets(role, target):
    s = scene(role=role, target_chars=target)
    assert sg.validate_script(sg.template_script(s), target) == []


def test_mock_role_content():
    assert "?" in sg.template_script(scene(role="intro"))
    assert "?" not in sg.template_script(scene(role="body", target_chars=70)).split("괜찮죠")[0]
    outro = sg.template_script(scene(role="outro", target_chars=90))
    assert "다음 강의" not in outro and "정리하면" in outro


def test_mock_run_outputs_lecture_format(tmp_path):
    result = sg.run_script_gen(SAMPLE, tmp_path / "o", llm=None, model_label="mock", max_scenes=None, say=lambda s: None)
    data = json.loads((tmp_path / "o" / "scenes.json").read_text())
    assert len(data["scenes"]) == 3
    for s in data["scenes"]:
        validate_scene(s)  # pipeline.scene 입력 형식
        assert s["voice_id"] == "mock" and set(s) == {"section", "title", "bullets", "template", "script", "voice_id"}
    assert result["notes"] and "프롬프트" in " ".join(result["notes"])
    assert all(x["llm_calls"] == 0 for x in result["scenes"])


def test_mock_particles():
    assert sg._eul("전송") == "을" and sg._eul("계층") == "을" and sg._eul("서버") == "를"
    assert sg._ieyo("서버") == "예요" and sg._ieyo("프로토콜") == "이에요"


# ---- real 흐름 (가짜 LLM) ----------------------------------------------------


def test_real_flow_success_one_call_per_scene(tmp_path):
    llm = FakeLLM(GOOD, GOOD)
    result = run(tmp_path, [scene(), scene(title="둘째")], llm)
    assert len(llm.calls) == 2
    assert [x["llm_calls"] for x in result["scenes"]] == [1, 1]
    assert not (tmp_path / "out" / "errors.json").exists()


def test_retry_once_then_success(tmp_path):
    bad = GOOD + " " + "가" * 55 + "."
    llm = FakeLLM(bad, GOOD)
    result = run(tmp_path, [scene()], llm)
    assert len(llm.calls) == 2 and result["scenes"][0]["llm_calls"] == 2
    assert "번째 문장이" in llm.calls[1][1]  # 위반 내용을 알려 준다


def test_long_sentence_retry_once_then_abort(tmp_path):
    bad = GOOD + " " + "가" * 55 + "."
    llm = FakeLLM(bad, bad, GOOD)
    with pytest.raises(sg.ScriptGenError):
        run(tmp_path, [scene(), scene()], llm)
    assert len(llm.calls) == 2  # 재요청 1회 후 더 부르지 않는다
    assert not (tmp_path / "out" / "scenes.json").exists()
    err = json.loads((tmp_path / "out" / "errors.json").read_text())["errors"][0]
    assert err["scene_index"] == 0 and err["attempts"] == 2
    kinds_ = {v["kind"] for v in err["violations"]}
    assert "sentence_too_long" in kinds_ or "length_out_of_range" in kinds_


def test_errors_json_has_no_body_or_key(tmp_path):
    secret_body = "비밀본문" + "가" * 100 + "."
    llm = FakeLLM(secret_body, secret_body)
    with pytest.raises(sg.ScriptGenError):
        run(tmp_path, [scene(source_text="비밀원문")], llm)
    raw = (tmp_path / "out" / "errors.json").read_text()
    assert "비밀" not in raw
    assert any(c.isdigit() for c in raw)  # 숫자는 남는다
    v = json.loads(raw)["errors"][0]["violations"]
    assert any(x["kind"] == "length_out_of_range" and "chars" in x and "min" in x for x in v)


def test_truncated_aborts_without_retry(tmp_path):
    llm = FakeLLM(LLMTruncatedError("cut"), GOOD)
    with pytest.raises(sg.ScriptGenError):
        run(tmp_path, [scene()], llm)
    assert len(llm.calls) == 1
    err = json.loads((tmp_path / "out" / "errors.json").read_text())["errors"][0]
    assert err["error"] == "LLMTruncatedError"


def test_limit_error_aborts_without_retry(tmp_path):
    llm = FakeLLM(LLMLimitError("big"), GOOD)
    with pytest.raises(sg.ScriptGenError):
        run(tmp_path, [scene()], llm)
    assert len(llm.calls) == 1


def test_bad_json_retries_once(tmp_path):
    llm = FakeLLM(LLMResponseError("x"), GOOD)
    result = run(tmp_path, [scene()], llm)
    assert len(llm.calls) == 2 and result["scenes"][0]["llm_calls"] == 2
    llm2 = FakeLLM(LLMResponseError("x"), LLMResponseError("x"), GOOD)
    with pytest.raises(sg.ScriptGenError):
        run(tmp_path, [scene()], llm2)
    assert len(llm2.calls) == 2


def test_max_scenes_exceeded_zero_calls(tmp_path):
    llm = FakeLLM(GOOD)
    with pytest.raises(sg.ScriptLimitError):
        run(tmp_path, [scene() for _ in range(11)], llm)  # 기본 10
    with pytest.raises(sg.ScriptLimitError):
        run(tmp_path, [scene(), scene()], llm, max_scenes=1)
    assert llm.calls == []
    assert not (tmp_path / "out" / "scenes.json").exists()


def test_max_scenes_can_be_raised(tmp_path):
    llm = FakeLLM(*[GOOD] * 11)
    run(tmp_path, [scene() for _ in range(11)], llm, max_scenes=11)
    assert len(llm.calls) == 11


def test_plan_printed_before_first_call(tmp_path):
    events: list[str] = []

    class L(FakeLLM):
        def generate_json(self, *a, **k):
            events.append("call")
            return super().generate_json(*a, **k)

    sg.run_script_gen(
        write_input(tmp_path, [scene(), scene()]), tmp_path / "o", llm=L(GOOD, GOOD),
        model_label="claude-haiku-5-5", say=events.append,
    )
    assert events[0] == "씬 2개, 모델 claude-haiku-5-5, 예상 호출 2회 (재요청 포함 최대 4회)"
    assert events[1:] == ["call", "call"]


def test_invalid_input_makes_no_calls(tmp_path):
    llm = FakeLLM(GOOD)
    bad = copy.deepcopy(scene())
    bad["bullets"] = ["a", "b", "c", "d", "e"]
    with pytest.raises(sg.ScriptInputError):
        run(tmp_path, [bad], llm)
    assert llm.calls == []


# ---- CLI ---------------------------------------------------------------------


def test_cli_mock_default(tmp_path, capsys):
    assert sg.main([str(SAMPLE), "--out", str(tmp_path / "o")]) == 0
    assert (tmp_path / "o" / "scenes.json").exists()
    assert "외부 호출 0회" in capsys.readouterr().out


def test_cli_real_without_key_fails_before_any_call(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(sg, "get_settings", lambda: Settings(_env_file=None))
    assert sg.main([str(SAMPLE), "--out", str(tmp_path / "o"), "--llm", "real"]) == 1
    assert "API 키" in capsys.readouterr().err


def test_cli_real_unsupported_model(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-FAKE")
    monkeypatch.setattr(sg, "get_settings", lambda: Settings(_env_file=None))
    assert sg.main([str(SAMPLE), "--out", str(tmp_path / "o"), "--llm", "real", "--model", "claude-opus-5-5"]) == 1
    assert "claude-haiku-5-5" in capsys.readouterr().err


# ---- API 오류 진단 (ClaudeLLM + 가짜 http) ---------------------------------------

from providers.llm.claude import ClaudeLLM  # noqa: E402

FAKE_KEY = "sk-ant-FAKE-SECRET-KEY-12345"
SECRET_MSG = "SECRET-MESSAGE-TEXT"


def _http_400(message=SECRET_MSG):
    calls: list[int] = []

    def post(url, headers, body):
        calls.append(1)
        err = {
            "type": "error",
            "error": {"type": "invalid_request_error", "message": message},
            "request_id": "req_011CSHoEeqs5C35K",
        }
        return 400, json.dumps(err).encode()

    return post, calls


def _claude(tmp_path, post):
    return ClaudeLLM(FAKE_KEY, cache_dir=tmp_path / "cache", cost_log_path=tmp_path / "cost.jsonl", http_post=post)


def test_400_no_recall_and_files_have_ids_only(tmp_path):
    post, calls = _http_400()
    with pytest.raises(sg.ScriptGenError) as e:
        run(tmp_path, [scene(), scene(), scene()], _claude(tmp_path, post))
    assert len(calls) == 1  # 400 이어도 재요청·다음 씬 호출 없음
    assert len((tmp_path / "cost.jsonl").read_text().splitlines()) == 1  # 비용 로그에 400이 누적되지 않는다
    err = json.loads((tmp_path / "out" / "errors.json").read_text())["errors"][0]
    assert err["error"] == "LLMError" and err["status"] == 400
    assert err["error_type"] == "invalid_request_error" and err["request_id"] == "req_011CSHoEeqs5C35K"
    for name in (tmp_path / "out" / "errors.json", tmp_path / "cost.jsonl"):
        raw = name.read_text()
        assert SECRET_MSG not in raw and FAKE_KEY not in raw
    assert SECRET_MSG in str(e.value.__cause__)  # 원인은 예외에 그대로 남는다


def test_cli_prints_cause_line_with_type_and_message(tmp_path, monkeypatch, capsys):
    post, calls = _http_400(f"bad request {FAKE_KEY} sk-ant-api03-OTHER_key-1 {SECRET_MSG}")
    monkeypatch.setattr(sg, "get_settings", lambda: Settings(_env_file=None))
    monkeypatch.setattr(sg, "get_llm", lambda settings: _claude(tmp_path, post))
    out = tmp_path / "o"
    assert sg.main([str(SAMPLE), "--out", str(out), "--llm", "real"]) == 1
    err = capsys.readouterr().err
    assert "error: Claude 응답 오류 400 invalid_request_error: bad request" in err
    assert SECRET_MSG in err  # 터미널에는 message 앞 200자가 나온다
    assert FAKE_KEY not in err and "sk-ant-api03-OTHER" not in err and "sk-ant-***" in err
    assert "씬 0 대본 생성 실패" in err
    assert len(calls) == 1
    assert SECRET_MSG not in (out / "errors.json").read_text()


def test_non_api_llm_error_has_no_status_fields(tmp_path):
    with pytest.raises(sg.ScriptGenError):
        run(tmp_path, [scene()], FakeLLM(LLMTruncatedError("cut")))
    err = json.loads((tmp_path / "out" / "errors.json").read_text())["errors"][0]
    assert err["error"] == "LLMTruncatedError" and "status" not in err and "error_type" not in err


# ---- 분량 위반 상세, debug-save-raw, replay -----------------------------------------

LONG = GOOD + " " + "가" * 46 + "."  # 마커·문장은 정상, 분량만 초과


def _len_violation(script, target):
    return next(v for v in sg.validate_script(script, target) if v.kind == "length_out_of_range")


def test_length_violation_direction_and_diff():
    n = len(sg.parse_markers(LONG).clean_text)
    over = _len_violation(LONG, 70)
    assert over.detail["direction"] == "over" and over.detail["chars"] == n
    assert over.detail["diff_chars"] == n - 77 and over.detail["diff_from_target"] == n - 70
    under = _len_violation(GOOD, 140)  # 허용 126~154
    assert under.detail["direction"] == "under"
    assert under.detail["diff_chars"] == 126 - len(sg.parse_markers(GOOD).clean_text)
    assert all(isinstance(x, (int, float, str)) for x in under.detail.values())


def test_retry_prompt_has_concrete_numbers():
    # 2단계: 분량 안내를 한 줄로 합쳤다 (직전 문장 수·글자 수, 목표와 허용 범위, 줄이는/늘리는 방법)
    n = len(sg.parse_markers(LONG).clean_text)
    _, user = sg.build_prompts(scene(), sg.validate_script(LONG, 70), LONG)
    assert f"직전 대본은 6문장, {n}자" in user and "목표는 70자(63~77자)" in user and "줄일 때는" in user
    _, user2 = sg.build_prompts(scene(target_chars=140), sg.validate_script(GOOD, 140), GOOD)
    assert "늘릴 때는 새 내용을 더하지 말고 원문을 다른 말로 한 번 더 풀어 말하세요" in user2


def test_describe_numbers_has_no_text():
    line = sg.describe_numbers(_len_violation(LONG, 70))
    assert "초과" in line and "배" in line and "가가가" not in line


def test_errors_json_records_direction_and_diff(tmp_path):
    with pytest.raises(sg.ScriptGenError):
        run(tmp_path, [scene()], FakeLLM(LONG, LONG))
    vs = json.loads((tmp_path / "out" / "errors.json").read_text())["errors"][0]["violations"]
    v = next(x for x in vs if x["kind"] == "length_out_of_range")
    assert v["direction"] == "over" and v["diff_chars"] > 0 and v["diff_from_target"] > 0


def test_debug_raw_off_by_default(tmp_path):
    with pytest.raises(sg.ScriptGenError):
        run(tmp_path, [scene()], FakeLLM(LONG, LONG))
    assert not (tmp_path / "out" / "debug_raw.txt").exists()


def test_debug_raw_saves_failed_attempts_only_there(tmp_path):
    with pytest.raises(sg.ScriptGenError):
        run(tmp_path, [scene()], FakeLLM(LONG, LONG + "다"), debug_save_raw=True)
    raw = (tmp_path / "out" / "debug_raw.txt").read_text()
    assert "시도 1" in raw and "시도 2" in raw and LONG in raw and "length_out_of_range" in raw
    assert "원문 설명입니다" not in raw  # 프롬프트·원문은 넣지 않는다
    assert LONG[:20] not in (tmp_path / "out" / "errors.json").read_text()


def test_debug_raw_not_written_on_success_and_stale_removed(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "debug_raw.txt").write_text("stale")
    run(tmp_path, [scene()], FakeLLM(GOOD), debug_save_raw=True)
    assert not (out / "debug_raw.txt").exists()


def test_debug_raw_invalid_json_attempt(tmp_path):
    with pytest.raises(sg.ScriptGenError):
        run(tmp_path, [scene()], FakeLLM(LLMResponseError("x"), LLMResponseError("x")), debug_save_raw=True)
    assert "저장할 대본 없음" in (tmp_path / "out" / "debug_raw.txt").read_text()


def test_debug_raw_not_written_for_api_error(tmp_path):
    post, _ = _http_400()
    with pytest.raises(sg.ScriptGenError):
        run(tmp_path, [scene()], _claude(tmp_path, post), debug_save_raw=True)
    assert not (tmp_path / "out" / "debug_raw.txt").exists()


@pytest.fixture
def cache_env(tmp_path, monkeypatch):
    """캐시·비용 로그를 tmp 로 돌리고 키는 없는 환경으로 만든다."""
    import providers.llm.claude as claude_mod
    from media import cost_log

    monkeypatch.setattr(claude_mod, "DEFAULT_CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(cost_log, "DEFAULT_LOG_PATH", tmp_path / "default_cost.jsonl")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(sg, "get_settings", lambda: Settings(_env_file=None))
    return tmp_path


def _seed_cache(tmp_path, scenes, responses):
    """가짜 http 로 실제 흐름을 한 번 돌려 캐시를 채운다 (replay 가 같은 프롬프트를 만들게)."""
    queue = list(responses)

    def post(url, headers, body):
        text = json.dumps({"script": queue.pop(0)}, ensure_ascii=False)
        return 200, json.dumps(
            {"content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
             "usage": {"input_tokens": 10, "output_tokens": 10}}
        ).encode()

    llm = ClaudeLLM(FAKE_KEY, cache_dir=tmp_path / "cache", cost_log_path=tmp_path / "seed_cost.jsonl", http_post=post)
    try:
        run(tmp_path, scenes, llm)
    except sg.ScriptGenError:
        pass


def test_replay_uses_cache_without_key_or_network(cache_env, capsys):
    tmp = cache_env
    inp = write_input(tmp, [scene()])
    _seed_cache(tmp, [scene()], [GOOD])
    assert sg.main([str(inp), "--out", str(tmp / "rp"), "--replay"]) == 0  # 키 없음, 소켓 차단
    assert json.loads((tmp / "rp" / "scenes.json").read_text())["scenes"][0]["script"] == GOOD
    assert "캐시 전용(replay)" in capsys.readouterr().out
    assert not (tmp / "default_cost.jsonl").exists()  # 비용 로그를 건드리지 않는다


def test_replay_reports_violations_with_numbers(cache_env, capsys):
    tmp = cache_env
    inp = write_input(tmp, [scene()])
    _seed_cache(tmp, [scene()], [LONG, LONG])  # 1차, 재요청 모두 분량 초과
    n = len(sg.parse_markers(LONG).clean_text)
    assert sg.main([str(inp), "--out", str(tmp / "rp"), "--replay", "--debug-save-raw"]) == 1
    out = capsys.readouterr().out
    assert f"시도 1: 분량 초과: {n}자 (허용 63~77자, 목표 70자" in out and "시도 2: 분량 초과" in out
    assert LONG[:20] not in out  # 본문은 출력하지 않는다
    assert LONG in (tmp / "rp" / "debug_raw.txt").read_text()


def test_replay_cache_miss_when_target_changes(cache_env, capsys):
    tmp = cache_env
    _seed_cache(tmp, [scene()], [GOOD])
    changed = write_input(tmp, [scene(target_chars=140)])  # 프롬프트가 달라진다
    assert sg.main([str(changed), "--out", str(tmp / "rp"), "--replay"]) == 1
    err = capsys.readouterr().err
    assert "캐시 없음" in err and "target_chars" in err
    assert not (tmp / "rp" / "scenes.json").exists()


def test_replay_post_never_reaches_network(cache_env):
    with pytest.raises(sg.LLMError, match="캐시 없음"):
        sg._replay_post("https://example.invalid", {}, b"")


# ---- 문장 수 기반 분량 (sentence_plan, soft 항목) -------------------------------------


@pytest.mark.parametrize(
    ("role", "target", "n"),
    [
        ("intro", 230, 6), ("body", 200, 5), ("outro", 230, 6),  # 샘플 값
        ("intro", 80, 4), ("body", 70, 3), ("outro", 50, 5),  # role 최소 문장 수
        ("body", 100, 3), ("body", 100 + 20, 3), ("body", 140, 4),  # 100/40=2.5 -> 3 (.5 올림)
    ],
)
def test_sentence_plan_n(role, target, n):
    assert sg.sentence_plan(role, target).sentences == n


@pytest.mark.parametrize("role", ["intro", "body", "outro"])
@pytest.mark.parametrize("target", range(30, 700, 13))
def test_sentence_plan_invariants(role, target):
    p = sg.sentence_plan(role, target)
    assert p.sentences >= sg.min_sentences(role, sg.DEFAULT_ITEMS)
    assert p.avg_chars <= sg.MAX_AVG_SENTENCE_CHARS
    assert 15 <= p.min_chars <= p.max_chars <= 50


def test_sentence_plan_min_sentences_by_role():
    # 항목 3개: 기존 값(intro 4 / body 3 / outro 5)과 같다
    assert {r: sg.min_sentences(r, 3) for r in sg.ROLES} == {"intro": 4, "body": 3, "outro": 5}
    assert sg.BASE_SENTENCES == {"intro": 1, "body": 0, "outro": 2}


@pytest.mark.parametrize(
    ("role", "n", "expected"),
    [("intro", 0, 1), ("body", 0, 1), ("outro", 0, 2), ("intro", 1, 2), ("body", 1, 1), ("outro", 1, 3),
     ("intro", 4, 5), ("body", 4, 4), ("outro", 4, 6)],
)
def test_min_sentences_formula(role, n, expected):
    assert sg.min_sentences(role, n) == expected  # max(1, 기본(role) + 항목 수)
    assert sg.sentence_plan(role, 1, n).sentences >= expected


@pytest.mark.parametrize("role", ["intro", "body", "outro"])
@pytest.mark.parametrize("target", [60, 80, 100])
def test_zero_item_scene_length_rules_are_consistent(role, target):
    # 항목 0개(section_title)에 짧은 목표(60~100자)를 줘도 문장 수·문장 길이·분량 범위가 서로 맞는다
    p = sg.sentence_plan(role, target, 0)
    assert p.sentences >= sg.min_sentences(role, 0)
    assert p.sentences == {60: 2, 80: 2, 100: 3}[target]  # round(target/40), .5 는 올림
    assert not p.too_small and p.avg_chars <= sg.MAX_AVG_SENTENCE_CHARS
    assert 15 <= p.min_chars <= p.max_chars <= 50

def test_sentence_plan_increases_n_when_avg_too_long():
    # round(300/40)=8 -> c=37.5 (그대로), 만약 round 가 7 이면 c=42.9. 극단값으로 c>44 증가 규칙 확인.
    p = sg.sentence_plan("body", 4 * 45)  # 180: round(4.5)=5 -> c=36
    assert p.sentences == 5 and p.avg_chars == 36
    p = sg.sentence_plan("body", 3 * 46)  # 138: round(3.45)=3 -> c=46>44 -> N=4, c=34.5
    assert p.sentences == 4 and p.avg_chars == 34.5


def test_sentence_plan_too_small_warning(tmp_path):
    assert sg.sentence_plan("outro", 50).too_small and not sg.sentence_plan("outro", 230).too_small
    lines: list[str] = []
    sg.run_script_gen(
        write_input(tmp_path, [scene(target_chars=70)]), tmp_path / "o", llm=FakeLLM(GOOD),
        model_label="m", say=lines.append,
    )
    assert not any("경고" in x for x in lines)
    lines.clear()
    with pytest.raises(sg.ScriptGenError):
        sg.run_script_gen(
            write_input(tmp_path, [scene(role="outro", target_chars=50)]), tmp_path / "o",
            llm=FakeLLM(GOOD, GOOD), model_label="m", say=lines.append,
        )
    assert any("경고" in x and "최소 5문장" in x for x in lines)


def test_prompt_uses_sentence_plan_and_priority():
    for role, target in [("intro", 230), ("body", 200), ("outro", 230)]:
        p = sg.sentence_plan(role, target)
        system, _ = sg.build_prompts(scene(role=role, target_chars=target))
        # 2단계: 문장당 범위(lo~hi) 대신 "문장당 약 c자, 어떤 문장도 L자 이하" (L 은 프롬프트 전용, 검사는 50자)
        assert f"**정확히 {p.sentences}문장**, 문장당 약 {p.avg_chars:.0f}자, 어떤 문장도 {sg.PROMPT_SENTENCE_CHARS}자 이하" in system
        assert "문장 수를 지키는 것이 글자 수를 맞추는 것보다 우선" in system
        assert "{{N}}" not in system and "{{L}}" not in system  # 치환 누락 없음


SIX = " ".join(["가나다라마바사아자차카타파하가나다라마바사."] * 6)  # 문장 6개, 문장당 약 20자


def test_soft_sentence_count_records_only():
    marked = GOOD  # 5문장
    vs = sg.soft_violations(marked, "body", 200)  # 기대 5문장 -> 일치
    assert "sentence_count" not in [v.kind for v in vs]
    vs = sg.soft_violations(marked, "body", 70)  # 기대 3문장 -> 2개 초과
    sc = next(v for v in vs if v.kind == "sentence_count")
    assert sc.soft and sc.detail == {"found": 5, "expected": 3, "direction": "over", "diff_sentences": 2}
    assert sc.as_dict()["soft"] is True


def test_soft_too_short_sentence():
    vs = sg.soft_violations("{{e1}}짧아요. {{e2}}둘째 문장은 조금 더 길게 써 봅니다. {{e3}}셋째 문장도 이만큼은 길게 써 봅니다.", "body", 60)
    short = [v for v in vs if v.kind == "sentence_too_short"]
    assert len(short) == 1 and short[0].detail["sentence"] == 1 and short[0].soft


def test_soft_violation_does_not_fail_or_retry(tmp_path):
    # GOOD: 분량·마커·문장 길이는 통과, 문장 수(5)는 body 70 기대(3)와 다르다 -> 합격, 재요청 없음
    llm = FakeLLM(GOOD)
    result = run(tmp_path, [scene()], llm)
    assert len(llm.calls) == 1 and result["scenes"][0]["llm_calls"] == 1
    st = result["scenes"][0]
    assert st["sentences"] == 5 and st["sentences_planned"] == 3
    assert any(v["kind"] == "sentence_count" and v["soft"] for v in st["soft"])
    assert (tmp_path / "out" / "scenes.json").exists()


def test_validate_script_unchanged_by_soft_rules():
    assert sg.validate_script(GOOD, 70) == []  # 문장 수가 달라도 hard 위반 없음


def test_retry_guidance_leads_with_sentence_count_and_numbers(tmp_path):
    # 분량 초과 + 문장 수 불일치 -> 재요청 프롬프트의 첫 항목이 문장 수를 앞세운 분량 안내 한 줄 (2단계: 따로 말하던 안내를 합침)
    llm = FakeLLM(LONG, GOOD)
    run(tmp_path, [scene()], llm)
    retry_user = llm.calls[1][1]
    items = [ln for ln in retry_user.splitlines() if ln.startswith("- ")]
    assert items[0].startswith("- 분량을 다시 맞추세요. 정확히 3문장, 문장당 약 23자")
    assert "직전 대본은 6문장" in items[0] and len([ln for ln in items if "문장" in ln and "자" in ln]) == 1
    under = sg.build_prompts(scene(role="outro", target_chars=230), sg.soft_violations(GOOD, "outro", 230), GOOD)[1]
    assert "정확히 6문장" in under and "직전 대본은 5문장" in under  # GOOD 은 5문장, outro 230 은 6문장 기대


def test_errors_json_soft_flagged_numbers_only(tmp_path):
    with pytest.raises(sg.ScriptGenError):
        run(tmp_path, [scene()], FakeLLM(LONG, LONG))
    raw = (tmp_path / "out" / "errors.json").read_text()
    vs = json.loads(raw)["errors"][0]["violations"]
    sc = next(v for v in vs if v["kind"] == "sentence_count")
    assert sc["soft"] is True and sc["found"] == 6 and sc["expected"] == 3
    assert "가가가" not in raw


# ---- 항목 수 일반화 (1~4개, 0개) -----------------------------------------------------


def _script_with(n):
    return " ".join(f"{{{{e{i}}}}}항목을 봅니다." for i in range(1, n + 1))


@pytest.mark.parametrize("n", [0, 1, 2, 3, 4])
def test_validate_script_marker_count_follows_n(n):
    ok = _script_with(n) or "마커 없이 제목만 풀어 줍니다."
    target = len(sg.parse_markers(ok).clean_text)
    assert not [v for v in sg.validate_script(ok, target, n) if v.kind.startswith("marker")]
    wrong = sg.validate_script(ok, target, n + 1)
    assert [v.kind for v in wrong if v.kind.startswith("marker")] == ["marker_set"]


def test_zero_markers_rejects_any_marker_and_four_checks_order():
    s = "{{e1}}하나를 봅니다."
    assert any(v.kind == "marker_set" for v in sg.validate_script(s, 10, 0))
    four = "{{e1}}가. {{e2}}나. {{e4}}라. {{e3}}다."
    assert any(v.kind == "marker_order" for v in sg.validate_script(four, 10, 4))


def test_validate_script_default_is_three_markers():
    assert sg.validate_script(GOOD, 70) == sg.validate_script(GOOD, 70, 3) == []


@pytest.mark.parametrize("n", [1, 2, 3, 4])
@pytest.mark.parametrize("role", ["intro", "body", "outro"])
def test_mock_script_valid_for_n_items(role, n):
    sc = scene(role=role, target_chars=230 if role != "body" else 200, bullets=["키워드%d" % i for i in range(n)])
    script = sg.template_script(sc)
    assert sg.validate_script(script, sc["target_chars"], n) == []
    assert [m.id for m in sg.parse_markers(script).markers] == [f"e{i}" for i in range(1, n + 1)]


@pytest.mark.parametrize("role", ["intro", "body", "outro"])
def test_mock_script_zero_items_has_no_marker(role):
    sc = scene(role=role, target_chars=80, bullets=[], template="section_title", title="OSI 7계층")
    script = sg.template_script(sc)
    assert sg.parse_markers(script).markers == []
    assert sg.validate_script(script, 80, 0) == []


def test_mock_outro_summary_never_exceeds_sentence_limit():
    # 키워드가 길어 요약 문장이 50자를 넘던 경우(bad_deck 마지막 씬): 나열하지 않고 짧은 문장으로 바꾼다
    sc = scene(role="outro", target_chars=230, bullets=["가" * 15, "나" * 15, "다" * 15])
    script = sg.template_script(sc)
    assert sg.validate_script(script, 230, 3) == []
    assert all(len(x) <= 50 for x in sg.split_sentences(sg.parse_markers(script).clean_text))


GOLDEN = json.loads((Path(__file__).parent / "golden" / "script_gen_3items_before.json").read_text(encoding="utf-8"))


def test_three_item_sentence_plan_unchanged():
    for g in GOLDEN["sentence_plan"]:
        p = sg.sentence_plan(g["role"], g["target"])
        assert list(vars(p).values()) == g["plan"], g
        assert vars(sg.sentence_plan(g["role"], g["target"], 3)) == vars(p)


def test_three_item_mock_script_unchanged_except_over_long_sentences():
    changed = 0
    for g in GOLDEN["template_script"]:
        sc = {**g["scene"], "template": "title_bullets"}
        new = sg.template_script(sc)
        # 마무리 고정 문장이 "다음 강의에서 이어서 만나요."(예고) -> "지금까지 핵심을 짚어 봤어요."로 바뀐 것만 맞춰 비교한다
        g = {**g, "script": g["script"].replace("다음 강의에서 이어서 만나요.", "지금까지 핵심을 짚어 봤어요.")}
        if new == g["script"]:
            continue
        # 달라도 되는 경우: 예전 대본에 50자 초과 문장이 있어 mock 이 실패하던 때뿐
        old_kinds = [v.kind for v in sg.validate_script(g["script"], sc["target_chars"])]
        assert "sentence_too_long" in old_kinds and sc["role"] == "outro", g["scene"]
        assert all(len(x) <= 50 for x in sg.split_sentences(sg.parse_markers(new).clean_text))
        changed += 1
    assert changed == 6  # 15자 키워드 3개짜리 outro 를 6가지 목표로 만든 경우뿐


# 3개짜리 씬의 프롬프트에 기존 규칙이 전부 남아 있다 (script.md 를 N개로 일반화한 뒤에도)
RULE_PHRASES = {
    "구어체": "구어체로 씁니다",
    "한 문장 50자": "한 문장은 50자 이내입니다",
    "화면 글 그대로 읽지 않기": "그대로 읽지 마세요",
    "마커 각 한 번": "각각 정확히 한 번씩",
    "마커 순서": "순서는 e1 → e2 → e3입니다",
    "마커 위치": "처음 말하는 구절 바로 앞",
    "마커 번호와 키워드 대응": "같은 번호(eN)의 키워드",
    "마커 형식": "{{e숫자}} 형식 외의 중괄호는 쓰지 않습니다",
    "문장 수 우선": "문장 수를 지키는 것이 글자 수를 맞추는 것보다 우선",
    "분량 범위": "63자 이상 77자 이하",
    "문장 늘리거나 줄이지 않기": "문장을 더 만들거나 줄이지 말고",
    "원문 충실": "새로 만들지 마세요",
    "원문 없는 예시 금지": "원문에 없는 예시, 통계, 연도, 고유명사, 약어 풀이를 추가하면 안 됩니다",
    "JSON 출력": '{"script": "<대본>"}',
}


@pytest.mark.parametrize("role", ["intro", "body", "outro"])
def test_three_item_prompt_keeps_every_rule(role):
    system, user = sg.build_prompts(scene(role=role, target_chars=70))
    for name, phrase in RULE_PHRASES.items():
        assert phrase in system, name
    assert f"정확히 {sg.sentence_plan(role, 70, 3).sentences}문장" in system
    assert "키워드 3개" in system and "{{MARKER" not in system and "{{COUNT" not in system
    assert "e1: 하나\ne2: 둘\ne3: 셋" in user and "원문 설명입니다." in user


@pytest.mark.parametrize("n", [1, 2, 4])
def test_prompt_follows_item_count(n):
    sc = scene(bullets=[f"항목{i}" for i in range(n)])
    system, user = sg.build_prompts(sc)
    assert f"키워드 {n}개" in system and f"e{n}: 항목{n - 1}" in user and f"e{n + 1}:" not in user
    assert f"순서는 {' → '.join(f'e{i}' for i in range(1, n + 1))}" in system
    assert f"{{{{e{n + 1}}}}}" not in system.split("예:")[0]  # 없는 번호의 마커를 요구하지 않는다


def test_prompt_zero_items_forbids_markers_and_stays_in_title():
    system, user = sg.build_prompts(scene(bullets=[], template="section_title", source_text=""))
    assert "마커 {{e숫자}}를 하나도 쓰지 않고" in system and "제목 범위 안에서만" in system
    assert "e1:" not in user and "제목 범위 안에서만 쓰세요" in user
    assert "처음 말하는 구절 바로 앞" not in system  # 마커 규칙은 빠지고 나머지 규칙은 남는다
    assert "새로 만들지 마세요" in system and "정확히" in system


def test_retry_guidance_names_expected_markers():
    vs = [sg.Violation("marker_set", {"found": 1, "expected": 4})]
    assert "{{e1}}, {{e2}}, {{e3}}, {{e4}}" in sg.build_prompts(scene(bullets=list("abcd")), vs, "x")[1]
    zero = sg.build_prompts(scene(bullets=[], template="section_title"), vs, "x")[1]
    assert "마커를 쓰지 마세요" in zero


def test_run_script_gen_passes_template_and_n_markers(tmp_path):
    sc = scene(bullets=["하나", "둘"], target_chars=70)
    valid = sg.template_script({**sc, "template": "title_bullets"})
    assert sg.validate_script(valid, 70, 2) == []
    llm = FakeLLM(valid)
    result = run(tmp_path, [sc], llm)
    out = json.loads((tmp_path / "out" / "scenes.json").read_text())["scenes"][0]
    assert out["template"] == "title_bullets" and out["bullets"] == ["하나", "둘"]
    assert result["scenes"][0]["markers"] == ["e1", "e2"]


# ---- --allow-length-warning (기본 꺼짐) ---------------------------------------------

SWAPPED = GOOD.replace("{{e1}}", "{{e9}}").replace("{{e2}}", "{{e1}}").replace("{{e9}}", "{{e2}}")
LONG_SENTENCE = "{{e1}}" + "가" * 54 + ". 이어서 {{e2}}둘을 볼게요. 마지막은 {{e3}}셋이에요."  # 분량 범위 안(목표=실제), 문장만 55자
LONG_SENTENCE_TARGET = len(sg.parse_markers(LONG_SENTENCE).clean_text)


def run_flag(tmp_path, scenes, llm, say=lambda s: None, **kw):
    return sg.run_script_gen(
        write_input(tmp_path, scenes), tmp_path / "out", llm=llm, model_label="claude-haiku-5-5", say=say, **kw
    )


def result_json(tmp_path):
    return json.loads((tmp_path / "out" / "result.json").read_text(encoding="utf-8"))


def test_flag_length_only_passes_with_numbers(tmp_path):
    llm = FakeLLM(LONG, LONG)
    result = run_flag(tmp_path, [scene()], llm, allow_length_warning=True)
    assert len(llm.calls) == 2
    assert (tmp_path / "out" / "scenes.json").exists() and not (tmp_path / "out" / "errors.json").exists()
    st = result["scenes"][0]
    assert st["llm_calls"] == 2
    [w] = st["length_warnings"]
    n = len(sg.parse_markers(LONG).clean_text)
    assert w["kind"] == "length_out_of_range" and w["chars"] == n and w["target"] == 70
    assert (w["min"], w["max"], w["direction"]) == (63.0, 77.0, "over")
    assert result["allow_length_warning"] is True and result["length_warning_scenes"] == [0]
    assert sg.LENGTH_WARNING_NOTE in result["notes"]
    assert result_json(tmp_path) == result


def test_flag_sentence_too_long_only_passes(tmp_path):
    sc = scene(target_chars=LONG_SENTENCE_TARGET)
    assert [v.kind for v in sg.validate_script(LONG_SENTENCE, LONG_SENTENCE_TARGET)] == ["sentence_too_long"]
    llm = FakeLLM(LONG_SENTENCE, LONG_SENTENCE)
    result = run_flag(tmp_path, [sc], llm, allow_length_warning=True)
    [w] = result["scenes"][0]["length_warnings"]
    assert w == {"kind": "sentence_too_long", "sentence": 1, "chars": 55, "max": 50}


def test_flag_both_length_and_sentence_pass(tmp_path):
    bad = GOOD + " " + "가" * 55 + "."
    result = run_flag(tmp_path, [scene()], FakeLLM(bad, bad), allow_length_warning=True)
    assert {w["kind"] for w in result["scenes"][0]["length_warnings"]} == {"length_out_of_range", "sentence_too_long"}


@pytest.mark.parametrize(
    "bad",
    [
        GOOD.replace("{{e1}}", "{{ e1 }}") + " " + "가" * 55 + ".",  # marker_format
        GOOD.replace("{{e1}}", "{{e2}}", 1).replace("{{e3}}", "") + " " + "가" * 55 + ".",  # marker_set + 중복 (보정 불가)
        SWAPPED + " " + "가" * 55 + ".",  # marker_order
        GOOD + "{{e1}} " + "가" * 55 + ".",  # marker_duplicate
        "가" * 100 + ".",  # 마커 0개 + 분량
        "",  # empty_script
    ],
)
def test_flag_marker_and_empty_violations_still_abort(tmp_path, bad):
    llm = FakeLLM(bad, bad)
    with pytest.raises(sg.ScriptGenError):  # steps: 기본 title_bullets 는 마커 순서가 달라도 통과한다 (ANY_ORDER_TEMPLATES)
        run_flag(tmp_path, [scene(template="steps")], llm, allow_length_warning=True)
    assert len(llm.calls) == 2
    assert not (tmp_path / "out" / "scenes.json").exists()
    err = json.loads((tmp_path / "out" / "errors.json").read_text())["errors"][0]
    assert err["attempts"] == 2


def test_flag_missing_marker_is_autofixed_with_length_warning(tmp_path):
    # 예전에는 marker_set 이면 중단했다. 이제 빠진 마커만 넣고(경고) 분량 위반은 길이 경고로 통과한다
    bad = GOOD.replace("{{e3}}", "") + " " + "가" * 55 + "."
    llm = FakeLLM(bad, bad)
    result = run_flag(tmp_path, [scene(template="steps")], llm, allow_length_warning=True)
    assert len(llm.calls) == 2 and not (tmp_path / "out" / "errors.json").exists()
    assert result["warnings"] == ["marker_autofixed: scene 1, e3"]
    assert result["scenes"][0]["markers"] == ["e1", "e2", "e3"]


def test_flag_invalid_json_on_second_attempt_aborts_even_if_first_was_length_only(tmp_path):
    llm = FakeLLM(LONG, LLMResponseError("bad"))
    with pytest.raises(sg.ScriptGenError):
        run_flag(tmp_path, [scene()], llm, allow_length_warning=True)
    err = json.loads((tmp_path / "out" / "errors.json").read_text())["errors"][0]
    assert [v["kind"] for v in err["violations"]] == ["invalid_json"]


def test_flag_api_errors_still_abort_without_retry(tmp_path):
    llm = FakeLLM(LLMTruncatedError("cut"), GOOD)
    with pytest.raises(sg.ScriptGenError):
        run_flag(tmp_path, [scene()], llm, allow_length_warning=True)
    assert len(llm.calls) == 1


def test_flag_no_warning_when_first_attempt_passes(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    off = run_flag(tmp_path / "a", [scene()], FakeLLM(GOOD), allow_length_warning=False)
    llm = FakeLLM(GOOD)
    on = run_flag(tmp_path / "b", [scene()], llm, allow_length_warning=True)
    assert len(llm.calls) == 1
    assert "length_warnings" not in on["scenes"][0] and on["length_warning_scenes"] == []
    assert sg.LENGTH_WARNING_NOTE not in on["notes"]
    assert off["scenes"] == on["scenes"] and off["notes"] == on["notes"]
    assert (tmp_path / "a" / "out" / "scenes.json").read_bytes() == (tmp_path / "b" / "out" / "scenes.json").read_bytes()


def test_flag_retry_success_is_not_a_warning(tmp_path):
    result = run_flag(tmp_path, [scene()], FakeLLM(LONG, GOOD), allow_length_warning=True)
    assert result["scenes"][0]["llm_calls"] == 2 and "length_warnings" not in result["scenes"][0]


def test_flag_warned_scene_does_not_stop_next_scenes(tmp_path):
    llm = FakeLLM(LONG, LONG, GOOD)
    result = run_flag(tmp_path, [scene(), scene()], llm, allow_length_warning=True)
    assert len(llm.calls) == 3 and result["length_warning_scenes"] == [0]
    assert [s["scene_index"] for s in result["scenes"]] == [0, 1]
    assert len(json.loads((tmp_path / "out" / "scenes.json").read_text())["scenes"]) == 2


def test_flag_terminal_output_has_scene_number_and_numbers_but_no_body(tmp_path):
    secret = GOOD + " 비밀본문" + "가" * 46 + "."
    out: list[str] = []
    run_flag(tmp_path, [scene(), scene(source_text="비밀원문")], FakeLLM(GOOD, secret, secret), say=out.append, allow_length_warning=True)
    text = "\n".join(out)
    assert out[1].startswith("길이 경고 허용: 켜짐")
    assert "⚠ 경고 통과: 씬 1 — 분량 초과:" in text and "허용 63~77자" in text
    assert "⚠ 길이 경고로 통과한 씬 1개: [1]" in text
    assert "비밀본문" not in text and "비밀원문" not in text and "씬 0 —" not in text
    blob = (tmp_path / "out" / "result.json").read_text(encoding="utf-8")
    assert "비밀본문" not in blob and "비밀원문" not in blob


def test_flag_off_aborts_exactly_as_before(tmp_path):
    outs = {}
    for name, kw in (("omitted", {}), ("false", {"allow_length_warning": False})):
        root = tmp_path / name
        root.mkdir()
        events: list[str] = []
        llm = FakeLLM(LONG, LONG)
        with pytest.raises(sg.ScriptGenError) as ei:
            run_flag(root, [scene()], llm, say=events.append, **kw)
        outs[name] = (str(ei.value).replace(str(root), ""), len(llm.calls), events, (root / "out" / "errors.json").read_text(),
                      (root / "out" / "scenes.json").exists())
    assert outs["omitted"] == outs["false"]
    assert outs["omitted"][1] == 2 and outs["omitted"][4] is False
    assert not any("길이 경고" in e or "⚠" in e for e in outs["omitted"][2])


def test_flag_off_result_json_has_no_new_keys(tmp_path):
    result = run_flag(tmp_path, [scene()], FakeLLM(GOOD))
    assert set(result) == {"model", "scene_count", "notes", "scenes"}
    assert "length_warnings" not in result["scenes"][0]


def test_flag_mock_path_off_aborts_on_length(tmp_path):
    sc = scene(target_chars=20)
    assert [v.kind for v in sg.validate_script(sg.template_script(sc), 20) if v.kind != "sentence_count"] == ["length_out_of_range"]
    with pytest.raises(sg.ScriptGenError):
        run_flag(tmp_path, [sc], None)


def test_flag_mock_path_passes_with_warning(tmp_path):
    events: list[str] = []
    result = run_flag(tmp_path, [scene(target_chars=20)], None, say=events.append, allow_length_warning=True)
    [w] = result["scenes"][0]["length_warnings"]
    assert w["kind"] == "length_out_of_range" and result["scenes"][0]["llm_calls"] == 0
    assert any(e.startswith("⚠ 경고 통과: 씬 0") for e in events)


def test_cli_allow_length_warning_flag(tmp_path, capsys):
    data = tmp_path / "in.json"
    data.write_text(json.dumps({"scenes": [scene(target_chars=20)]}, ensure_ascii=False), encoding="utf-8")
    assert sg.main([str(data), "--out", str(tmp_path / "off")]) == 1
    capsys.readouterr()
    assert sg.main([str(data), "--out", str(tmp_path / "on"), "--allow-length-warning"]) == 0
    out = capsys.readouterr().out
    assert "길이 경고 허용: 켜짐" in out and "⚠ 길이 경고로 통과한 씬 1개: [0]" in out
    assert (tmp_path / "on" / "scenes.json").exists() and not (tmp_path / "on" / "errors.json").exists()


def test_length_tolerance_is_single_constant():
    assert sg.LENGTH_TOLERANCE == 0.10
    assert sg.length_range(230) == sg.length_range(230, sg.LENGTH_TOLERANCE)
    assert sg.length_range(230, 0.15) == pytest.approx((195.5, 264.5))
    assert f"±{sg.LENGTH_TOLERANCE:.0%}" in sg.LIMITATION_NOTES[0]


def test_prompt_tolerance_text_matches_constant():
    # script.md 의 허용 폭 문구가 상수와 어긋나면 실패한다 (상수를 바꾸면 프롬프트도 같이 고친다)
    assert f"±{sg.LENGTH_TOLERANCE:.0%}" in sg.PROMPT_PATH.read_text(encoding="utf-8")

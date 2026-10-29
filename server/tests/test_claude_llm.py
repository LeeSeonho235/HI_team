"""ClaudeLLM 테스트. 실제 네트워크 호출 없음 (http_post 가짜 + 소켓 차단)."""

import json
import socket
import urllib.request

import pytest
from pydantic import BaseModel, SecretStr

from core.config import Settings
from providers.factory import get_llm
from providers.llm.claude import (
    THINKING_BY_MODEL,
    ClaudeLLM,
    LLMConfigError,
    LLMError,
    LLMLimitError,
    LLMResponseError,
    LLMTruncatedError,
    estimate_cost,
)
from providers.llm.mock import MockLLM

FAKE_KEY = "sk-ant-FAKE-SECRET-KEY-12345"


class Out(BaseModel):
    script: str


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("테스트에서 실제 네트워크 접근 시도")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


def ok_response(text='{"script": "안녕하세요."}', stop="end_turn", inp=50, out=20) -> bytes:
    return json.dumps(
        {
            "content": [{"type": "text", "text": text}],
            "stop_reason": stop,
            "usage": {"input_tokens": inp, "output_tokens": out},
        }
    ).encode()


class FakeHttp:
    def __init__(self, status=200, body=None):
        self.status, self.body = status, body if body is not None else ok_response()
        self.calls: list[tuple[str, dict, dict]] = []

    def __call__(self, url, headers, body):
        self.calls.append((url, headers, json.loads(body)))
        return self.status, self.body


def make(tmp_path, http=None, **kw):
    http = http or FakeHttp()
    llm = ClaudeLLM(
        FAKE_KEY,
        cache_dir=tmp_path / "cache",
        cost_log_path=tmp_path / "cost.jsonl",
        http_post=http,
        **kw,
    )
    return llm, http


def log_lines(tmp_path):
    p = tmp_path / "cost.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def test_request_shape(tmp_path):
    llm, http = make(tmp_path)
    assert llm.generate_json("시스템", "프롬프트", Out).script == "안녕하세요."
    url, headers, body = http.calls[0]
    assert url == "https://api.anthropic.com/v1/messages"
    assert headers["x-api-key"] == FAKE_KEY
    assert headers["anthropic-version"] == "2023-06-01"
    assert headers["content-type"] == "application/json"
    assert body["model"] == "claude-haiku-5-5"
    assert body["max_tokens"] == 600
    assert body["system"] == "시스템"
    assert body["messages"] == [{"role": "user", "content": "프롬프트"}]
    assert "output_config" not in body  # 구조화 출력 사용 안 함


@pytest.mark.parametrize(
    ("model", "thinking"),
    [("claude-haiku-5-5", {"type": "disabled"}), ("claude-sonnet-5-5", {"type": "between_tools"})],
)
def test_thinking_per_model(tmp_path, model, thinking):
    llm, http = make(tmp_path, model=model)
    llm.generate_json("s", "p", Out)
    assert http.calls[0][2]["thinking"] == thinking
    assert THINKING_BY_MODEL[model] == thinking


@pytest.mark.parametrize("model", ["claude-opus-5-5", "claude-fable-5-1", "claude-unknown-9"])
def test_unsupported_model_blocked_without_call(tmp_path, model):
    http = FakeHttp()
    with pytest.raises(LLMConfigError) as e:
        ClaudeLLM(FAKE_KEY, model=model, http_post=http, cache_dir=tmp_path)
    assert "claude-haiku-5-5" in str(e.value) and "claude-sonnet-5-5" in str(e.value)
    assert http.calls == []


def test_missing_key_is_config_error(tmp_path):
    with pytest.raises(LLMConfigError):
        ClaudeLLM(None, cache_dir=tmp_path)


def test_input_limit_zero_calls(tmp_path):
    llm, http = make(tmp_path, max_input_chars=100)
    with pytest.raises(LLMLimitError):
        llm.generate_json("s" * 60, "p" * 41, Out)
    assert http.calls == []
    assert log_lines(tmp_path) == []


def test_input_at_limit_is_allowed(tmp_path):
    llm, http = make(tmp_path, max_input_chars=100)
    llm.generate_json("s" * 60, "p" * 40, Out)
    assert len(http.calls) == 1


def test_cache_second_call_zero_http(tmp_path):
    llm, http = make(tmp_path)
    a = llm.generate_json("s", "p", Out)
    assert llm.last_cached is False
    b = llm.generate_json("s", "p", Out)
    assert a == b and llm.last_cached is True
    assert len(http.calls) == 1
    lines = log_lines(tmp_path)
    assert [x["cached"] for x in lines] == [False, True]
    assert lines[1]["input_tokens"] == 0 and lines[1]["cost_usd_estimate"] == 0.0


def test_cache_key_depends_on_model_prompt_and_params(tmp_path):
    llm, http = make(tmp_path)
    llm.generate_json("s", "p", Out)
    llm.generate_json("s", "p2", Out)
    make(tmp_path, http=http, model="claude-sonnet-5-5")[0].generate_json("s", "p", Out)
    make(tmp_path, http=http, max_tokens=300)[0].generate_json("s", "p", Out)
    assert len(http.calls) == 4


def test_cost_log_fields_and_no_secrets(tmp_path):
    llm, _ = make(tmp_path)
    llm.generate_json("비밀 시스템 문구", "비밀 프롬프트 문구", Out)
    raw = (tmp_path / "cost.jsonl").read_text()
    assert FAKE_KEY not in raw and "비밀" not in raw and "안녕하세요" not in raw
    entry = json.loads(raw)
    assert entry["provider"] == "anthropic" and entry["model"] == "claude-haiku-5-5"
    assert (entry["input_tokens"], entry["output_tokens"]) == (50, 20)
    assert entry["cached"] is False and entry["status"] == 200
    assert entry["estimated"] is True
    assert entry["cost_usd_estimate"] == pytest.approx(estimate_cost(50, 20, "claude-haiku-5-5"))
    assert "lower bound" in entry["price_note"]  # Haiku "From" 가격


def test_estimate_unknown_model_is_none():
    assert estimate_cost(1, 1, "nope") is None


def test_truncated_is_error_without_second_call(tmp_path):
    llm, http = make(tmp_path, http=FakeHttp(body=ok_response(stop="max_tokens")))
    with pytest.raises(LLMTruncatedError):
        llm.generate_json("s", "p", Out)
    assert len(http.calls) == 1
    assert list((tmp_path / "cache").glob("*")) == [] if (tmp_path / "cache").exists() else True


def test_unexpected_stop_reason(tmp_path):
    llm, _ = make(tmp_path, http=FakeHttp(body=ok_response(stop="refusal")))
    with pytest.raises(LLMError):
        llm.generate_json("s", "p", Out)


def test_thinking_blocks_ignored_and_fence_stripped(tmp_path):
    body = json.dumps(
        {
            "content": [
                {"type": "thinking", "thinking": "음...", "signature": "x"},
                {"type": "text", "text": '```json\n{"script": "펜스"}\n```'},
            ],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }
    ).encode()
    llm, _ = make(tmp_path, http=FakeHttp(body=body))
    assert llm.generate_json("s", "p", Out).script == "펜스"


@pytest.mark.parametrize("text", ["그냥 문장", '{"other": 1}', "[1,2]"])
def test_bad_json_is_response_error_and_not_cached(tmp_path, text):
    llm, http = make(tmp_path, http=FakeHttp(body=ok_response(text=text)))
    with pytest.raises(LLMResponseError):
        llm.generate_json("s", "p", Out)
    with pytest.raises(LLMResponseError):
        llm.generate_json("s", "p", Out)
    assert len(http.calls) == 2  # 검증 실패는 캐시하지 않는다


def test_http_error_message_has_type_and_no_key(tmp_path):
    err = json.dumps(
        {
            "type": "error",
            "error": {"type": "authentication_error", "message": f"invalid x-api-key {FAKE_KEY}"},
            "request_id": "req_1",
        }
    ).encode()
    llm, _ = make(tmp_path, http=FakeHttp(status=401, body=err))
    with pytest.raises(LLMError) as e:
        llm.generate_json("s", "p", Out)
    msg = str(e.value)
    assert "401" in msg and "authentication_error" in msg and FAKE_KEY not in msg
    assert log_lines(tmp_path)[0]["status"] == 401


def test_network_error_logged(tmp_path):
    def down(url, headers, body):
        raise LLMError("network error: URLError")

    llm = ClaudeLLM(FAKE_KEY, cache_dir=tmp_path / "c", cost_log_path=tmp_path / "cost.jsonl", http_post=down)
    with pytest.raises(LLMError):
        llm.generate_json("s", "p", Out)
    assert log_lines(tmp_path)[0]["status"] == "network_error"


def test_key_not_in_repr_or_exceptions(tmp_path):
    llm, _ = make(tmp_path)
    assert FAKE_KEY not in repr(llm) and FAKE_KEY not in str(llm)
    with pytest.raises(LLMError) as e:
        llm.generate_json("s", "p", Out, images=["x"])
    assert FAKE_KEY not in str(e.value)


def test_secretstr_accepted(tmp_path):
    llm = ClaudeLLM(SecretStr(FAKE_KEY), cache_dir=tmp_path, http_post=FakeHttp(), cost_log_path=tmp_path / "l")
    assert llm.generate_json("s", "p", Out).script


def test_key_read_from_env_as_secretstr(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    s = Settings(_env_file=None)
    assert isinstance(s.anthropic_api_key, SecretStr)
    assert FAKE_KEY not in repr(s) and FAKE_KEY not in str(s)


def test_factory_default_is_mock_and_real_builds_claude(monkeypatch):
    assert isinstance(get_llm(Settings(_env_file=None, provider_mode="mock")), MockLLM)
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    llm = get_llm(Settings(_env_file=None, provider_mode="real"))
    assert isinstance(llm, ClaudeLLM) and llm.model == "claude-haiku-5-5"
    assert llm.max_tokens == 600 and llm.max_input_chars == 5000


def test_factory_real_with_unsupported_model(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    with pytest.raises(LLMConfigError):
        get_llm(Settings(_env_file=None, provider_mode="real", llm_model="claude-opus-5-5"))


# ---- 오류 진단 (원인 문구, 파일에는 식별자만, 키 형태 가림) -------------------------


def api_error(etype="invalid_request_error", message="bad", request_id="req_011CSHoEeqs5C35K", status=400):
    body = json.dumps(
        {"type": "error", "error": {"type": etype, "message": message}, "request_id": request_id}
    ).encode()
    return FakeHttp(status=status, body=body)


def test_error_message_format_and_attrs(tmp_path):
    llm, _ = make(tmp_path, http=api_error(message="credit balance is too low"))
    with pytest.raises(LLMError) as e:
        llm.generate_json("s", "p", Out)
    assert str(e.value) == "Claude 응답 오류 400 invalid_request_error: credit balance is too low"
    assert (e.value.status, e.value.error_type, e.value.request_id) == (
        400,
        "invalid_request_error",
        "req_011CSHoEeqs5C35K",
    )


def test_error_message_truncated_to_200_and_key_like_scrubbed(tmp_path):
    other_key = "sk-ant-api03-ABCdef_123-xyz"
    msg = f"bad key {other_key} and {FAKE_KEY} " + "x" * 400
    llm, _ = make(tmp_path, http=api_error(message=msg))
    with pytest.raises(LLMError) as e:
        llm.generate_json("s", "p", Out)
    text = str(e.value)
    assert other_key not in text and FAKE_KEY not in text and "sk-ant-***" in text
    assert len(text.split(": ", 1)[1]) <= 200 + len("invalid_request_error: ")


def test_cost_log_gets_error_type_and_request_id_but_not_message(tmp_path):
    llm, _ = make(tmp_path, http=api_error(message="SECRET-MESSAGE-TEXT"))
    with pytest.raises(LLMError):
        llm.generate_json("s", "p", Out)
    raw = (tmp_path / "cost.jsonl").read_text()
    entry = json.loads(raw)
    assert entry["status"] == 400 and entry["error_type"] == "invalid_request_error"
    assert entry["request_id"] == "req_011CSHoEeqs5C35K"
    assert "SECRET-MESSAGE-TEXT" not in raw and FAKE_KEY not in raw


def test_untrusted_type_and_request_id_not_written(tmp_path):
    llm, _ = make(tmp_path, http=api_error(etype=f"weird {FAKE_KEY}", request_id="not an id with spaces"))
    with pytest.raises(LLMError) as e:
        llm.generate_json("s", "p", Out)
    entry = json.loads((tmp_path / "cost.jsonl").read_text())
    assert "error_type" not in entry and "request_id" not in entry
    assert e.value.error_type is None and FAKE_KEY not in str(e.value)


def test_non_json_error_body(tmp_path):
    llm, _ = make(tmp_path, http=FakeHttp(status=502, body=b"<html>bad gateway</html>"))
    with pytest.raises(LLMError) as e:
        llm.generate_json("s", "p", Out)
    assert str(e.value).startswith("Claude 응답 오류 502 unknown")

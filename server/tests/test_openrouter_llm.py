"""OpenRouterLLM (AI 도우미용): 가짜 http_post 만 쓴다. 실제 호출 없음. 키는 실행 중에 이어 붙여 만든다."""

import json

import pytest
from pydantic import BaseModel

from core.config import Settings
from providers.factory import get_assist_llm
from providers.llm.assist_mock import AssistMockLLM
from providers.llm.claude import LLMConfigError, LLMError, LLMLimitError, LLMResponseError, LLMTruncatedError
from providers.llm.openrouter import OpenRouterLLM

KEY = "sk-" + "or-" + "TESTONLYFAKE1234567890"


class Out(BaseModel):
    a: int


def reply(content='{"a": 1}', finish="stop", usage=None, status=200):
    body = {"choices": [{"message": {"content": content}, "finish_reason": finish}], "usage": usage or {"prompt_tokens": 10, "completion_tokens": 5}}
    return lambda url, headers, payload, timeout=None: (status, json.dumps(body).encode())


def make(tmp_path, post, **kw):
    return OpenRouterLLM(KEY, model="m/x", cost_log_path=tmp_path / "cost.jsonl", http_post=post, **kw)


def test_success_and_cost_log_has_provider_but_no_key_or_text(tmp_path):
    seen = {}

    def post(url, headers, payload, timeout=None):
        seen.update(url=url, headers=headers, body=json.loads(payload), timeout=timeout)
        return reply('```json\n{"a": 2}\n```', usage={"prompt_tokens": 7, "completion_tokens": 3, "cost": 0.0012})(url, headers, payload)

    out = make(tmp_path, post).generate_json("sys", "usr", Out, timeout=5)
    assert out.a == 2 and seen["timeout"] == 5 and seen["headers"]["Authorization"] == f"Bearer {KEY}"
    assert seen["body"]["max_tokens"] == 1500 and seen["body"]["messages"][1] == {"role": "user", "content": "usr"}
    line = (tmp_path / "cost.jsonl").read_text()
    entry = json.loads(line)
    assert entry["provider"] == "openrouter" and entry["input_tokens"] == 7 and entry["cost_usd_estimate"] == 0.0012
    assert KEY not in line and "usr" not in line


def test_input_limit_blocks_the_call(tmp_path):
    def post(*a, **k):
        raise AssertionError("호출하면 안 된다")

    with pytest.raises(LLMLimitError):
        make(tmp_path, post, max_input_chars=5).generate_json("sys", "usr-too-long", Out)


def test_api_error_scrubs_the_key(tmp_path):
    body = {"error": {"type": "auth", "message": f"bad key {KEY} for anthropic"}}
    post = lambda *a, **k: (401, json.dumps(body).encode())  # noqa: E731
    with pytest.raises(LLMError) as e:
        make(tmp_path, post).generate_json("s", "u", Out)
    assert KEY not in str(e.value) and e.value.status == 401
    assert KEY not in (tmp_path / "cost.jsonl").read_text()


def test_truncated_bad_json_and_empty_are_errors(tmp_path):
    with pytest.raises(LLMTruncatedError):
        make(tmp_path, reply(finish="length")).generate_json("s", "u", Out)
    with pytest.raises(LLMResponseError):
        make(tmp_path, reply("not json")).generate_json("s", "u", Out)
    with pytest.raises(LLMResponseError):
        make(tmp_path, reply('{"a": "x"}')).generate_json("s", "u", Out)
    with pytest.raises(LLMResponseError):
        make(tmp_path, reply("")).generate_json("s", "u", Out)
    with pytest.raises(LLMResponseError):
        make(tmp_path, lambda *a, **k: (200, b"[]")).generate_json("s", "u", Out)


def test_missing_key_or_model_is_a_config_error_and_repr_hides_key(tmp_path):
    for key in (None, "", "  "):
        with pytest.raises(LLMConfigError):
            OpenRouterLLM(key)
    with pytest.raises(LLMConfigError):
        OpenRouterLLM(KEY, model=" ")
    assert KEY not in repr(make(tmp_path, reply()))
    with pytest.raises(LLMConfigError):
        make(tmp_path, reply()).generate_json("s", "u", Out, images=["x.png"])


def test_factory_mock_key_missing_and_set():
    assert isinstance(get_assist_llm(Settings(_env_file=None, assist_provider="mock")), AssistMockLLM)
    with pytest.raises(LLMConfigError):
        get_assist_llm(Settings(_env_file=None, assist_provider="auto"))
    llm = get_assist_llm(Settings(_env_file=None, openrouter_api_key=KEY, assist_llm_model="m/y", assist_max_tokens=900))
    assert isinstance(llm, OpenRouterLLM) and llm.model == "m/y" and llm.max_tokens == 900
    assert Settings(_env_file=None).llm_model == "claude-haiku-5-5"  # 기존 설정은 그대로

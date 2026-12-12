"""AI 서비스 주소 설정 (ANTHROPIC_BASE_URL, ELEVENLABS_BASE_URL, OPENROUTER_BASE_URL). 설치형에서 회사 게이트웨이·프록시를 거칠 때 쓴다.

기본값은 예전 주소와 같아야 하고(설정하지 않으면 바이트까지 같은 요청), 바꾸면 그 주소로만 보낸다. 실제 호출 없음 (가짜 http_post).
"""

import json

import pytest
from pydantic import BaseModel

from core.config import Settings, clean_base_url
from providers.factory import get_assist_llm, get_llm, get_tts
from providers.llm.claude import ClaudeLLM, LLMConfigError
from providers.llm.openrouter import OpenRouterLLM
from providers.tts.elevenlabs import ElevenLabsTTS, TTSConfigError

BASE_ENVS = ("ANTHROPIC_BASE_URL", "ELEVENLABS_BASE_URL", "OPENROUTER_BASE_URL")


@pytest.fixture(autouse=True)
def _no_base_env(monkeypatch):
    for k in BASE_ENVS:
        monkeypatch.delenv(k, raising=False)


class Out(BaseModel):
    script: str


def _claude_ok():
    text = json.dumps({"script": "안녕"}, ensure_ascii=False)
    return json.dumps({"content": [{"type": "text", "text": text}], "usage": {"input_tokens": 1, "output_tokens": 1}, "stop_reason": "end_turn"}).encode()


class Rec:
    def __init__(self, raw: bytes) -> None:
        self.raw, self.urls = raw, []

    def __call__(self, url, headers, body, timeout=None):  # noqa: ANN001
        self.urls.append(url)
        return 200, self.raw


def test_clean_base_url_defaults_and_rejects_bad_values():
    assert clean_base_url(None, "https://a.example") == "https://a.example"
    assert clean_base_url("  ", "https://a.example") == "https://a.example"
    assert clean_base_url("https://gw.example/anthropic/", "x") == "https://gw.example/anthropic"
    assert clean_base_url("http://10.0.0.5:8080", "x") == "http://10.0.0.5:8080"  # 사내망 게이트웨이는 http 도 허용
    for bad in ("ftp://x", "gw.example", "https://gw.example/?a=1", "https://gw example", "https://gw.example#x"):
        with pytest.raises(ValueError):
            clean_base_url(bad, "x")


def test_defaults_are_the_old_addresses():
    s = Settings()
    assert s.anthropic_base_url == "https://api.anthropic.com"
    assert s.elevenlabs_base_url == "https://api.elevenlabs.io"
    assert s.openrouter_base_url == "https://openrouter.ai/api/v1"


def test_claude_uses_default_then_setting_then_argument(tmp_path, monkeypatch):
    http = Rec(_claude_ok())
    ClaudeLLM("k-test", cache_dir=tmp_path / "a", cost_log_path=tmp_path / "c.jsonl", http_post=http).generate_json("시스템", "하나", Out)
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://gw.example/anthropic/")
    ClaudeLLM("k-test", cache_dir=tmp_path / "b", cost_log_path=tmp_path / "c.jsonl", http_post=http).generate_json("시스템", "둘", Out)
    ClaudeLLM("k-test", cache_dir=tmp_path / "d", cost_log_path=tmp_path / "c.jsonl", http_post=http, base_url="http://10.1.2.3").generate_json("시스템", "셋", Out)
    assert http.urls == ["https://api.anthropic.com/v1/messages", "https://gw.example/anthropic/v1/messages", "http://10.1.2.3/v1/messages"]


def test_bad_setting_is_a_config_error_without_calling(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "gw.example")
    monkeypatch.setenv("ELEVENLABS_BASE_URL", "ftp://x")
    monkeypatch.setenv("OPENROUTER_BASE_URL", "nope")
    http = Rec(b"")
    with pytest.raises(LLMConfigError, match="ANTHROPIC_BASE_URL"):
        ClaudeLLM("k-test", cache_dir=tmp_path, http_post=http)
    with pytest.raises(TTSConfigError, match="ELEVENLABS_BASE_URL"):
        ElevenLabsTTS("k-test", cache_dir=tmp_path, http_post=http)
    with pytest.raises(LLMConfigError, match="OPENROUTER_BASE_URL"):
        OpenRouterLLM("k-test", model="m/x", http_post=http)
    assert http.urls == []


def test_elevenlabs_and_openrouter_follow_the_setting(tmp_path, monkeypatch):
    monkeypatch.setenv("ELEVENLABS_BASE_URL", "https://tts-gw.example")
    monkeypatch.setenv("OPENROUTER_BASE_URL", "https://or-gw.example/v1")
    assert ElevenLabsTTS("k-test", cache_dir=tmp_path).base_url == "https://tts-gw.example"
    assert OpenRouterLLM("k-test", model="m/x").base_url == "https://or-gw.example/v1"
    assert ElevenLabsTTS("k-test", cache_dir=tmp_path, base_url="").base_url == "https://api.elevenlabs.io"  # 빈 값 = 기본


def test_factory_passes_the_settings_object_address(monkeypatch):
    s = Settings(provider_mode="real", anthropic_api_key="k", elevenlabs_api_key="k", openrouter_api_key="k",
                 anthropic_base_url="https://a.gw", elevenlabs_base_url="https://e.gw", openrouter_base_url="https://o.gw")  # fmt: skip
    assert get_llm(s).base_url == "https://a.gw"
    assert get_tts(s).base_url == "https://e.gw"
    assert get_assist_llm(s).base_url == "https://o.gw"

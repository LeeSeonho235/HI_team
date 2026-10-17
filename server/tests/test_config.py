import pytest

from core.config import Settings
from providers.factory import get_llm, get_tts
from providers.llm.claude import LLMConfigError
from providers.llm.mock import MockLLM
from providers.tts.elevenlabs import TTSConfigError
from providers.tts.mock import MockTTS


def test_default_mode_is_mock(monkeypatch):
    monkeypatch.delenv("PROVIDER_MODE", raising=False)
    assert Settings(_env_file=None).provider_mode == "mock"


def test_factory_returns_mocks():
    s = Settings(_env_file=None, provider_mode="mock")
    assert isinstance(get_llm(s), MockLLM)
    assert isinstance(get_tts(s), MockTTS)


def test_real_llm_without_key_is_config_error(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    s = Settings(_env_file=None, provider_mode="real")
    with pytest.raises(LLMConfigError):
        get_llm(s)


def test_real_tts_without_key_is_config_error(monkeypatch):
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    s = Settings(_env_file=None, provider_mode="real")
    with pytest.raises(TTSConfigError):
        get_tts(s)

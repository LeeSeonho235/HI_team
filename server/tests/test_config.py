import pytest

from core.config import Settings
from providers.factory import get_llm, get_tts
from providers.llm.mock import MockLLM
from providers.tts.mock import MockTTS


def test_default_mode_is_mock(monkeypatch):
    monkeypatch.delenv("PROVIDER_MODE", raising=False)
    assert Settings(_env_file=None).provider_mode == "mock"


def test_factory_returns_mocks():
    s = Settings(_env_file=None, provider_mode="mock")
    assert isinstance(get_llm(s), MockLLM)
    assert isinstance(get_tts(s), MockTTS)


def test_real_mode_not_implemented():
    s = Settings(_env_file=None, provider_mode="real")
    with pytest.raises(NotImplementedError):
        get_llm(s)
    with pytest.raises(NotImplementedError):
        get_tts(s)

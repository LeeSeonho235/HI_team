from core.config import Settings, get_settings
from providers.base import LLMProvider, TTSProvider
from providers.llm.mock import MockLLM
from providers.tts.mock import MockTTS


def _check_mode(settings: Settings) -> None:
    if settings.provider_mode != "mock":
        raise NotImplementedError("real providers are not implemented yet; use PROVIDER_MODE=mock")


def get_llm(settings: Settings | None = None) -> LLMProvider:
    _check_mode(settings or get_settings())
    return MockLLM()


def get_tts(settings: Settings | None = None) -> TTSProvider:
    _check_mode(settings or get_settings())
    return MockTTS()

from core.config import Settings, get_settings
from providers.base import LLMProvider, TTSProvider
from providers.llm.claude import ClaudeLLM
from providers.llm.mock import MockLLM
from providers.tts.elevenlabs import ElevenLabsTTS
from providers.tts.mock import MockTTS


def get_llm(settings: Settings | None = None) -> LLMProvider:
    settings = settings or get_settings()
    if settings.provider_mode == "real":
        return ClaudeLLM(
            settings.anthropic_api_key,
            model=settings.llm_model,
            max_tokens=settings.llm_max_tokens,
            max_input_chars=settings.llm_max_input_chars,
        )
    return MockLLM()


def get_tts(settings: Settings | None = None) -> TTSProvider:
    settings = settings or get_settings()
    if settings.provider_mode == "real":
        return ElevenLabsTTS(
            settings.elevenlabs_api_key,
            max_chars=settings.tts_max_chars,
            model_id=settings.elevenlabs_model_id,
            output_format=settings.elevenlabs_output_format,
        )
    return MockTTS()

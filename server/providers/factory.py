from core.config import Settings, get_settings
from providers.base import LLMProvider, TTSProvider
from providers.llm.assist_mock import AssistMockLLM
from providers.llm.claude import ClaudeLLM
from providers.llm.mock import MockLLM
from providers.llm.openrouter import OpenRouterLLM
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
            base_url=settings.anthropic_base_url,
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
            base_url=settings.elevenlabs_base_url,
        )
    return MockTTS()


def get_assist_llm(settings: Settings | None = None):  # noqa: ANN201
    """AI 도우미용 LLM. 기존 get_llm 과 따로다 (LLM_MODEL·PROVIDER_MODE 는 쓰지 않는다).

    ASSIST_PROVIDER=mock 이면 호출 없는 가짜. 그 밖에는 OPENROUTER_API_KEY 가 있어야 하고, 없으면 LLMConfigError (호출하지 않는다).
    """
    settings = settings or get_settings()
    if settings.assist_provider == "mock":
        return AssistMockLLM()
    return OpenRouterLLM(
        settings.openrouter_api_key,
        model=settings.assist_llm_model,
        max_tokens=settings.assist_max_tokens,
        max_input_chars=settings.assist_max_input_chars,
        allow_images=True,  # 사진 한 장 (api/scene_assist.py 가 줄여서 보낸다)
        base_url=settings.openrouter_base_url,
    )

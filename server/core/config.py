from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# server/core/config.py -> 저장소 루트. 실행 위치와 무관하게 루트의 .env, tmp/ 를 가리킨다.
REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    # 환경변수가 .env보다 우선한다 (pydantic-settings 기본 동작).
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    env: str = "dev"
    provider_mode: Literal["mock", "real"] = "mock"
    database_url: str = "sqlite:///./storage/dev.db"

    # 실제 모드에서만 사용. .env 또는 환경변수 ANTHROPIC_API_KEY / ELEVENLABS_API_KEY.
    anthropic_api_key: SecretStr | None = None
    elevenlabs_api_key: SecretStr | None = None

    # LLM 안전장치: 모델(개발용 저렴한 모델), 출력 토큰 상한, 한 번 호출의 입력 글자 수 상한
    llm_model: str = "claude-haiku-5-5"
    llm_max_tokens: int = 600
    llm_max_input_chars: int = 4000
    # 목차 단계(pipeline.outline)만 쓰는 상한. 참고 자료 전체(최대 5만 자)가 프롬프트에 들어가고 목차 JSON 이 길어서 따로 둔다
    llm_outline_max_input_chars: int = 60000
    llm_outline_max_tokens: int = 4000
    # 목차 -> 장면 단계(pipeline.outline_to_scenes)만 쓰는 상한. 덱 하나를 한 번에 부르고 아이콘 허용 목록이 들어가서 따로 둔다
    llm_scenes_max_input_chars: int = 20000
    llm_scenes_max_tokens: int = 8000

    # TTS 안전장치: 한 번 호출의 글자 수 상한 (넘으면 호출하지 않고 에러)
    tts_max_chars: int = 500
    elevenlabs_model_id: str = "eleven_multilingual_v2"
    elevenlabs_output_format: str = "mp3_44100_128"

    # 렌더: Remotion 동시 작업 수 (Chrome 탭 수). 비우면 min(2, 코어 수). Remotion 기본값(코어의 절반, 최대 8)은 쓰지 않는다
    render_concurrency: int | None = None


def get_settings() -> Settings:
    return Settings()

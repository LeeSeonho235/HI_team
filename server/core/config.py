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

    # 실제 모드에서만 사용. .env 또는 환경변수 ELEVENLABS_API_KEY.
    anthropic_api_key: str | None = None
    elevenlabs_api_key: SecretStr | None = None

    # TTS 안전장치: 한 번 호출의 글자 수 상한 (넘으면 호출하지 않고 에러)
    tts_max_chars: int = 500
    elevenlabs_model_id: str = "eleven_multilingual_v2"
    elevenlabs_output_format: str = "mp3_44100_128"


def get_settings() -> Settings:
    return Settings()

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: str = "dev"
    provider_mode: Literal["mock", "real"] = "mock"
    database_url: str = "sqlite:///./storage/dev.db"

    # 실제 모드에서만 사용. .env에만 둔다.
    anthropic_api_key: str | None = None
    elevenlabs_api_key: str | None = None


def get_settings() -> Settings:
    return Settings()

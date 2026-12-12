from pathlib import Path
from typing import Literal

from pydantic import SecretStr, field_validator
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
    # AI 도우미 (대본 수정 화면). 아래 LLM_* 설정과 따로 둔다 (기존 LLM_MODEL 은 그대로). 키는 .env 의 OPENROUTER_API_KEY 에서만 읽는다
    openrouter_api_key: SecretStr | None = None
    # AI 서비스 주소. 회사 AI 게이트웨이·프록시를 거쳐야 할 때만 바꾼다 (같은 API 형식이어야 한다). 비우면 아래 기본 주소 그대로다 (docs/Install.md)
    anthropic_base_url: str = "https://api.anthropic.com"
    elevenlabs_base_url: str = "https://api.elevenlabs.io"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"

    # LLM 안전장치: 모델(개발용 저렴한 모델), 출력 토큰 상한, 한 번 호출의 입력 글자 수 상한
    llm_model: str = "claude-haiku-5-5"
    llm_max_tokens: int = 600
    llm_max_input_chars: int = 5000
    # 목차 단계(pipeline.outline)만 쓰는 상한. 참고 자료 전체(최대 5만 자)가 프롬프트에 들어가고 목차 JSON 이 길어서 따로 둔다
    llm_outline_max_input_chars: int = 80000  # 자료 합계 상한(5만 자) + 프롬프트·조각 표시. 문서 목차는 이 상한 때문에 규칙으로 넘어가지 않는다
    llm_outline_max_tokens: int = 4000
    # 목차 -> 장면 단계(pipeline.outline_to_scenes)만 쓰는 상한. 덱 하나를 한 번에 부르고 아이콘 허용 목록이 들어가서 따로 둔다
    llm_scenes_max_input_chars: int = 20000
    llm_scenes_max_tokens: int = 8000

    # AI 도우미: auto = 키가 있으면 호출, 없으면 "설정이 안 됨"으로 거절 / mock = 호출 없이 결정적인 가짜 답 (개발용)
    assist_provider: Literal["auto", "mock"] = "auto"
    assist_llm_model: str = "anthropic/claude-haiku-5.5"  # 추정한 이름. 실제 모델 ID 로 바꿔 쓴다
    assist_max_tokens: int = 1500  # 답 길이 상한
    assist_max_input_chars: int = 6000  # 한 번 호출의 입력 글자 수 상한 (장면 하나의 문맥만 보낸다)

    # TTS 안전장치: 한 번 호출의 글자 수 상한 (넘으면 호출하지 않고 에러)
    tts_max_chars: int = 500
    elevenlabs_model_id: str = "eleven_multilingual_v2"
    elevenlabs_output_format: str = "mp3_44100_128"
    # 목소리 설정 (ELEVENLABS_STABILITY 등). 비우면(None) 요청에 넣지 않아 지금과 같은 요청이 나간다
    elevenlabs_stability: float | None = None
    elevenlabs_similarity_boost: float | None = None
    elevenlabs_style: float | None = None
    elevenlabs_speed: float | None = None
    elevenlabs_use_speaker_boost: bool | None = None
    # 씬 사이 톤 이어 주기: 앞 씬 끝·뒤 씬 앞 글자 수(previous_text, next_text). 0이면 끔(기본)
    elevenlabs_context_chars: int = 0
    # 기본 보이스 ID: 명령에 --voice 가 없을 때만 쓴다
    elevenlabs_default_voice_id: str | None = None

    # 렌더: Remotion 동시 작업 수 (Chrome 탭 수). 비우면 min(2, 코어 수). Remotion 기본값(코어의 절반, 최대 8)은 쓰지 않는다
    render_concurrency: int | None = None
    # 렌더용 브라우저: 비우면 Remotion 이 renderer/node_modules/.remotion 에 받아 둔 Chrome Headless Shell (없으면 첫 렌더 때 인터넷에서 받는다).
    # 폐쇄망에서 서버에 이미 있는 Chrome 을 쓰려면 실행 파일 경로를, 일반 Chrome(Chrome for Testing)이면 모드도 chrome-for-testing 으로 (docs/Install.md)
    render_browser_executable: str | None = None
    render_chrome_mode: Literal["headless-shell", "chrome-for-testing"] | None = None

    @field_validator("render_browser_executable", "render_chrome_mode", mode="before")
    @classmethod
    def _blank_is_unset(cls, v):  # noqa: ANN001, ANN206  (.env 에 이름만 적어 둔 빈 값은 설정하지 않은 것으로)
        return None if isinstance(v, str) and not v.strip() else v
    # 렌더·합치기(ffmpeg) 제한 시간(초). 넘으면 프로세스 그룹째 죽이고 실패 처리. 0 이면 제한 없음
    render_timeout_sec: int = 600
    concat_timeout_sec: int = 300
    # 표·도형이 많은 슬라이드를 원본 그림(slide_image 씬)으로 살릴지. 끄면 그런 슬라이드는 예전처럼 건너뛴다 (LibreOffice 렌더를 하지 않음)
    slide_images: bool = True


def get_settings() -> Settings:
    return Settings()


def clean_base_url(url: str | None, default: str) -> str:
    """AI 서비스 주소를 정리한다. 비어 있으면 default, http(s) 가 아니면 ValueError. 끝의 / 는 뗀다 (경로를 붙여 쓰므로)."""
    u = (url or "").strip().rstrip("/")
    if not u:
        return default
    if not u.startswith(("https://", "http://")) or any(c in u for c in " \t\r\n?#"):
        raise ValueError("AI 서비스 주소는 http:// 또는 https:// 로 시작하고 빈칸·?·# 이 없어야 합니다")
    return u


def resolve_voice(arg: str | None) -> str | None:
    """--voice 가 우선, 없으면 설정(ELEVENLABS_DEFAULT_VOICE_ID). 둘 다 없으면 None."""
    if arg:
        return arg
    return get_settings().elevenlabs_default_voice_id or None

"""웹 API 설정. 환경변수(또는 루트 .env)로만 바꾼다. API 키 필드는 일부러 두지 않는다 (서버 프로세스가 키를 읽지 않게)."""

from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.config import REPO_ROOT


class ApiSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    api_host: str = "127.0.0.1"  # 외부에 열려면 프록시와 토큰을 먼저 (Architecture 11-6 참고)
    api_port: int = 8000

    jobs_dir: Path = REPO_ROOT / "tmp" / "jobs"  # 상대경로면 저장소 루트 기준
    max_running_jobs: int = 1
    max_stored_jobs: int = 100  # 넘으면 새 작업을 거절 (자동 삭제는 하지 않는다. python -m api.cleanup)

    max_upload_mb: int = 30
    max_unzipped_mb: int = 200  # zip bomb 방어: 압축 해제 후 총 크기
    max_slides: int = 60
    upload_rate_per_min: int = 5  # IP당 분당 업로드 시도 (0 이면 끔)

    cors_origins: str = "http://localhost:3007,http://localhost:3008"  # 쉼표 구분. "*" 는 시작 시 거절

    # real 은 이번 버전에서 구현하지 않는다. 값은 읽지만 어떤 경로로도 real 이 켜지지 않는다 (문서 11-6).
    web_allow_real: bool = False
    web_admin_token: SecretStr | None = None

    def resolved_jobs_dir(self) -> Path:
        p = Path(self.jobs_dir)
        return (p if p.is_absolute() else REPO_ROOT / p).resolve()

    def origins(self) -> list[str]:
        items = [o.strip() for o in self.cors_origins.split(",") if o.strip()]
        if any("*" in o for o in items):
            raise ValueError("CORS_ORIGINS 에 와일드카드를 쓸 수 없습니다")
        return items

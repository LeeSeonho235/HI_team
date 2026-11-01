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

    # real(진짜 Claude·ElevenLabs)은 real-estimate → real-approve 두 단계로만 켠다 (흐름 B 의 승인 전 목차, 흐름 A 의 끝난 mock 작업) (api/real_run.py, 문서 11-6).
    # 둘 다 있어야 한다: WEB_ALLOW_REAL=1 과 WEB_ADMIN_TOKEN. API 키는 여기 두지 않는다 (real-approve 가 검사를 모두 통과한 뒤에만 읽는다)
    web_allow_real: bool = False
    web_admin_token: SecretStr | None = None
    # 웹 공개 데모용 자동 진짜 실행 스위치 (기본 꺼짐). 켜면 사용자 확인 단계(숫자 확인, 관리자 코드) 없이 서버가 같은 예상·해시·하루 카운터를 내부에서 거쳐 진짜로 실행한다.
    # 요청 본문·쿼리로는 켤 수 없고, WEB_ALLOW_REAL 과 WEB_ADMIN_TOKEN(내부 해시 키)도 있어야 켜진다
    web_real_auto: bool = False
    real_daily_jobs: int = 15  # 하루 진짜 실행 시작 횟수 상한 (자동 모드가 켜진 서버에서 센다. 실패해도 환불하지 않는다)
    real_max_scenes: int = 12  # 파이프라인 기본값(DEFAULT_MAX_SCENES)과 같다. 요청에서는 못 바꾼다
    real_max_chars: int = 2500  # 한 작업의 ElevenLabs 예상 글자 상한 (DEFAULT_MAX_CHARS)
    real_daily_chars: int = 6000  # 서버 하루(Asia/Seoul) 누적 글자 상한 (예상 글자의 110% 를 예약으로 센다)
    real_edit_max_chars: int = 600  # 진짜 음성 영상의 대본 수정 한 번에 새로 부를 음성 글자 상한 (자동 모드가 켜진 서버만 고칠 수 있다)
    real_edit_max_count: int = 5  # 한 작업의 진짜 음성 수정 횟수 상한
    real_estimate_timeout_sec: float = 90.0  # 흐름 A 예상 계산(LibreOffice 포함)의 제한 시간. 넘으면 estimate_timeout (호출 0회)
    real_storage_dir: Path = REPO_ROOT / "storage" / "real"  # 하루 카운터 파일. 작업 폴더 밖이라 api.cleanup 의 영향을 받지 않는다

    def resolved_jobs_dir(self) -> Path:
        p = Path(self.jobs_dir)
        return (p if p.is_absolute() else REPO_ROOT / p).resolve()

    def resolved_real_dir(self) -> Path:
        p = Path(self.real_storage_dir)
        return (p if p.is_absolute() else REPO_ROOT / p).resolve()

    def real_enabled(self) -> bool:
        token = self.web_admin_token.get_secret_value() if self.web_admin_token else ""
        return bool(self.web_allow_real and token)

    def real_auto_enabled(self) -> bool:
        return bool(self.web_real_auto and self.real_enabled())

    def origins(self) -> list[str]:
        items = [o.strip() for o in self.cors_origins.split(",") if o.strip()]
        if any("*" in o for o in items):
            raise ValueError("CORS_ORIGINS 에 와일드카드를 쓸 수 없습니다")
        return items

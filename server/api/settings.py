"""웹 API 설정. 환경변수(또는 루트 .env)로만 바꾼다. API 키 필드는 일부러 두지 않는다 (서버 프로세스가 키를 읽지 않게)."""

from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.config import REPO_ROOT


# 비용·사용량 한도 환경변수: 0 또는 off(none, unlimited) = 제한 없음. 안 주면 아래 기본값 그대로다
LIMIT_FIELDS = ("real_daily_jobs", "real_max_scenes", "real_max_chars", "real_daily_chars", "real_edit_max_chars", "real_edit_max_count",
                "speak_max_chars_per_job", "assist_user_daily_calls", "assist_daily_calls", "user_daily_chars", "user_daily_jobs", "real_daily_read_pages")
OFF_WORDS = {"off", "none", "unlimited", "no"}
PROD_ENVS = frozenset({"prod", "production"})  # ENV 가 이 값이면 운영 서버 (ApiSettings.is_prod)


class ApiSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    @field_validator(*LIMIT_FIELDS, mode="before")
    @classmethod
    def _limit_off_words(cls, v):  # noqa: ANN001, ANN206
        if isinstance(v, str) and v.strip().lower() in OFF_WORDS:
            return 0
        return v

    @field_validator(*LIMIT_FIELDS)
    @classmethod
    def _limit_not_negative(cls, v: int) -> int:
        if v < 0:
            raise ValueError("한도는 0(제한 없음) 이상이어야 합니다")
        return v

    api_host: str = "127.0.0.1"  # 외부에 열려면 프록시와 토큰을 먼저 (Architecture 11-6 참고)
    api_port: int = 8000

    jobs_dir: Path = REPO_ROOT / "tmp" / "jobs"  # 상대경로면 저장소 루트 기준
    max_running_jobs: int = 1
    max_stored_jobs: int = 100  # 넘으면 새 작업을 거절 (자동 삭제는 하지 않는다. python -m api.cleanup)

    max_upload_mb: int = 30
    max_unzipped_mb: int = 200  # zip bomb 방어: 압축 해제 후 총 크기
    max_slides: int = 60
    upload_rate_per_min: int = 5  # IP당 분당 업로드 시도 (0 이면 끔)
    edit_rate_per_min: int = 30  # IP당 분당 승인·목차 저장·분량 바꾸기 (업로드와 따로 센다. 0 이면 끔)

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
    # 글자 없는 PDF 를 AI 로 읽기 (자동 모드가 켜진 서버만, api/doc_flow.py). WEB_READ_PDF=0 이면 예전처럼 pdf_scanned 오류로 멈춘다
    web_read_pdf: bool = True
    # 문서 목차·제목을 Claude 로 만들기: 실제 AI 모드(real_enabled: WEB_ALLOW_REAL + 관리자 토큰)이면 이 값과 상관없이 켜진다 (키가 있을 때).
    # WEB_OUTLINE_AI=0 을 적었을 때만 끈다 (끄는 용도). 비워 두거나 적지 않으면 None (= 켬). 개발·테스트(mock) 환경은 규칙 목차 그대로.
    # 켜진 서버에서 호출이 실패하거나 응답이 목차 형식이 아니면 2회 더 시도하고, 그래도 안 되면 규칙 목차로 대신하지 않고 작업을 오류(outline_failed)로 처리한다.
    # 키가 아예 없을 때만 규칙 목차로 대신하고 화면에 알린다 (호출 0회)
    web_outline_ai: bool | None = None
    # 수강 퀴즈를 Claude 로 만들기 (api/learning.py). 기본 꺼짐: 장면 키워드로 만든 규칙 문제 (호출 0회).
    # WEB_QUIZ_AI=1 이고 실제 AI 모드(real_enabled)일 때만 켜진다. 실패하면 규칙 문제로 돌아간다
    web_quiz_ai: bool = False

    @field_validator("web_outline_ai", mode="before")
    @classmethod
    def _outline_ai_blank_is_unset(cls, v):  # noqa: ANN001, ANN206
        return None if isinstance(v, str) and not v.strip() else v
    real_daily_read_pages: int = 0  # 서버 하루(Asia/Seoul) 누적 읽은 쪽 수 상한. 0 이면 제한 없음. 넘으면 새로 읽지 않고 멈춘다 (사용량 기록만, 예약·환불 없음)
    real_edit_max_chars: int = 600  # 진짜 음성 영상의 대본 수정 한 번에 새로 부를 음성 글자 상한 (자동 모드가 켜진 서버만 고칠 수 있다)
    real_edit_max_count: int = 5  # 한 작업의 진짜 음성 수정 횟수 상한
    # 대본 수정 화면의 문장 미리듣기 (api/scene_speak.py). 하루 사용량(REAL_DAILY_CHARS)에서는 차감하고 수정 횟수에는 세지 않는다
    speak_max_chars_per_job: int = 0  # 한 작업에서 진짜 음성 미리듣기로 새로 부를 글자 합계 상한. 0 이면 제한 없음 (캐시에 있는 문장은 세지 않는다)
    speak_rate_per_min: int = 10  # IP 당 분당 미리듣기 요청 수 (캐시·mock 도 센다). 0 이면 제한 없음
    # AI 도우미 (대본 수정 화면). 사용량 한도는 이름만 만들어 두고 기본은 제한 없음(0). 켜려면 .env 에 값을 넣는다
    assist_prompt_max_chars: int = 200  # 사용자 요청 글자 수 상한
    assist_user_daily_calls: int = 0  # 사용자 한 명의 하루 도우미 호출 수 (로그인이 켜졌을 때만). 0 이면 제한 없음
    assist_daily_calls: int = 0  # 서버 전체 하루 도우미 호출 수. 0 이면 제한 없음
    assist_timeout_sec: int = 60  # 도우미 한 번 호출의 제한 시간(초)
    real_estimate_timeout_sec: float = 90.0  # 흐름 A 예상 계산(LibreOffice 포함)의 제한 시간. 넘으면 estimate_timeout (호출 0회)
    real_storage_dir: Path = REPO_ROOT / "storage" / "real"  # 하루 카운터 파일. 작업 폴더 밖이라 api.cleanup 의 영향을 받지 않는다
    glossary_storage_dir: Path | None = None  # 계정(회사) 용어집. 없으면 기본 작업 폴더일 때 storage/glossary, 다른 작업 폴더면 그 옆 glossary (테스트가 저장소를 건드리지 않게)
    # 사용량·비용 대시보드와 달 예산 (api/usage_report.py). 비용은 tmp/cost_log.jsonl 의 요금표 추정치 (실제 청구액과 다를 수 있다)
    cost_log_path: Path | None = None  # 없으면 media/cost_log.DEFAULT_LOG_PATH (테스트는 임시 폴더를 준다)
    usage_monthly_budget_krw: int = 0  # 이번 달 추정 비용 상한(원). 0 = 없음. 넘으면 새 진짜 실행을 시작하지 않는다
    usage_krw_per_usd: float = 1450.0  # 원화로 보여 줄 때의 환율 (추정)
    usage_tts_usd_per_char: float = 0.0  # 0 보다 크면 ElevenLabs 비용을 (캐시가 아닌) 글자 x 이 값으로 다시 센다. 0 이면 로그 추정치 그대로
    usage_warn_ratio: float = 0.8  # 화면이 경고색으로 바뀌는 예산 비율
    glossary_max_entries: int = 500  # 계정 용어집 하나의 낱말 수 상한

    # 운영 서버면 ENV=prod (또는 production, 대소문자·앞뒤 공백 무시). 운영인데 로그인(AUTH_REQUIRED)이 꺼져 있으면 시작을 거절한다
    # (mock 모드여도 같다. api/auth.py require_login_in_prod). 기본 dev: 로컬 개발·테스트·파이프라인 CLI 는 이 검사에 걸리지 않는다
    env: str = "dev"

    # 로그인(Supabase). 기본 꺼짐: 꺼져 있으면 응답, 작업 폴더, 카운터 파일이 바이트까지 예전과 같다 (api/auth.py, 문서 11-6 "로그인").
    # 허용 이메일과 관리자 이메일은 환경변수로만 읽는다 (코드, 테스트, 문서에 실제 이메일을 쓰지 않는다). service role 키는 어디에도 두지 않는다
    auth_required: bool = False
    supabase_url: str = ""  # 예: https://<프로젝트>.supabase.co (JWKS 공개키 주소와 토큰 발급자 확인에 쓴다)
    supabase_anon_key: str = ""  # 공개 키(브라우저가 로그인할 때 쓴다). 비밀이 아니지만 service role 키와 다르다. /api/config 로 화면에 전달
    allowed_emails: str = ""  # 쉼표 구분. 여기에 없는 계정은 로그인해도 403
    # 쉼표 구분 회사 도메인 (예: example.com). 이메일 인증을 마친 이 도메인 계정은 ALLOWED_EMAILS 에 없어도 일반 사용자로 허용하고 화면에 가입을 연다.
    # 하위 도메인은 따로 적는다. AUTH_OPEN_SIGNUP 처럼 Supabase 의 Confirm email 이 켜져 있어야 안전하다. 비우면 예전과 같다
    allowed_email_domains: str = ""
    admin_emails: str = ""  # 쉼표 구분. 관리자(진짜 실행 승인, 모든 작업 보기)
    auth_open_signup: bool = False  # 1이면 JWT 가 유효하고 이메일 인증이 끝난 사용자는 ALLOWED_EMAILS 에 없어도 일반 사용자로 허용 (관리자는 ADMIN_EMAILS 만). Supabase 의 Confirm email 이 켜져 있어야 안전하다
    auth_url_secret: SecretStr | None = None  # 영상·자막·PPT 서명 주소의 HMAC 키. 없으면 서버를 켤 때마다 새로 만든다 (주소는 그때 모두 무효)
    auth_url_ttl_sec: int = 3600  # 서명 주소 만료 (1시간)
    user_daily_chars: int = 2000  # 사용자 한 명의 하루 진짜 음성 예약 글자 (전체 REAL_DAILY_CHARS 위에 추가. 로그인이 켜졌을 때만)
    user_daily_jobs: int = 3  # 사용자 한 명의 하루 진짜 실행 시작 횟수

    def resolved_jobs_dir(self) -> Path:
        p = Path(self.jobs_dir)
        return (p if p.is_absolute() else REPO_ROOT / p).resolve()

    def resolved_cost_log(self) -> Path:
        from media.cost_log import DEFAULT_LOG_PATH

        if self.cost_log_path is None:
            return DEFAULT_LOG_PATH
        p = Path(self.cost_log_path)
        return p if p.is_absolute() else REPO_ROOT / p

    def resolved_real_dir(self) -> Path:
        p = Path(self.real_storage_dir)
        return (p if p.is_absolute() else REPO_ROOT / p).resolve()

    def resolved_glossary_dir(self) -> Path:
        if self.glossary_storage_dir is not None:
            p = Path(self.glossary_storage_dir)
            return (p if p.is_absolute() else REPO_ROOT / p).resolve()
        jobs = self.resolved_jobs_dir()
        default_jobs = (REPO_ROOT / "tmp" / "jobs").resolve()
        return (REPO_ROOT / "storage" / "glossary").resolve() if jobs == default_jobs else jobs.parent / "glossary"

    def outline_ai_enabled(self) -> bool:
        return self.web_outline_ai is not False and self.real_enabled()

    def quiz_ai_enabled(self) -> bool:
        return bool(self.web_quiz_ai and self.real_enabled())

    def real_enabled(self) -> bool:
        token = self.web_admin_token.get_secret_value() if self.web_admin_token else ""
        return bool(self.web_allow_real and token)

    def real_auto_enabled(self) -> bool:
        return bool(self.web_real_auto and self.real_enabled())

    def auth_enabled(self) -> bool:
        return bool(self.auth_required)

    def is_prod(self) -> bool:
        return (self.env or "").strip().lower() in PROD_ENVS

    def origins(self) -> list[str]:
        items = [o.strip() for o in self.cors_origins.split(",") if o.strip()]
        if any("*" in o for o in items):
            raise ValueError("CORS_ORIGINS 에 와일드카드를 쓸 수 없습니다")
        return items

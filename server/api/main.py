"""웹 API. 로그인은 선택(AUTH_REQUIRED), 기본은 mock 실행이고 자동 진짜 실행(WEB_REAL_AUTO)과 관리자 진짜 실행(WEB_ALLOW_REAL)은 켰을 때만. 설계와 안전 규칙: docs/Architecture.md 11-6."""

import json
import logging
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from collections import defaultdict, deque
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartException

from api import auth
from api import deck_estimate
from api import deck_frames_pptx
from api import deck_real
from api import doc_flow
from api import glossary_speak
from api import learning
from api import outline_edit
from api import pronunciation
from api.glossary_store import GlossaryStore
from core import retry_hint
from media.pron_check import hints_for
from api import real_run
from api import scene_edit
from api import scene_assist
from api import scene_layout
from media.images import MAX_IMAGE_BYTES
from api import scene_speak
from api import subtitles
from api import thumbnail
from api import usage_report

from api import translate
from api import player_preview
from api import title_number
from api import subtitle_size
from api.jobs import (
    FLOW_DECK,
    FLOW_DOC,
    INPUT_NAME,
    KIND_EXAMPLE,
    MOCK_STYLE,
    JobManager,
    initial_status,
    mock_settings,
    now_iso,
    sha256_file,
    version_query_urls,
    write_json_atomic,
)
from api.settings import ApiSettings
from api.uploads import (
    ERROR_MESSAGES,
    STATUS_CODES,
    ApiError,
    check_doc_extension,
    check_extension,
    display_name,
    title_name,
    safe_rmtree,
    save_limited,
    validate_pdf,
    validate_pptx,
)
from pipeline.outline import DEFAULT_MINUTES, MAX_MINUTES, MIN_MINUTES, make_outline_llm
from pipeline.deck_to_video import COPYRIGHT_NOTICE as DECK_NOTICE
from pipeline.deck_to_video import STAGE_DIRS as DECK_STAGE_DIRS
from pipeline.deck_to_video import STAGE_KEYS, DeckSettings
from pipeline.outline_to_video import COPYRIGHT_NOTICE as DOC_NOTICE

log = logging.getLogger("api")
BODY_OVERHEAD = 64 * 1024  # multipart 경계·필드 헤더 여유
# 영상 응답의 캐시: 이 브라우저만(private) 5분. 서명 주소 만료(AUTH_URL_TTL_SEC, 기본 1시간)보다 짧게 둬서 주소가 만료된 뒤까지 남지 않게 한다
VIDEO_CACHE_CONTROL = "private, max-age=300"
NAME_BODY_MAX_BYTES = 4096  # 제목 저장 본문 (JSON, 80자 + 여유)
RETRY_BODY_MAX_BYTES = 1024  # 다시 시도 요청에도 본문은 없다
CANCEL_BODY_MAX_BYTES = 1024  # 취소 요청에는 본문이 없다
DELETE_BODY_MAX_BYTES = 1024  # 삭제 요청에도 본문은 없다
DELETE_STOP_WAIT_SEC = 10.0  # 만드는 중인 작업을 지울 때 멈추길 기다리는 상한. 넘으면 지우지 않고 not_deletable (취소는 이미 걸려 있어 다시 누르면 지워진다)
DELETABLE_STATES = frozenset({"pending", "running", "review", "failed", "done"})  # 다 만든 영상도 지운다 (2026-11-25, 마이페이지 영상 휴지통). 예시·대본 수정 중은 아래에서 막는다
OUTLINE_EDIT_MAX_BYTES = 64 * 1024  # 목차 편집 저장 본문 (JSON) 상한
LIST_LIMIT = None  # 작업 목록 상한 없음 (예전 20: 끝나지 못한 작업이 쌓이면 예전 영상·작업이 마이페이지에서 밀려나 안 보였다. 마이페이지는 화면에서 쪽을 나눈다, 2026-11-25)
GLOSSARY_HINT_WORD_MAX = 40  # 용어 사전 추천 읽는 법: 낱말 글자 수 상한 (용어 사전 낱말과 같다)
GLOSSARY_HINT_MAX = 5  # 추천은 다섯 개까지
ALLOWED_FORM_FIELDS = {"file", subtitles.FIELD}
DOC_FORM_FIELDS = {"files", "topic", "audience", "minutes", "from_job"}
RECOMMEND_RATE_FACTOR = 4  # 추천 분량 요청은 IP당 분당 업로드 한도의 이 배수까지 (한도가 0 이면 같이 꺼진다)
UPLOAD_PATHS = ("/api/jobs", "/api/doc-jobs", "/api/doc-recommend", "/api/deck-estimate")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
GLOSSARY_BODY_BYTES = 128 * 1024  # 계정 용어집 한 번에 붙여 넣기 (낱말 500개 여유)


_FILENAME_UNSAFE = re.compile(r'[\\/:*?"<>|]')


def video_filename(meta: dict, n: int) -> str:
    """영상 받기 파일 이름: 화면의 [영상 받기]와 같은 규칙 "제목_N강.mp4" (ResultPanel.jsx).
    브라우저는 <a download="..."> 보다 이 Content-Disposition 이름을 먼저 쓰므로, 여기서 제목을 넣어야 고친 제목으로 저장된다.
    파일 이름에 못 쓰는 글자는 _ 로 바꾸고, 제목이 없으면 "강의"."""
    title = _FILENAME_UNSAFE.sub("_", title_name(str(meta.get("display_name") or ""))).strip(" .")
    return f"{title or '강의'}_{n}강.mp4"


def error_response(code: str, status: int | None = None, extra: dict | None = None) -> JSONResponse:
    return JSONResponse({"error": code, "message": ERROR_MESSAGES[code], **(extra or {})}, status_code=status or STATUS_CODES[code])


class _TooLarge(Exception):
    pass


class BodyLimit:
    """POST /api/jobs, /api/doc-jobs, /api/doc-recommend, /api/deck-estimate 의 본문 크기를 읽는 도중에 끊는다 (Content-Length 가 없거나 거짓이어도)."""

    def __init__(self, app, limit: int) -> None:  # noqa: ANN001
        self.app, self.limit = app, limit

    async def __call__(self, scope, receive, send) -> None:  # noqa: ANN001
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] not in UPLOAD_PATHS:
            return await self.app(scope, receive, send)
        length = dict(scope["headers"]).get(b"content-length", b"")
        if length.isdigit() and int(length) > self.limit:
            return await error_response("file_too_large")(scope, receive, send)
        total, started = 0, False

        async def limited_receive():
            nonlocal total
            msg = await receive()
            if msg["type"] == "http.request":
                total += len(msg.get("body", b""))
                if total > self.limit:
                    raise _TooLarge
            return msg

        async def tracking_send(msg) -> None:  # noqa: ANN001
            nonlocal started
            started = started or msg["type"] == "http.response.start"
            await send(msg)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _TooLarge:
            if not started:
                await error_response("file_too_large")(scope, receive, send)


class RateLimiter:
    """IP 당 분당 N회 (메모리, 프로세스 하나). 실패한 업로드도 센다. X-Forwarded-For 는 믿지 않는다."""

    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.per_minute, self.clock = per_minute, clock
        self._hits: dict[str, deque] = defaultdict(deque)

    def allow(self, ip: str) -> bool:
        if self.per_minute <= 0:
            return True
        now, hits = self.clock(), self._hits[ip]
        while hits and now - hits[0] >= 60:
            hits.popleft()
        if len(self._hits) > 10_000:  # 오래된 IP 기록 정리
            for k in [k for k, v in self._hits.items() if not v or now - v[-1] >= 60]:
                del self._hits[k]
        if len(hits) >= self.per_minute:
            return False
        hits.append(now)
        return True


class AuthMiddleware:
    """로그인이 켜진 서버에서만 붙는다 (AUTH_REQUIRED). 헤더 X-Auth-Token 을 확인하고 작업 접근 규칙을 적용한다. 본문을 읽기 전에 거절한다."""

    def __init__(self, app, gate: auth.AuthGate) -> None:  # noqa: ANN001
        self.app, self.gate = app, gate

    async def __call__(self, scope, receive, send) -> None:  # noqa: ANN001
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        token = dict(scope["headers"]).get(auth.TOKEN_HEADER, b"").decode("latin-1").strip() or None
        try:
            principal = await run_in_threadpool(self.gate.check, scope["method"], scope["path"], scope["query_string"].decode("latin-1"), token)
        except ApiError as e:
            return await error_response(e.code, extra=e.extra)(scope, receive, send)
        scope["auth_principal"] = principal  # 서명 주소로 들어온 요청은 None
        await self.app(scope, receive, send)


def create_app(
    settings: ApiSettings | None = None, *, manager: JobManager | None = None, clock: Callable[[], float] = time.monotonic,
    gate: auth.AuthGate | None = None, read_llm_factory: Callable[[], object] | None = None,
    outline_llm_factory: Callable[[], tuple[object, str]] | None = None,
) -> FastAPI:
    settings = settings or ApiSettings()
    origins = settings.origins()  # 와일드카드면 여기서 예외 (시작 거절)
    auth.require_login_in_prod(settings)  # 운영(ENV=prod)인데 로그인이 꺼져 있으면 여기서 예외 (시작 거절, mock 이어도)
    manager = manager or JobManager(settings, thumb_fn=lambda d: make_thumb(d))  # 서버가 직접 만든 관리자만 썸네일을 만든다 (테스트가 주는 manager 는 그대로)
    store = manager.store

    def make_thumb(d: Path) -> None:
        flow_doc = store.flow(d) == FLOW_DOC
        sub = [doc_flow.LECTURE_DIR] if flow_doc else []
        thumbnail.make_for_job(d, store.lecture_file(d, 1, *sub))
        # 재생바 미리보기 (강의마다 작은 화면 스프라이트). 썸네일보다 오래 걸려 뒤에. 실패해도 작업은 성공이다 (모듈이 예외를 내지 않는다)
        player_preview.make_for_job(d / (sub[0] if sub else DECK_STAGE_DIRS["lecture"]), video_of=lambda n: store.lecture_file(d, n, *sub),
                                    version_of=lambda n: store.lecture_version(d, n, *sub), keep_going=lambda: manager.thumb_wanted(d.name)
                                    and store.status(d).get("state") == "done")  # fmt: skip
    limiter = RateLimiter(settings.upload_rate_per_min, clock)
    edit_limiter = RateLimiter(settings.edit_rate_per_min, clock)
    # 추천 분량: 파일을 넣고 뺄 때마다 부르므로 업로드 한도와 따로 센다 (업로드 한도를 먹으면 정작 만들기가 막힌다)
    recommend_limiter = RateLimiter(settings.upload_rate_per_min * RECOMMEND_RATE_FACTOR, clock)
    speak_limiter = RateLimiter(settings.speak_rate_per_min, clock)  # 대본 수정의 문장 미리듣기 (누를 때마다 음성을 부를 수 있어 따로 센다)
    max_upload = settings.max_upload_mb * 1024 * 1024
    approve_lock = threading.Lock()  # 같은 작업의 승인을 두 번 시작하지 않게
    usage = real_run.Usage(settings.resolved_real_dir())  # 진짜 실행의 하루 누적 글자 (작업 폴더 밖)
    estimate_slot = threading.Semaphore(1)  # 흐름 A 예상 계산(LibreOffice)은 한 번에 하나
    glossaries = GlossaryStore(settings.resolved_glossary_dir(), settings.glossary_max_entries)  # 계정(회사) 용어집
    meta_reader = auth.job_meta_reader(store.root)
    if settings.auth_enabled():  # 로그인 (기본 꺼짐). 꺼져 있으면 gate 는 None 이고 아래 모든 분기가 예전 동작 그대로다
        gate = gate or auth.make_gate(settings, meta_reader)  # 설정이 빠졌으면 여기서 시작을 거절한다
        usage.user_chars, usage.user_jobs = settings.user_daily_chars or None, settings.user_daily_jobs or None  # 0 = 제한 없음
        usage.owner_of = lambda job_id: auth.owner_of(meta_reader(job_id) or {})
    else:
        gate = None

    def who(request: Request) -> auth.Principal | None:
        return request.scope.get("auth_principal") if gate else None

    # ---- 자동 진짜 실행 (WEB_REAL_AUTO, 기본 꺼짐). 꺼져 있으면 아래 함수는 어디서도 불리지 않는다
    def jobs_cap() -> int | None:
        """하루 시작 횟수 상한. 자동 모드가 꺼져 있으면 None (카운터 파일에 시작 횟수를 쓰지 않는다)."""
        return settings.real_daily_jobs if settings.real_auto_enabled() and settings.real_daily_jobs > 0 else None  # 0 = 제한 없음(시작 횟수를 세지 않는다)

    def public_exceeded(e: ApiError) -> ApiError:
        """공개 사용자용 estimate_exceeded: estimate.daily(하루 사용량과 상한)는 뺀다."""
        extra = dict(e.extra)
        if isinstance(extra.get("estimate"), dict):
            extra["estimate"] = {k: v for k, v in extra["estimate"].items() if k != "daily"}
        return ApiError("estimate_exceeded", extra)

    def auto_gate(owner: str | None = None, *, jobs: bool = True) -> None:
        """호출 0회 사전 확인: 키·보이스가 없으면 real_not_configured(503), 오늘 글자나 작업 횟수가 이미 찼으면 estimate_exceeded(400).
        owner(로그인한 사용자)가 있으면 그 사용자의 하루 글자와 시작 횟수도 본다. jobs=False 면 시작 횟수는 보지 않는다 (문서 올리기는 목차 확인 대기까지라 횟수는 승인에서 센다)."""
        real_run.load_real_settings()
        day, exceeded = usage.day(), []
        if settings.real_daily_chars > 0 and usage.used(day) >= settings.real_daily_chars:
            exceeded.append("daily_chars_exceeded")
        if jobs and settings.real_daily_jobs > 0 and usage.starts(day) >= settings.real_daily_jobs:
            exceeded.append("daily_jobs_exceeded")
        if owner:
            if settings.user_daily_chars > 0 and usage.user_used(owner, day) >= settings.user_daily_chars:
                exceeded.append("user_chars_exceeded")
            if jobs and settings.user_daily_jobs > 0 and usage.user_starts_count(owner, day) >= settings.user_daily_jobs:
                exceeded.append("user_jobs_exceeded")
        if usage_report.over_budget(settings, usage.clock()):  # 이번 달 추정 비용이 예산에 닿았다 (api/usage_report.py)
            exceeded.append(usage_report.EXCEEDED)
        if exceeded:
            raise ApiError("estimate_exceeded", {"exceeded": exceeded})

    def note_exceeded(job_dir: Path, codes: list) -> None:
        """작업 폴더에 넘은 상한의 코드만 적는다 (GET /api/jobs/{id} 의 exceeded. 화면이 하루 한도와 너무 긴 자료를 구분한다)."""
        keep = [c for c in codes if isinstance(c, str) and re.fullmatch(r"[a-z_]{1,64}", c)]
        write_json_atomic(job_dir / "job.json", {**store.meta(job_dir), "real_exceeded": keep})

    def auto_deck_work(job_dir: Path, on_progress) -> None:  # noqa: ANN001
        """업로드한 PPT 를 mock 없이 바로 진짜로 (작업 스레드 안): 예상(호출 0회) → 상한 확인과 예약 → 진짜 실행. 사용자 확인 단계만 자동 승인이다."""
        job_id, pptx = job_dir.name, job_dir / INPUT_NAME
        deck, voice = real_run.load_real_settings()
        day = usage.day()
        try:
            est = deck_real.estimate_for_deck(pptx, run_fn=manager.run_fn, settings=deck, voice=voice, max_scenes=settings.real_max_scenes,
                                              max_chars=settings.real_max_chars, timeout=settings.real_estimate_timeout_sec, slot=estimate_slot)  # fmt: skip
            quote = real_run.make_quote(settings, deck, voice, flow=FLOW_DECK, job_id=job_id, digest=deck_real.deck_digest(pptx), est=est,
                                        usage=usage, busy=False, notice=DECK_NOTICE)  # fmt: skip
            usage.reserve(job_id, quote.reserve, settings.real_daily_chars, day, max_starts=jobs_cap())
        except ApiError as e:
            if e.code == "estimate_exceeded":
                note_exceeded(job_dir, e.extra.get("exceeded", []))
            raise
        try:
            write_json_atomic(job_dir / "job.json", {**store.meta(job_dir), "mode": "real",
                                                     "real": {"reserved_chars": quote.reserve, "hash8": quote.hash[:8]}})  # fmt: skip
            real = {"voice": voice, "max_scenes": settings.real_max_scenes, "max_chars": settings.real_max_chars,
                    "confirm": real_run.confirm_matching(quote.approved)}  # fmt: skip
            deck_real.run_real(manager.run_fn, job_dir, on_progress, settings=deck, real=real)
        except BaseException:
            if not deck_real.tts_started(job_dir):
                usage.release(job_id, day)  # 음성 전에 실패하면 글자는 환불한다. 시작 횟수는 돌려주지 않는다
            raise

    def read_llm() -> object:
        """글자 없는 PDF 를 읽는 Claude. 키는 기존 load_real_settings 경로로만 읽고, 없으면 ApiError (읽지 않고 예전 오류로 멈춘다). read_llm_factory 는 테스트용 주입."""
        if read_llm_factory is not None:
            return read_llm_factory()
        deck, _ = real_run.load_real_settings()
        return real_run.make_read_llm(deck)

    def read_daily_left() -> int | None:
        return settings.real_daily_read_pages - usage.read_pages() if settings.real_daily_read_pages > 0 else None

    def outline_llm() -> tuple[object, str]:
        """목차를 만드는 Claude (WEB_OUTLINE_AI 를 켠 자동 모드 서버만 부른다). 키는 기존 load_real_settings 경로로만 읽고, 없으면 ApiError (호출 0회, 규칙 목차로). outline_llm_factory 는 테스트용 주입."""
        if outline_llm_factory is not None:
            return outline_llm_factory()
        deck, _ = real_run.load_real_settings()
        return make_outline_llm(deck, deck.llm_model), deck.llm_model

    def doc_work(job_dir: Path, on_progress) -> None:  # noqa: ANN001
        """문서 작업의 자료·목차 단계. 자동 모드(WEB_ALLOW_REAL·WEB_REAL_AUTO)이고 WEB_READ_PDF 가 꺼지지 않았을 때만 글자 없는 PDF 를 AI 로 읽는다. 아니면 예전 그대로."""
        reader = (doc_flow.PdfReader(read_llm, read_daily_left, usage.add_read_pages)
                  if settings.real_auto_enabled() and settings.web_read_pdf else None)  # fmt: skip
        doc_flow.run_until_review(job_dir, on_progress, reader, outline_llm if settings.outline_ai_enabled() else None)  # 꺼져 있으면 목차는 지금처럼 규칙으로

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        store.root.mkdir(parents=True, exist_ok=True)
        fixed = store.sweep_interrupted()
        if fixed:
            log.warning("interrupted jobs cleaned up: %d", len(fixed))
        yield

    app = FastAPI(title="edu-studio", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.manager, app.state.settings, app.state.usage = manager, settings, usage

    app.add_middleware(BodyLimit, limit=max_upload + BODY_OVERHEAD)
    if gate:  # CORS 안쪽, 본문 제한 바깥: 본문을 읽기 전에 거절하고, 거절 응답에도 CORS 헤더가 붙는다
        app.add_middleware(AuthMiddleware, gate=gate)
    app.add_middleware(
        CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Auth-Token"] if gate else ["Content-Type"],
        allow_credentials=False, max_age=600,
    )  # fmt: skip

    @app.middleware("http")
    async def security_headers(request: Request, call_next):  # noqa: ANN001
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    @app.exception_handler(ApiError)
    async def _api_error(_req: Request, e: ApiError):
        return error_response(e.code, extra=e.extra)

    @app.exception_handler(RequestValidationError)
    async def _validation(_req: Request, _e: RequestValidationError):
        return error_response("bad_request")  # 입력을 되돌려 주는 기본 422 본문을 쓰지 않는다

    @app.exception_handler(HTTPException)
    async def _http(_req: Request, e: HTTPException):
        return error_response("job_not_found" if e.status_code == 404 else "bad_request", e.status_code)

    @app.exception_handler(Exception)
    async def _unexpected(_req: Request, e: Exception):
        log.error("unexpected error: %s", type(e).__name__)
        return error_response("internal_error")

    # ------------------------------------------------------------ 읽기 전용
    @app.get("/api/health")
    def health():
        return {"ok": True, "running": manager.running_count()}

    @app.get("/api/config")
    def config():
        body = {  # 화면이 표시할 값만. 키·경로·토큰 없음
            "mode": "mock", "real_allowed": settings.real_enabled(),  # 켜졌는지만. 토큰·키는 없다
            "max_upload_mb": settings.max_upload_mb, "max_slides": settings.max_slides,
            "max_running_jobs": settings.max_running_jobs, "upload_rate_per_min": settings.upload_rate_per_min,
            "extensions": [".pptx"], "busy": manager.is_busy(),
            "doc": {"extensions": list(doc_flow.EXTENSIONS), "max_files": doc_flow.MAX_DOC_FILES, "max_upload_mb": settings.max_upload_mb,
                    "topic_max_len": doc_flow.TOPIC_MAX_LEN, "audience_max_len": doc_flow.AUDIENCE_MAX_LEN,
                    "min_minutes": MIN_MINUTES, "max_minutes": MAX_MINUTES, "default_minutes": DEFAULT_MINUTES},
        }  # fmt: skip
        if settings.real_auto_enabled():  # 켜졌을 때만 키가 생긴다 (꺼져 있으면 응답이 예전과 같다)
            body["real_auto"] = {"max_chars": settings.real_max_chars, "max_scenes": settings.real_max_scenes}
        if gate:  # 로그인이 켜졌을 때만. 화면이 Supabase 에 로그인할 때 쓰는 공개 값 (service role 키는 서버에 없다)
            body["auth"] = {"required": True, "supabase_url": settings.supabase_url.strip().rstrip("/"), "supabase_anon_key": settings.supabase_anon_key.strip()}
            domains = sorted(auth.split_domains(settings.allowed_email_domains))  # 회사 도메인 가입 (설정했을 때만 키가 생긴다)
            if settings.auth_open_signup or domains:  # 켜졌을 때만 키가 생긴다 (꺼져 있으면 응답이 예전과 같다)
                body["auth"]["signup"] = True
            if domains:
                body["auth"]["signup_domains"] = domains
        return body

    def can_continue(request: Request, d: Path, meta: dict, flow: str) -> bool:
        """"이 자료로 이어서 만들기" 버튼: 문서로 만든 작업 + 예시 아님 + 편집 권한(소유자·관리자) + 원본 자료가 남아 있음. PPT 작업은 제외."""
        if flow != FLOW_DOC or store.kind(d) == KIND_EXAMPLE:
            return False
        p = who(request)
        if gate and not (p and auth.can_edit(meta, p)):
            return False
        return bool(doc_flow.continue_inputs(d))

    def sharing(meta: dict) -> dict:
        """공개 범위와 만든 사람 이메일 (로그인이 켜진 서버의 목록·상태 응답에만). 만든 사람 이메일은 모두에게 보인다 (결정 2026-11-14)."""
        return {"visibility": auth.visibility_of(meta), "owner": auth.owner_of(meta)}

    @app.get("/api/jobs")
    def list_jobs(request: Request):
        p = who(request)
        if p:  # 이 사용자에게 보이는 작업만 (mine, public, 관리자는 other 도). 줄마다 scope 와 공개 범위, 만든 사람 (docs/visibility/README.md)
            body = {"jobs": store.recent(LIST_LIMIT, scope=lambda meta: auth.scope_of(meta, p), extra=sharing),
                    "admin": p.is_admin}  # 마이페이지: 관리자는 남의 공개 영상(scope public)까지 모두 본다
            return gate.sign_urls(body, p, {})  # 썸네일 주소(<img> 는 헤더를 못 보낸다)에만 서명이 붙는다 (없으면 그대로)
        return {"jobs": store.recent(LIST_LIMIT)}

    @app.get("/api/jobs/{job_id}")
    def get_job(request: Request, job_id: str):
        d = store.job_dir(job_id)
        st, meta, flow = store.status(d), store.meta(d), store.flow(d)
        body = {
            "job_id": job_id, "name": meta.get("display_name", ""), "created_at": meta.get("created_at"),
            "kind": store.kind(d), "flow": flow, "state": st.get("state"), "stage": st.get("stage"), "updated_at": st.get("updated_at"),
            "stages": {s: {k: v[k] for k in STAGE_KEYS if k in v} for s, v in st.get("stages", {}).items()},
            "mode": store.mode(d),  # example: 서버가 돌린 작업이 아니다. real: 관리자가 승인한 진짜 실행
        }  # fmt: skip
        prog = manager.progress(job_id)
        if prog and st.get("state") == "running":
            body["progress"] = prog
        if meta.get("real_exceeded"):  # 자동 진짜 실행이 상한 때문에 멈춘 작업만 (넘은 상한의 코드)
            body["exceeded"] = meta["real_exceeded"]
        failed_scene = store.failed_scene(d, st)  # 대본 만들기가 실패한 장면 (숫자만)
        if failed_scene:
            body["failed_scene"] = failed_scene
        retry = meta.get("retry")
        if isinstance(retry, dict) and isinstance(retry.get("count"), int) and retry["count"] > 0:  # 다시 시도한 작업만 (숫자와 짧은 코드)
            body["retry_count"] = retry["count"]
            if isinstance(retry.get("from"), str) and re.fullmatch(r"[a-z_]{1,64}", retry["from"]):
                body["retry_from"] = retry["from"]
        edit = scene_edit.edit_view(st)  # 씬 수정 진행 (state, scene, error 만. 대본은 없다)
        if edit:
            body["edit"] = edit
        if can_continue(request, d, meta, flow):  # 참일 때만 필드를 넣는다 (거짓이면 응답이 예전과 같다)
            body["can_continue"] = True
        if gate and who(request):  # 로그인이 켜진 서버만: 공개 범위, 만든 사람, 이 사용자가 고칠 수 있는지 (꺼져 있으면 응답이 예전과 같다)
            body.update(sharing(meta), can_edit=auth.can_edit(meta, who(request)))
        if st.get("state") == "done":
            result = doc_flow.result_summary(job_id, d) if flow == FLOW_DOC else store.result_summary(job_id, d)
            if result is None and manager.is_active(job_id):  # 마지막 단계는 끝났지만 결과 파일이 아직 안 쓰였다 (이 서버가 바로 뒤에 쓴다): 아직 만드는 중으로 알린다
                body["state"] = "running"
            else:
                body["result"] = result
                subtitles.add_to_result(body["result"], job_id, d, flow == FLOW_DOC, meta)  # 자막 파일이 있을 때만 받기 주소 (없으면 그대로)
                if isinstance(body["result"], dict):  # 강의마다 영상 버전 (화면은 이 값이 바뀔 때만 <video> 를 새로 만든다)
                    store.add_video_versions(d, body["result"].get("lectures"), *lecture_subdir(d))
                    store.add_player_info(job_id, d, body["result"].get("lectures"), *lecture_subdir(d))  # 재생바 장면 칸·미리보기 그림
                    mark_preview_pending(job_id, body["result"].get("lectures"))
        if gate:  # 영상·자막·PPT 주소에 서명(만료 1시간)을 붙인다. <video> 는 헤더를 못 보낸다
            return gate.sign_urls(body, who(request), meta)
        return version_query_urls(body)  # 서명이 없을 때만 ?v=버전 (덮어쓴 영상이 캐시에서 나오지 않게)

    @app.post("/api/jobs/{job_id}/visibility")
    async def set_visibility(request: Request, job_id: str):
        """공개 범위 바꾸기: JSON {"visibility": "public" | "link" | "private"}. 만든 사람과 관리자만 (GET 이 아니라 미들웨어가 can_edit 로 거른다).
        job.json 의 visibility 만 바꾼다. 예전 방식 owner: "public" 작업을 나만 보기·링크 공개로 바꾸면 owner 를 지워 관리자만 고치는 상태가 된다.
        링크 공개(link)는 로그인이 켜진 서버에서만 받는다 (꺼진 서버는 예전처럼 bad_request)."""
        if request.url.query or not request.headers.get("content-type", "").lower().startswith("application/json"):
            raise ApiError("bad_request")
        raw = await request.body()
        try:
            data = json.loads(raw) if len(raw) <= 256 else None
        except ValueError:
            data = None
        value = data.get("visibility") if isinstance(data, dict) and set(data) == {"visibility"} else None
        if value not in auth.VISIBILITIES or (value == auth.LINK and not gate):
            raise ApiError("bad_request")
        d = store.job_dir(job_id)

        def work() -> dict:
            with approve_lock:  # job.json 을 읽고 쓰는 다른 요청과 겹치지 않게
                meta = dict(store.meta(d))
                if store.kind(d) == KIND_EXAMPLE:
                    raise ApiError("bad_request")  # 예시는 언제나 공개
                if value != auth.PUBLIC and meta.get("owner") == auth.PUBLIC:  # 남겨 두면 예전 방식 규칙 때문에 계속 전체 공개로 보인다
                    meta.pop("owner")
                meta["visibility"] = value
                write_json_atomic(d / "job.json", meta)
                return {"visibility": value}

        res = await run_in_threadpool(work)
        log.info("job %s visibility %s", job_id, value)
        return res

    @app.get("/api/jobs/{job_id}/outline")
    def get_outline(job_id: str):
        d = store.job_dir(job_id)
        if store.flow(d) != FLOW_DOC:
            raise ApiError("outline_not_found")
        return doc_flow.outline_view(d)

    @app.get("/api/jobs/{job_id}/outline/edit")
    def get_outline_edit(job_id: str):
        """확인 화면의 "수정하기"용 목차: 기존 목차 응답 + 섹션·핵심 내용 id 와 표시(mark), 편집 가능 여부."""
        d = store.job_dir(job_id)
        if store.flow(d) != FLOW_DOC:
            raise ApiError("outline_not_found")
        return outline_edit.edit_view(d)

    @app.get("/api/jobs/{job_id}/deck.pptx")
    def get_pptx(job_id: str):
        d = store.job_dir(job_id)
        if store.flow(d) != FLOW_DOC:  # PPT로 만들기: 장면 마지막 화면 + 노트에 대본 (받을 때 만든다. 영상이 끝난 작업만)
            if store.kind(d) == KIND_EXAMPLE or store.status(d).get("state") != "done" or manager.is_active(job_id):
                raise ApiError("pptx_not_found")
            try:
                path = deck_frames_pptx.pptx_file(d)
            except deck_frames_pptx.FramesPptxError as e:
                log.warning("frames pptx failed for %s: %s", job_id, e)
                raise ApiError("pptx_failed") from None
            return FileResponse(path, filename="deck.pptx",
                                media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation")
        return FileResponse(
            doc_flow.pptx_file(d), filename="deck.pptx",
            media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        )  # fmt: skip

    @app.get("/api/jobs/{job_id}/inputs")
    def get_inputs(job_id: str):
        """이어서 만들기: 이전 문서 작업의 주제·분량·원본 파일 목록 (소유자와 관리자만: 로그인이 켜졌으면 미들웨어가 can_edit 로 거른다). 읽기만 한다."""
        d = store.job_dir(job_id)
        if store.flow(d) != FLOW_DOC or store.kind(d) == KIND_EXAMPLE:
            raise ApiError("job_not_found")
        form = doc_flow.continue_form(d)
        if not form["files"]:
            raise ApiError("job_not_found")
        return form

    @app.get("/api/jobs/{job_id}/inputs/{n}")
    def get_input_file(job_id: str, n: str):
        d = store.job_dir(job_id)
        if store.flow(d) != FLOW_DOC or store.kind(d) == KIND_EXAMPLE or not re.fullmatch(r"[0-9]{1,3}", n):
            raise ApiError("job_not_found")
        found = next((f for f in doc_flow.continue_inputs(d) if f["n"] == int(n)), None)
        if found is None:
            raise ApiError("job_not_found")
        return FileResponse(found["path"], media_type="application/octet-stream", filename=found["name"])

    @app.get("/api/jobs/{job_id}/thumb")
    def get_thumb(job_id: str):
        """둘러보기 카드 썸네일(jpg). 로그인이 켜진 서버에서는 보기 권한(can_view)이 있는 사용자나 서명 주소만 (미들웨어)."""
        path = thumbnail.thumb_file(store.job_dir(job_id))
        if path is None:
            raise ApiError("thumb_not_found")
        return FileResponse(path, media_type="image/jpeg", content_disposition_type="inline")

    def lecture_subdir(d: Path) -> list[str]:  # 강의 mp4 폴더: 흐름 B(문서)는 video/ 아래
        return [doc_flow.LECTURE_DIR] if store.flow(d) == FLOW_DOC else []

    @app.get("/api/jobs/{job_id}/lectures/{n}/video")
    def get_video(job_id: str, n: str):
        d = store.job_dir(job_id)
        if not re.fullmatch(r"[0-9]{1,3}", n):
            raise ApiError("lecture_not_found")
        path = store.lecture_file(d, int(n), *lecture_subdir(d))
        return FileResponse(  # Range 요청(206)은 FileResponse 가 처리한다
            path, media_type="video/mp4", content_disposition_type="inline", filename=video_filename(store.meta(d), int(n)),
            headers={"Cache-Control": VIDEO_CACHE_CONTROL},  # 영상만: 탐색할 때마다 다시 받지 않게 (아래 상수 설명). 나머지 응답은 위 미들웨어의 no-store 그대로
        )

    @app.get("/api/jobs/{job_id}/lectures/{n}/preview.jpg")
    def get_player_preview(job_id: str, n: str):
        """재생바 미리보기 스프라이트(jpg). 지금 영상에 맞는 것만 (영상을 다시 만들었는데 아직 새로 못 만들었으면 없다). 권한은 영상과 같다 (미들웨어)."""
        d = store.job_dir(job_id)
        if not re.fullmatch(r"[0-9]{1,3}", n):
            raise ApiError("preview_not_found")
        sub = lecture_subdir(d)
        try:
            lectures_dir = store.lecture_file(d, int(n), *sub).parent
        except ApiError:
            raise ApiError("preview_not_found") from None
        path = player_preview.sprite_file(lectures_dir, int(n), store.lecture_version(d, int(n), *sub))
        if path is None:
            raise ApiError("preview_not_found")
        return FileResponse(path, media_type="image/jpeg", content_disposition_type="inline")

    @app.get("/api/jobs/{job_id}/lectures/{n}/subtitles.{ext}")
    def get_subtitles(job_id: str, n: str, ext: str):
        """강의 자막 파일: vtt(영상의 <track>, inline) 또는 srt(내려받기). 작업이 done 이고 그 강의에 자막이 있을 때만."""
        if ext.startswith("en."):  # 영어 자막 lecture_N.en.vtt|srt (api/translate.py)
            return translate.file_for(store, job_id, n, ext)
        d = store.job_dir(job_id)
        return subtitles.file_response(subtitles.subtitle_file(store.status(d), d, store.flow(d) == FLOW_DOC, n, ext), n, ext)

    # ------------------------------------------------------------ 대본 수정 (씬 하나, 흐름 A만): 대본 본문은 GET .../scenes 에서만 나간다
    def mark_preview_pending(job_id: str, lectures: object) -> None:
        """재생바 미리보기 그림을 아직 만드는 중이면 그림이 없는 강의에 preview_pending (화면이 몇 초 뒤 다시 묻는다)."""
        if not isinstance(lectures, list) or not manager.thumb_running(job_id):
            return
        for lec in lectures:
            if isinstance(lec, dict) and "preview_url" not in lec:
                lec["preview_pending"] = True

    @app.get("/api/jobs/{job_id}/scenes")
    def get_scenes(request: Request, job_id: str):
        body = scene_edit.view(job_id, store, settings)
        subtitle_size.add_to_view(body, store, job_id)  # 자막을 화면에 넣은 작업만 장면별 자막 크기 (아니면 그대로)
        scene_layout.add_to_view(body, store, job_id)  # 장면별 옮길 수 있는 상자(placeable)와 저장된 화면 배치
        d = store.job_dir(job_id)
        store.add_video_versions(d, body.get("lectures"), *lecture_subdir(d))
        store.add_player_info(job_id, d, body.get("lectures"), *lecture_subdir(d))  # 재생바 장면 칸·미리보기 그림 (결과 화면과 같다)
        mark_preview_pending(job_id, body.get("lectures"))  # 대본 수정 화면도 그림을 기다린다 (영상 직후·다시 만든 직후에 열면 아직 없다)
        if gate:
            return gate.sign_urls(body, who(request), store.meta(d))
        return version_query_urls(body)

    async def read_script(request: Request, parse=scene_edit.parse_script):  # noqa: ANN001, ANN202
        if request.url.query:  # llm, tts 등 어떤 쿼리도 받지 않는다
            raise ApiError("unsupported_param")
        if not request.headers.get("content-type", "").lower().startswith("application/json"):
            raise ApiError("bad_request")
        raw = bytearray()
        async for part in request.stream():  # Content-Length 가 없거나 거짓이어도 읽는 도중에 끊는다
            raw += part
            if len(raw) > scene_edit.MAX_BODY_BYTES:
                raise ApiError("script_too_large")
        return parse(bytes(raw))

    @app.post("/api/jobs/{job_id}/scenes/{n}/check")
    async def check_scene(request: Request, job_id: str, n: str):
        """[검사]: 저장하지 않는다. 숫자와 코드만 돌려준다."""
        script, no_cue = await read_script(request, scene_edit.parse_check_body)  # no_cue: 일부러 뺀 강조 (선택)
        return await run_in_threadpool(scene_edit.check, job_id, n, script, store, settings, usage, no_cue)

    @app.post("/api/jobs/{job_id}/scenes/{n}/edit", status_code=202)
    async def edit_scene(request: Request, job_id: str, n: str):
        """[저장하고 이 씬 다시 만들기]: 검사를 통과하면 202 를 돌려주고 뒤에서 그 씬만 다시 만든다. 진행은 GET /api/jobs/{id} 의 edit."""
        # subtitle: 선택 자막 크기, no_cue: 일부러 뺀 강조, placement: 선택 화면 배치 (모두 없으면 지금과 같다)
        script, subtitle, no_cue, placement, screen = await read_script(request, scene_layout.parse_edit)  # screen: 화면 글 (api/scene_text.py)

        def work() -> dict:
            with approve_lock:  # 같은 작업의 다른 수정, 목차 저장과 겹치지 않게
                return scene_edit.start_edit(job_id, n, script, manager, usage, subtitle=subtitle, no_cue=no_cue, placement=placement, screen=screen)

        res = await run_in_threadpool(work)
        if res["state"] == "done":  # 바뀐 게 없어 다시 만들지 않았다 (202 대신 200)
            return JSONResponse(res, status_code=200)
        return res

    @app.get("/api/jobs/{job_id}/scenes/{n}/stage")
    def get_scene_stage(request: Request, job_id: str, n: str):
        """[화면 배치] 편집 화면이 렌더러 Scene 에 넘길 props (소리·강조 시각·자막 흐름 없음, 대본 없음)와 가장 넓은 자막 한 줄."""
        body = scene_layout.stage(job_id, n, store)
        if gate:
            return gate.sign_urls(body, who(request), store.meta(store.job_dir(job_id)))
        return body

    @app.get("/api/jobs/{job_id}/scenes/{n}/image")
    def get_scene_image(job_id: str, n: str):
        """그 장면 사진 (편집 화면의 <img>). 로그인이 켜진 서버에서는 서명 주소나 보기 권한 (미들웨어)."""
        return scene_layout.image(job_id, n, store)

    @app.post("/api/jobs/{job_id}/scenes/{n}/speak")
    async def speak_sentence(request: Request, job_id: str, n: str):
        """고친 문장 하나 미리듣기: 음성 바이트 (mp3, mock 은 무음 wav). 영상은 바꾸지 않는다. 진짜 음성은 하루 사용량에서 차감한다."""
        ip = request.client.host if request.client else "unknown"
        if not speak_limiter.allow(ip):  # 본문을 읽기 전에
            raise ApiError("rate_limited")
        text = await read_script(request, scene_speak.parse_text)
        res = await run_in_threadpool(scene_speak.speak, job_id, n, text, manager, usage)
        return Response(content=res.audio, media_type=res.media_type,
                        headers={"Cache-Control": "no-store", "X-Speak-Mode": res.mode, "X-Speak-Cached": "1" if res.cached else "0"})

    # ------------------------------------------------------------ AI 도우미: 제안(미리보기)과 적용. 제공자·모델 이름은 응답에 나가지 않는다 (api/scene_assist.py)
    async def read_assist_form(request: Request) -> tuple[str, tuple[bytes, str | None] | None, bool, str | None]:
        """multipart 본문: prompt(글), image(사진 한 장, 선택), base_script(고친 대본, 선택). 크기는 media.images.MAX_IMAGE_BYTES 를 쓴다.
        검사는 scene_assist.prepare_image 와 scene_assist.check_base."""
        if request.url.query:
            raise ApiError("unsupported_param")
        try:
            length = int(request.headers.get("content-length", ""))
        except ValueError:
            raise ApiError("bad_form") from None
        if length > MAX_IMAGE_BYTES + BODY_OVERHEAD:
            raise ApiError("assist_image_too_large")
        try:
            async with request.form(max_files=1, max_fields=2) as form:
                keys = [k for k, _ in form.multi_items()]
                if not set(keys) <= {"prompt", "image", "base_script"} or len(keys) != len(set(keys)) or "prompt" not in keys:
                    raise ApiError("unsupported_param")
                text = form.get("prompt")
                if not isinstance(text, str):
                    raise ApiError("bad_form")
                prompt = scene_assist.parse_prompt(json.dumps({"prompt": text}).encode(), settings.assist_prompt_max_chars)
                base = form.get("base_script")
                if base is not None and not isinstance(base, str):
                    raise ApiError("bad_form")
                upload = form.get("image")
                if upload is None:
                    return prompt, None, False, base
                if not isinstance(upload, UploadFile):
                    raise ApiError("bad_form")
                data = await upload.read(MAX_IMAGE_BYTES + 1)
                if len(data) > MAX_IMAGE_BYTES:
                    raise ApiError("assist_image_too_large")
                return prompt, (data, upload.filename), False, base
        except (MultiPartException, HTTPException):
            raise ApiError("bad_form") from None

    @app.post("/api/jobs/{job_id}/scenes/{n}/assist")
    async def assist_suggest(request: Request, job_id: str, n: str):
        """[도우미에게 부탁하기]: 화면 글과 대본 제안을 만들어 미리보기로 돌려준다. 영상은 만들지 않는다."""
        ip = request.client.host if request.client else "unknown"
        if not edit_limiter.allow(ip):
            raise ApiError("rate_limited")
        if request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
            prompt, image, remove_image, base_script = await read_assist_form(request)  # 사진 한 장을 함께 보내는 요청
            base_no_cue = None  # 사진 화면(image_focus)은 강조를 뺄 수 없다
        else:
            image = None
            prompt, remove_image, base_script, base_no_cue = await read_script(request, lambda raw: scene_assist.parse_request(raw, settings.assist_prompt_max_chars))
        principal = who(request)
        core = getattr(app.state, "assist_settings_fn", None)  # 테스트용 주입 (없으면 .env 설정)
        return await run_in_threadpool(
            scene_assist.suggest, job_id, n, prompt, manager, usage, user=principal.sub if principal else None,
            core=core() if core else None, llm_factory=getattr(app.state, "assist_llm_fn", None), image=image, remove_image=remove_image,
            base_script=base_script, base_no_cue=base_no_cue,
        )  # fmt: skip

    @app.post("/api/jobs/{job_id}/scenes/{n}/assist/apply", status_code=202)
    async def assist_apply(request: Request, job_id: str, n: str):
        """[적용]: 저장된 제안을 다시 검사하고 그 장면만 다시 만든다. 진행은 GET /api/jobs/{id} 의 edit."""
        ip = request.client.host if request.client else "unknown"
        if not edit_limiter.allow(ip):
            raise ApiError("rate_limited")
        proposal_id, edit = await read_script(request, scene_assist.parse_apply_request)  # edit: 미리보기에서 고친 대본·표 칸 (선택)

        def work() -> dict:
            with approve_lock:  # 같은 작업의 다른 수정, 목차 저장과 겹치지 않게
                return scene_assist.start_apply(job_id, n, proposal_id, manager, usage, edit=edit)

        return await run_in_threadpool(work)

    @app.post("/api/jobs/{job_id}/scenes/{n}/assist/sync-script")
    async def assist_sync_script(request: Request, job_id: str, n: str):
        """[대본도 맞추기]: 미리보기에서 고친 표에 맞게 대본만 다시 써서 돌려준다. 제안·영상은 바꾸지 않는다."""
        ip = request.client.host if request.client else "unknown"
        if not edit_limiter.allow(ip):
            raise ApiError("rate_limited")
        proposal_id, edit = await read_script(request, scene_assist.parse_apply_request)
        if edit is None:
            raise ApiError("bad_request")
        principal = who(request)
        core = getattr(app.state, "assist_settings_fn", None)
        return await run_in_threadpool(
            scene_assist.sync_script, job_id, n, proposal_id, edit, manager, usage, user=principal.sub if principal else None,
            core=core() if core else None, llm_factory=getattr(app.state, "assist_llm_fn", None),
        )  # fmt: skip

    @app.post("/api/jobs/{job_id}/scenes/{n}/assist/undo", status_code=202)
    async def assist_undo(request: Request, job_id: str, n: str):
        """[이전 모습으로 되돌리기]: 도우미 [적용] 직전의 그 장면으로 되돌리고 그 장면만 다시 만든다. 직접 고친 뒤라면 {"force": true} 가 있어야 한다."""
        ip = request.client.host if request.client else "unknown"
        if not edit_limiter.allow(ip):
            raise ApiError("rate_limited")
        force = await read_script(request, scene_assist.parse_undo)

        def work() -> dict:
            with approve_lock:  # 같은 작업의 다른 수정, 목차 저장과 겹치지 않게
                return scene_assist.start_undo(job_id, n, force, manager, usage)

        return await run_in_threadpool(work)

    # ------------------------------------------------------------ 읽는 법(발음) 수정: 용어집과 음성 글자 미리보기는 GET .../pronunciation 에서만 나간다
    @app.get("/api/jobs/{job_id}/pronunciation")
    def get_pronunciation(job_id: str):
        return pronunciation.view(job_id, store, settings)

    async def read_entries(request: Request, *, allow_account: bool = False, allow_display: bool = False, max_entries: int = pronunciation.MAX_ENTRIES,
                           max_bytes: int = pronunciation.MAX_BODY_BYTES, extras: dict | None = None):  # fmt: skip
        """본문 {"entries": {...}} (allow_account 면 선택 키 "account": bool 도). allow_account 면 (entries, account) 를 돌려준다."""
        if request.url.query:
            raise ApiError("unsupported_param")
        if not request.headers.get("content-type", "").lower().startswith("application/json"):
            raise ApiError("bad_request")
        raw = bytearray()
        async for part in request.stream():
            raw += part
            if len(raw) > max_bytes:
                raise ApiError("glossary_too_large")
        return pronunciation.parse_entries(bytes(raw), allow_account=allow_account, allow_display=allow_display, max_entries=max_entries, max_bytes=max_bytes, extras=extras)

    @app.post("/api/jobs/{job_id}/pronunciation/check")
    async def check_pronunciation(request: Request, job_id: str):
        """[검사]: 저장하지 않는다. 읽는 법이 바뀌는 씬 번호와 코드만. 선택 키 detail: true 면 낱말별 이유(reasons)도."""
        opts = {"detail": False}
        entries = await read_entries(request, extras=opts)
        return await run_in_threadpool(pronunciation.check, job_id, entries, store, settings, usage, opts["detail"])

    @app.get("/api/jobs/{job_id}/pronunciation/stale")
    def get_stale_pronunciation(job_id: str, extra_chars: int = 0, extra_edits: int = 0):
        """저장만 해 둔 읽는 법이 아직 안 만들어진 씬과 (진짜 음성이면) 글자·횟수·한도 계산. extra_*: 같이 만들 고친 씬들이 쓸 몫."""
        if not 0 <= extra_chars <= 100_000 or not 0 <= extra_edits <= 100:
            raise ApiError("bad_request")
        return pronunciation.stale_view(job_id, store, settings, usage, extra_chars, extra_edits)

    @app.post("/api/jobs/{job_id}/pronunciation/rebuild", status_code=202)
    async def rebuild_pronunciation(request: Request, job_id: str):
        """[낡은 씬 다시 만들기]: 저장만 해 둔 읽는 법을 고른 씬에 반영한다 (뒤에서 만들고 202, 진행은 GET /api/jobs/{id} 의 edit)."""
        if request.url.query or not request.headers.get("content-type", "").lower().startswith("application/json"):
            raise ApiError("bad_request")
        raw = bytearray()
        async for part in request.stream():  # Content-Length 가 없거나 거짓이어도 읽는 도중에 끊는다
            raw += part
            if len(raw) > pronunciation.MAX_BODY_BYTES:
                raise ApiError("glossary_too_large")
        targets = pronunciation.parse_scenes(bytes(raw))

        def work() -> dict:
            with approve_lock:
                return pronunciation.start_rebuild(job_id, targets, manager, usage)

        return await run_in_threadpool(work)

    @app.post("/api/jobs/{job_id}/pronunciation", status_code=202)
    async def edit_pronunciation(request: Request, job_id: str):
        """[저장]: 바뀌는 씬이 있으면 202 와 함께 뒤에서 그 씬만 다시 만든다 (진행은 GET /api/jobs/{id} 의 edit). 없으면 저장만 하고 200."""
        opts = {"rebuild": True}  # false: 고친 대본이 있을 때 저장만 (만들 때 함께 적용). 안 보내면 예전과 같다
        entries, account = await read_entries(request, allow_account=True, extras=opts)
        p = who(request)

        def work() -> dict:
            with approve_lock:  # 대본 수정, 목차 저장과 겹치지 않게
                res = pronunciation.start(job_id, entries, manager, usage, opts["rebuild"])
            if account:  # "내 모든 영상에도 저장": 이 영상 저장이 받아들여진 뒤 계정 용어집에도 (다음 영상부터 자동)
                glossaries.update(p.email if p else None, entries)
            return res

        res = await run_in_threadpool(work)
        if res["state"] == "done":
            return JSONResponse(res, status_code=200)
        return res

    # ------------------------------------------------------------ 계정(회사) 용어집: 한 번 등록하면 다음에 올리는 영상부터 자동 (로그인이 꺼져 있으면 공용 하나)
    def glossary_display(owner: str | None) -> dict:
        """표시 글자가 있을 때만 응답에 "display" 를 더한다 (없으면 응답이 예전과 같은 모양이라 옛 화면도 그대로 쓴다)."""
        d = glossaries.display(owner)
        return {"display": d} if d else {}

    @app.get("/api/glossary")
    def get_glossary(request: Request):
        p = who(request)
        owner = p.email if p else None
        return {"glossary": glossaries.flat(owner), **glossary_display(owner), "max_entries": settings.glossary_max_entries}

    @app.post("/api/glossary")
    async def save_glossary(request: Request):
        """{"entries": {"낱말": "읽는 법" | null}} 를 계정 용어집에 더하거나 지운다 (여러 줄 붙여 넣기·CSV 는 화면이 entries 로 바꿔 보낸다)."""
        entries = await read_entries(request, allow_display=True, max_entries=settings.glossary_max_entries, max_bytes=GLOSSARY_BODY_BYTES)
        p = who(request)
        owner = p.email if p else None
        flat = await run_in_threadpool(glossaries.update, owner, entries)
        return {"glossary": flat, **glossary_display(owner), "max_entries": settings.glossary_max_entries}

    @app.get("/api/glossary/hints")
    def glossary_hints(word: str = ""):
        """용어 사전의 추천 읽는 법: 발음 교정과 같은 추천(용어 추천 목록 → 한 글자씩 읽기). 저장하지 않는다."""
        w = word.strip()
        if not w or len(w) > GLOSSARY_HINT_WORD_MAX or any(c in w for c in "{}\r\n\t"):
            raise ApiError("glossary_invalid")
        return {"word": w, "hints": hints_for(w)[:GLOSSARY_HINT_MAX]}

    @app.post("/api/glossary/speak")
    async def glossary_speak_reading(request: Request):
        """용어 사전의 읽는 법 미리 듣기: 음성 바이트 (mp3, mock 서버는 무음 wav). 진짜 음성은 하루 사용량에서 차감한다 (api/glossary_speak.py)."""
        ip = request.client.host if request.client else "unknown"
        if not speak_limiter.allow(ip):  # 본문을 읽기 전에 (문장 미리듣기와 같은 분당 한도를 함께 쓴다)
            raise ApiError("rate_limited")
        text = await read_script(request, glossary_speak.parse_text)
        p = who(request)
        res = await run_in_threadpool(glossary_speak.speak, text, p.email if p else None, manager, usage)
        return Response(content=res.audio, media_type=res.media_type,
                        headers={"Cache-Control": "no-store", "X-Speak-Mode": res.mode, "X-Speak-Cached": "1" if res.cached else "0"})

    # ------------------------------------------------------------ 업로드 -> 실행
    def precheck(request: Request, *, forms: tuple[str, ...] = ("multipart/form-data",), busy: bool = True, edit: bool = False) -> None:
        ip = request.client.host if request.client else "unknown"
        if not (edit_limiter if edit else limiter).allow(ip):  # edit: 승인·목차 저장·분량 바꾸기는 업로드와 따로 센다
            raise ApiError("rate_limited")
        if request.url.query:  # llm, tts, voice 등 어떤 쿼리도 받지 않는다 (무시가 아니라 거절)
            raise ApiError("unsupported_param")
        if forms and not request.headers.get("content-type", "").lower().startswith(forms):
            raise ApiError("bad_form")
        if busy and manager.is_busy():  # 본문을 읽기 전에 빠르게 거절 (시작 시점에 한 번 더 원자적으로 확인한다)
            raise ApiError("busy")

    @app.post("/api/jobs", status_code=202)
    async def create_job(request: Request):
        precheck(request)
        if len(store.all_ids()) >= settings.max_stored_jobs:
            raise ApiError("storage_full")
        owner = who(request).email if who(request) else None
        if settings.real_auto_enabled():  # 파일을 저장하기 전에: 키가 없거나 오늘 한도가 이미 찼으면 바로 알린다
            auto_gate(owner)
        try:
            async with request.form(max_files=1, max_fields=4) as form:
                keys = {k for k, _ in form.multi_items()}
                if not keys <= ALLOWED_FORM_FIELDS or len(form.getlist("file")) > 1:
                    raise ApiError("unsupported_param")
                upload = form.get("file")
                if not isinstance(upload, UploadFile):
                    raise ApiError("missing_file")
                check_extension(upload.filename)
                subs = subtitles.form_value(form)  # 없으면 off
                return await run_in_threadpool(_accept, upload, subs, owner)
        except (MultiPartException, HTTPException):
            raise ApiError("bad_form") from None

    def _accept(upload: UploadFile, subs: str = subtitles.OFF, owner: str | None = None) -> dict:
        job_id = uuid.uuid4().hex
        job_dir = store.root / job_id
        store.root.mkdir(parents=True, exist_ok=True)
        job_dir.mkdir(mode=0o700)
        try:
            pptx = job_dir / INPUT_NAME
            save_limited(upload.file, pptx, max_upload)
            validate_pptx(pptx, max_unzipped_bytes=settings.max_unzipped_mb * 1024 * 1024, max_slides=settings.max_slides)
            write_json_atomic(job_dir / "job.json", {"display_name": display_name(upload.filename), "created_at": now_iso(),
                                                     **({"owner": owner} if owner else {})})  # fmt: skip
            if subs != subtitles.OFF:  # 자막을 고른 경우만 기록 (off 면 job.json 이 자막 전과 같다). 실행 스레드가 시작하기 전에 쓴다
                write_json_atomic(job_dir / "job.json", {**store.meta(job_dir), **subtitles.meta(subs)})
            write_json_atomic(job_dir / "status.json", initial_status(sha256_file(pptx)))
            glossaries.snapshot_into(owner, job_dir)  # 계정 용어집을 이 영상 용어집으로 (비어 있으면 아무것도 쓰지 않는다)
            manager.start(job_id, auto_deck_work if settings.real_auto_enabled() else None)  # 슬롯이 없으면 busy
        except BaseException:
            safe_rmtree(job_dir, store.root)
            raise
        log.info("job %s accepted", job_id)
        return {"job_id": job_id, "state": "pending"}

    # ------------------------------------------------------------ 흐름 B: 문서 (+ 주제) -> 목차 (확인 대기)
    @app.post("/api/doc-jobs", status_code=202)
    async def create_doc_job(request: Request):
        precheck(request, forms=("multipart/form-data", "application/x-www-form-urlencoded"))  # 자료 없이 주제만이면 파일이 없다
        if len(store.all_ids()) >= settings.max_stored_jobs:
            raise ApiError("storage_full")
        if settings.real_auto_enabled():  # PPT 와 같이 파일을 저장하기 전에: 키가 없거나 오늘 한도가 이미 찼으면 바로 알린다
            auto_gate(who(request).email if who(request) else None, jobs=False)
        try:
            async with request.form(max_files=doc_flow.MAX_DOC_FILES + 1, max_fields=8) as form:
                keys = {k for k, _ in form.multi_items()}
                if not keys <= DOC_FORM_FIELDS or any(len(form.getlist(k)) > 1 for k in ("topic", "audience", "minutes", "from_job")):
                    raise ApiError("unsupported_param")
                fields = {k: _text_field(form.get(k)) for k in ("topic", "audience", "minutes")}
                files = form.getlist("files")
                if not files:  # 웹은 문서가 필수다 (주제는 선택: 비우면 문서에서 정한다). 주제만으로는 CLI 에서
                    raise ApiError("missing_doc")
                if len(files) > doc_flow.MAX_DOC_FILES:
                    raise ApiError("too_many_files")
                if not all(isinstance(f, UploadFile) for f in files):
                    raise ApiError("bad_form")
                exts = [check_doc_extension(f.filename, doc_flow.EXTENSIONS) for f in files]
                meta = _doc_meta(fields)
                from_job = _text_field(form.get("from_job"))
                if from_job:  # 이어 만들기: 요청자가 이어 만들 수 있는 이전 문서 작업이어야 한다 (아니면 inputs 와 같이 job_not_found)
                    prev = store.job_dir(from_job)
                    if not can_continue(request, prev, store.meta(prev), store.flow(prev)):
                        raise ApiError("job_not_found")
                return await run_in_threadpool(_accept_doc, files, exts, meta, who(request).email if who(request) else None, from_job or None)
        except (MultiPartException, HTTPException):
            raise ApiError("bad_form") from None

    @app.post("/api/doc-recommend")
    async def recommend_doc_minutes(request: Request):
        """문서 화면의 추천 분량. 파일(files)만 받아 읽고 버린다: 작업을 만들지 않고 외부 호출도 없다.

        검사는 /api/doc-jobs 와 같다 (형식·개수·확장자·합계 크기·PDF 시그니처). 응답은 doc_flow.recommend_from_files.
        """
        ip = request.client.host if request.client else "unknown"
        if not recommend_limiter.allow(ip):
            raise ApiError("rate_limited")
        if request.url.query:
            raise ApiError("unsupported_param")
        if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
            raise ApiError("bad_form")
        try:
            async with request.form(max_files=doc_flow.MAX_DOC_FILES + 1, max_fields=1) as form:
                if {k for k, _ in form.multi_items()} != {"files"}:
                    raise ApiError("unsupported_param" if form.multi_items() else "missing_doc")
                files = form.getlist("files")
                if len(files) > doc_flow.MAX_DOC_FILES:
                    raise ApiError("too_many_files")
                if not all(isinstance(f, UploadFile) for f in files):
                    raise ApiError("bad_form")
                exts = [check_doc_extension(f.filename, doc_flow.EXTENSIONS) for f in files]
                return await run_in_threadpool(_recommend_doc, files, exts)
        except (MultiPartException, HTTPException):
            raise ApiError("bad_form") from None

    @app.post("/api/deck-estimate")
    async def estimate_deck_minutes(request: Request):
        """PPT 화면의 예상 영상 길이. 파일(file)만 받아 길이를 어림하고 버린다: 작업을 만들지 않고 외부 호출도 없다.

        검사는 /api/jobs 와 같다 (확장자·크기·zip 구조·슬라이드 수). 응답은 {"slides": 장 수, "minutes": 약 몇 분 | None}.
        PPT 는 슬라이드 구성으로 길이가 정해지므로 분량을 고르지 않는다. 길이는 api.deck_estimate (장면 나누기를 AI 없이 미리 돌린다).
        추천 분량과 같은 요청 한도를 나눠 쓴다.
        """
        ip = request.client.host if request.client else "unknown"
        if not recommend_limiter.allow(ip):
            raise ApiError("rate_limited")
        if request.url.query:
            raise ApiError("unsupported_param")
        if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
            raise ApiError("bad_form")
        try:
            async with request.form(max_files=2, max_fields=1) as form:
                if {k for k, _ in form.multi_items()} != {"file"} or len(form.getlist("file")) > 1:
                    raise ApiError("unsupported_param" if form.multi_items() else "missing_file")
                upload = form.get("file")
                if not isinstance(upload, UploadFile):
                    raise ApiError("missing_file")
                check_extension(upload.filename)
                return await run_in_threadpool(_estimate_deck, upload)
        except (MultiPartException, HTTPException):
            raise ApiError("bad_form") from None

    def _estimate_deck(upload: UploadFile) -> dict:
        with tempfile.TemporaryDirectory(prefix="deck-estimate-") as tmp:  # 작업 폴더(JOBS_DIR) 밖: 작업 목록에 잡히지 않게
            pptx = Path(tmp) / INPUT_NAME
            save_limited(upload.file, pptx, max_upload)
            slides = validate_pptx(pptx, max_unzipped_bytes=settings.max_unzipped_mb * 1024 * 1024, max_slides=settings.max_slides)
            tts = "real" if settings.real_auto_enabled() else "mock"  # 이 서버가 실제로 만드는 음성으로 잰다
            try:
                minutes = deck_estimate.estimate_minutes(pptx, Path(tmp) / "work", tts_mode=tts, style=MOCK_STYLE)
            except Exception:  # 읽지 못하는 PPT 는 길이만 알리지 않는다 (만들기에서 이유를 알려 준다)
                log.warning("deck estimate failed", exc_info=True)
                minutes = None
        return {"slides": slides, "minutes": minutes}

    def _recommend_doc(files: list[UploadFile], exts: list[str]) -> dict:
        with tempfile.TemporaryDirectory(prefix="doc-recommend-") as tmp:  # 작업 폴더(JOBS_DIR) 밖: 작업 목록에 잡히지 않게
            root = Path(tmp)
            left, paths = max_upload, []
            for i, (f, ext) in enumerate(zip(files, exts, strict=True), 1):
                path = root / f"{i:02d}{ext}"
                left -= save_limited(f.file, path, left)
                if ext == ".pdf":
                    validate_pdf(path)
                paths.append(path)
            auto = settings.real_auto_enabled()  # 자동 진짜 실행 서버만: 실제로 통과하는 분량 안에서 추천한다 (상한이 0 이면 10분까지)
            return doc_flow.recommend_from_files(paths, root, settings.real_max_scenes if auto else 0, settings.real_max_chars if auto else 0)

    def _accept_doc(files: list[UploadFile], exts: list[str], meta: dict, owner: str | None = None, from_job: str | None = None) -> dict:
        job_id = uuid.uuid4().hex
        job_dir = store.root / job_id
        store.root.mkdir(parents=True, exist_ok=True)
        job_dir.mkdir(mode=0o700)
        try:
            inputs = job_dir / doc_flow.INPUTS_DIR
            inputs.mkdir()
            left = max_upload  # 파일 합계 상한
            names = []
            for i, (f, ext) in enumerate(zip(files, exts, strict=True), 1):
                path = inputs / f"{i:02d}{ext}"
                left -= save_limited(f.file, path, left)
                if ext == ".pdf":
                    validate_pdf(path)
                names.append(display_name(f.filename))
            shown = meta["topic"] or Path(names[0]).stem  # 주제가 비었으면 목차가 나올 때까지 첫 파일 이름으로 보인다
            cont = doc_flow.continued_meta(store.job_dir(from_job), job_dir) if from_job else {}  # 이어 만들기일 때만 (아니면 job.json 이 예전과 같다)
            with title_number.LOCK:  # 이어서 만들기만 같은 이름에 번호 (처음 올린 영상은 그대로). 번호를 정하고 쓰기까지 한 번에
                if from_job:
                    shown = title_number.next_title(store, shown, owner, exclude=job_id)
                write_json_atomic(job_dir / "job.json", {"display_name": shown, "created_at": now_iso(), "flow": FLOW_DOC,
                                                         **meta, "files": names, **({"owner": owner} if owner else {}), **cont})  # fmt: skip
            write_json_atomic(job_dir / "status.json", doc_flow.initial_status())
            glossaries.snapshot_into(owner, job_dir)  # 승인 뒤 영상을 만들 때 video/glossary.json 으로 넘긴다 (doc_flow.approve_and_render)
            manager.start(job_id, doc_work)
        except BaseException:
            safe_rmtree(job_dir, store.root)
            raise
        log.info("doc job %s accepted (%d files)", job_id, len(files))
        return {"job_id": job_id, "state": "pending"}

    @app.post("/api/jobs/{job_id}/approve", status_code=202)
    def approve(request: Request, job_id: str, raw: bytes = subtitles.APPROVE_BODY):
        """확인 화면의 "이 목차로 만들기". 본문은 선택: 없거나 {} 이면 자막 off, {"subtitles": ...} 만 받는다. review 대기 중인 흐름 B 작업만."""
        precheck(request, forms=(), busy=False, edit=True)  # busy 는 아래 start 가 확인한다 (상태 오류를 먼저 알려 준다)
        d = store.job_dir(job_id)
        if store.flow(d) != FLOW_DOC:
            raise ApiError("not_in_review")
        subs = subtitles.approve_value(raw, request.headers.get("content-type"))
        if settings.real_auto_enabled():  # 자동 진짜 실행: 확인 단계를 서버가 대신한다 (자막은 진짜 실행이 burn 으로 고정)
            try:
                auto_gate(auth.owner_of(store.meta(d)) if gate else None)
                res = start_real_doc(job_id, None)
            except ApiError as e:
                raise public_exceeded(e) if e.code == "estimate_exceeded" else e from None
            log.info("doc job %s approved (real, auto)", job_id)
            return res
        with approve_lock:
            if store.status(d).get("state") == "review":
                doc_flow.precheck_scenes(d)  # 장면을 못 만드는 목차는 시작 전에 422 (아무것도 쓰지 않는다)
            doc_flow.claim_review(d)
            meta = store.meta(d)
            if subs != subtitles.OFF:  # 자막을 고른 경우만 기록 (off 면 job.json 이 자막 전과 같다). 실행 스레드가 시작하기 전에 쓴다
                write_json_atomic(d / "job.json", {**meta, **subtitles.meta(subs)})
            try:
                manager.start(job_id, lambda job_dir, on_progress: doc_flow.approve_and_render(
                    job_dir, on_progress=on_progress, run_video=manager.video_fn, settings=mock_settings()))  # fmt: skip
            except ApiError:
                doc_flow.release_review(d)
                if subs != subtitles.OFF:
                    write_json_atomic(d / "job.json", meta)  # 시작하지 못했다(busy): 자막 기록도 되돌린다
                raise
        log.info("doc job %s approved", job_id)
        return {"job_id": job_id, "state": "running"}

    # ------------------------------------------------------------ 진짜 실행 (관리자만): 예상 → 승인. 흐름 B 는 승인 전 목차, 흐름 A 는 끝난 mock 작업(새 real 작업을 만든다). 기존 approve 와 업로드는 항상 mock
    def real_guard(request: Request) -> None:
        precheck(request, forms=(), busy=False)  # 속도 제한(토큰 추측도 센다)과 쿼리 거절(llm, tts, voice 등)
        if gate:  # 로그인이 켜졌으면 관리자 로그인(미들웨어가 이미 확인)이 관리자 확인이다. X-Admin-Token 은 보지 않는다
            if not settings.real_enabled():
                raise ApiError("real_disabled")
            return
        real_run.check_admin(settings, request.headers.get(real_run.ADMIN_HEADER))

    def real_quote(job_id: str) -> tuple[Path, DeckSettings, str, real_run.Quote]:
        """검사를 모두 통과한 뒤에만 키를 읽고, 호출 0회로 예상을 계산한다. 상한을 넘으면 estimate_exceeded."""
        d = store.job_dir(job_id)
        if store.flow(d) != FLOW_DOC or store.status(d).get("state") != "review":
            raise ApiError("not_in_review")
        deck, voice = real_run.load_real_settings()
        est = doc_flow.estimate_for_review(d, run_video=manager.video_fn, settings=deck, voice=voice,
                                           max_scenes=settings.real_max_scenes, max_chars=settings.real_max_chars)  # fmt: skip
        quote = real_run.make_quote(settings, deck, voice, flow=FLOW_DOC, job_id=job_id, digest=doc_flow.review_digest(d), est=est,
                                    usage=usage, busy=manager.is_busy(), notice=DOC_NOTICE)  # fmt: skip
        return d, deck, voice, quote

    def deck_quote(job_id: str) -> tuple[Path, Path, DeckSettings, str, real_run.Quote]:
        """흐름 A: 끝난 mock 작업(원본)의 input.pptx 로 같은 방식. 원본 자격을 먼저 보고, 그다음에야 키를 읽는다."""
        d = store.job_dir(job_id)
        pptx = deck_real.check_source(store, d)
        deck, voice = real_run.load_real_settings()
        est = deck_real.estimate_for_deck(pptx, run_fn=manager.run_fn, settings=deck, voice=voice, max_scenes=settings.real_max_scenes,
                                          max_chars=settings.real_max_chars, timeout=settings.real_estimate_timeout_sec, slot=estimate_slot)  # fmt: skip
        quote = real_run.make_quote(settings, deck, voice, flow=FLOW_DECK, job_id=job_id, digest=deck_real.deck_digest(pptx), est=est,
                                    usage=usage, busy=manager.is_busy(), notice=DECK_NOTICE)  # fmt: skip
        return d, pptx, deck, voice, quote

    def start_real_doc(job_id: str, given: str | None, fresh: frozenset[int] | None = None) -> dict:
        """흐름 B 진짜 실행 시작. given 이 있으면(관리자 승인) 사람이 본 해시와 같을 때만, 없으면(자동 모드) 같은 잠금 안에서 방금 계산한 예상으로 시작한다."""
        with approve_lock:  # 같은 작업의 승인, 목차 저장, 수정과 겹치지 않게. 해시도 이 안에서 다시 계산한다
            d, deck, voice, quote = real_quote(job_id)
            if given is not None and not real_run.hash_matches(quote, given):
                raise ApiError("estimate_changed")
            if manager.is_busy():
                raise ApiError("busy")
            day = usage.day()
            usage.reserve(job_id, quote.reserve, settings.real_daily_chars, day, max_starts=jobs_cap())
            meta = store.meta(d)
            try:
                doc_flow.claim_review(d)
                write_json_atomic(d / "job.json", {**meta, "mode": "real",
                                                   "real": {"reserved_chars": quote.reserve, "hash8": quote.hash[:8]}})  # fmt: skip
                real = {"voice": voice, "max_scenes": settings.real_max_scenes, "max_chars": settings.real_max_chars,
                        "confirm": real_run.confirm_matching(quote.approved)}  # fmt: skip

                def run(job_dir: Path, on_progress) -> None:  # noqa: ANN001
                    try:
                        with retry_hint.use_fresh_scenes(fresh):  # 다시 시도만: 실패했던 장면은 캐시된 같은 응답을 쓰지 않는다 (None 이면 아무것도 안 한다)
                            doc_flow.approve_and_render(job_dir, on_progress=on_progress, run_video=manager.video_fn, settings=deck, real=real)
                    except BaseException:
                        if not doc_flow.tts_started(job_dir):
                            usage.release(job_id, day)  # 음성 전에 실패하면 환불. 들어간 뒤면 이미 썼을 수 있어 그대로 둔다
                        raise

                manager.start(job_id, run)
            except BaseException:
                usage.release(job_id, day, uncount=True)  # 시작하지 못했다: 되돌린다 (review 대기, 예약, 시작 횟수, 표시)
                if (store.status(d).get("stages") or {}).get("review", {}).get("state") == "running":
                    doc_flow.release_review(d)
                write_json_atomic(d / "job.json", meta)
                raise
        return {"job_id": job_id, "state": "running", "mode": "real"}

    @app.post("/api/jobs/{job_id}/real-estimate")
    async def real_estimate(request: Request, job_id: str):
        """진짜로 만들면 예상 몇 회, 몇 자인지. 외부 호출 0회, 작업 폴더에 쓰지 않는다. 본문 없음."""
        real_guard(request)
        async for part in request.stream():
            if part:
                raise ApiError("unsupported_param")
        d = store.job_dir(job_id)
        if store.flow(d) == FLOW_DECK:
            return (await run_in_threadpool(deck_quote, job_id))[4].view
        return (await run_in_threadpool(real_quote, job_id))[3].view

    @app.post("/api/jobs/{job_id}/real-approve", status_code=202)
    async def real_approve(request: Request, job_id: str):
        """사람이 예상을 보고 승인한다. 본문 {"estimate_hash"} 만. 해시가 지금 계산과 같을 때만 하루 글자를 예약하고 시작한다."""
        real_guard(request)
        if not request.headers.get("content-type", "").lower().startswith("application/json"):
            raise ApiError("bad_request")
        raw = bytearray()
        async for part in request.stream():
            raw += part
            if len(raw) > 1024:
                raise ApiError("bad_request")
        try:
            body = json.loads(bytes(raw).decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ApiError("bad_request") from None
        if not isinstance(body, dict):
            raise ApiError("bad_request")
        if set(body) != {"estimate_hash"}:
            raise ApiError("unsupported_param")  # llm, tts, voice 등은 무시하지 않고 거절
        given = body["estimate_hash"]
        if not isinstance(given, str) or not re.fullmatch(real_run.HASH_RE, given):
            raise ApiError("bad_request")

        def work_deck() -> dict:
            with approve_lock:  # 같은 원본의 승인이 겹치지 않게 (real_job 표시도 이 잠금 안에서). 해시도 이 안에서 다시 계산한다
                src, pptx, deck, voice, quote = deck_quote(job_id)
                if not real_run.hash_matches(quote, given):
                    raise ApiError("estimate_changed")
                if manager.is_busy():
                    raise ApiError("busy")
                if len(store.all_ids()) >= settings.max_stored_jobs:
                    raise ApiError("storage_full")
                new_id, day, src_meta = uuid.uuid4().hex, usage.day(), store.meta(src)
                new_dir = store.root / new_id
                usage.reserve(new_id, quote.reserve, settings.real_daily_chars, day, max_starts=jobs_cap(),
                              owner=auth.owner_of(src_meta))  # 예약은 새 작업 id 로. 소유자는 원본의 소유자  # fmt: skip
                try:
                    new_dir.mkdir(mode=0o700)
                    shutil.copyfile(pptx, new_dir / INPUT_NAME)
                    with title_number.LOCK:  # 원본(마이페이지·갤러리에 그대로 보인다)과 구별되게 번호를 붙인다
                        write_json_atomic(new_dir / "job.json", {"display_name": title_number.next_title(store, src_meta.get("display_name", ""), src_meta.get("owner"), exclude=new_id),
                                                                 "created_at": now_iso(), "mode": "real",
                                                                 "real": {"reserved_chars": quote.reserve, "hash8": quote.hash[:8], "source": job_id},
                                                                 **({"owner": src_meta["owner"]} if src_meta.get("owner") else {})})  # fmt: skip
                    write_json_atomic(new_dir / "status.json", initial_status(sha256_file(new_dir / INPUT_NAME)))
                    deck_real.mark_real_job(src, src_meta, new_id)
                    real = {"voice": voice, "max_scenes": settings.real_max_scenes, "max_chars": settings.real_max_chars,
                            "confirm": real_run.confirm_matching(quote.approved)}  # fmt: skip

                    def run(job_dir: Path, on_progress) -> None:  # noqa: ANN001
                        try:
                            deck_real.run_real(manager.run_fn, job_dir, on_progress, settings=deck, real=real)
                        except BaseException:
                            if not deck_real.tts_started(job_dir):
                                usage.release(new_id, day)  # 음성 전에 실패하면 환불하고 원본에서 다시 real 을 시작할 수 있게 푼다
                                with approve_lock:
                                    if store.meta(src).get("real_job") == new_id:
                                        deck_real.mark_real_job(src, store.meta(src), None)
                            raise

                    manager.start(new_id, run)
                except BaseException:
                    usage.release(new_id, day, uncount=True)  # 시작하지 못했다: 되돌린다 (예약, 새 작업 폴더, 원본 표시)
                    safe_rmtree(new_dir, store.root)
                    deck_real.mark_real_job(src, src_meta, None)
                    raise
            return {"job_id": new_id, "state": "running", "mode": "real", "source_job_id": job_id}

        def work() -> dict:
            return start_real_doc(job_id, given)

        is_deck = store.flow(store.job_dir(job_id)) == FLOW_DECK
        res = await run_in_threadpool(work_deck if is_deck else work)
        log.info("%s job %s approved (real)", "deck" if is_deck else "doc", job_id)
        return res

    def can_retry(d: Path, st: dict, meta: dict) -> bool:
        """[다시 시도]로 이어서 만들 수 있는 작업: 멈춘 내가 올린 작업. 관리자가 진짜로 승인했던 작업은 자동 모드가 아니면 다시 승인할 방법이 없어 뺀다."""
        return (st.get("state") == "failed" and bool(st.get("stages")) and store.kind(d) != "example"
                and not (store.mode(d) == "real" and not settings.real_auto_enabled()))  # fmt: skip

    @app.post("/api/jobs/{job_id}/retry", status_code=202)
    async def retry_job(request: Request, job_id: str):
        """[다시 시도]: 멈춘 작업을 같은 작업 폴더에서 이어서 다시 돌린다 (끝난 단계는 파이프라인이 다시 쓴다). 본문 없음.
        자동 진짜 실행 서버는 새로 시작할 때와 같은 확인(키, 하루 한도, 예상, 예약)을 다시 거친다. 슬롯이 없으면 busy."""
        precheck(request, forms=(), busy=False, edit=True)
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > RETRY_BODY_MAX_BYTES:
            raise ApiError("approve_body_too_large")
        got = 0
        async for part in request.stream():
            got += len(part)
            if got > RETRY_BODY_MAX_BYTES:
                raise ApiError("approve_body_too_large")
        return await run_in_threadpool(retry_work, job_id)

    def retry_work(job_id: str) -> dict:
        d = store.job_dir(job_id)
        auto = settings.real_auto_enabled()
        owner = auth.owner_of(store.meta(d)) if gate else None
        with approve_lock:
            st, meta = store.status(d), store.meta(d)
            if not can_retry(d, st, meta) or manager.is_active(job_id) or (st.get("edit") or {}).get("state") == "running":
                raise ApiError("not_retryable")
            if manager.is_busy():
                raise ApiError("busy")
            flow = store.flow(d)
            if auto:  # 새로 시작할 때와 같은 호출 0회 사전 확인 (키, 하루 한도). 문서는 승인에서 횟수를 센다
                try:
                    auto_gate(owner, jobs=flow == FLOW_DECK)
                except ApiError as e:
                    raise public_exceeded(e) if e.code == "estimate_exceeded" else e from None
            snap = {n: (d / n).read_bytes() for n in ("status.json", "job.json") if (d / n).is_file()}
            code = store.failed_code(st)
            fresh = None
            if code == "script_gen_failed":  # 실패했던 장면은 캐시된 같은 응답을 되풀이하지 않게 캐시 읽기를 건너뛴다
                sc = store.failed_scene(d, st)
                fresh = frozenset({sc["scene_index"]}) if sc else None
            prev = meta.get("retry") if isinstance(meta.get("retry"), dict) else {}
            new_meta = {k: v for k, v in meta.items() if k != "real_exceeded"}
            new_meta["retry"] = {"count": int(prev.get("count", 0) or 0) + 1, **({"from": code} if code else {})}

            def restore() -> None:
                for n, raw in snap.items():
                    (d / n).write_bytes(raw)

            def wrapped(work):  # noqa: ANN001, ANN202
                def run(job_dir: Path, on_progress) -> None:  # noqa: ANN001
                    with retry_hint.use_fresh_scenes(fresh):
                        work(job_dir, on_progress)

                return run

            try:
                write_json_atomic(d / "job.json", new_meta)
                if flow == FLOW_DECK:
                    store.reset_deck_for_retry(d)
                    manager.start(job_id, wrapped(auto_deck_work if auto else manager.deck_work()))
                    log.info("job %s retried", job_id)
                    return {"job_id": job_id, "state": "running"}
                kind = doc_flow.reset_for_retry(d)
                if kind == "outline":
                    manager.start(job_id, wrapped(doc_work))
                    log.info("doc job %s retried (outline)", job_id)
                    return {"job_id": job_id, "state": "running"}
                if not auto:
                    doc_flow.precheck_scenes(d)
                    doc_flow.claim_review(d)
                    manager.start(job_id, wrapped(lambda job_dir, on_progress: doc_flow.approve_and_render(
                        job_dir, on_progress=on_progress, run_video=manager.video_fn, settings=mock_settings())))  # fmt: skip
                    log.info("doc job %s retried (render)", job_id)
                    return {"job_id": job_id, "state": "running"}
            except BaseException:
                restore()
                raise
        # 자동 진짜 실행의 문서 작업: 승인과 같은 길(예상, 상한, 예약, 시작). start_real_doc 이 같은 잠금을 잡으므로 잠금 밖에서 부른다
        try:
            res = start_real_doc(job_id, None, fresh)
        except ApiError as e:
            with approve_lock:
                restore()
            raise public_exceeded(e) if e.code == "estimate_exceeded" else e from None
        except BaseException:
            with approve_lock:
                restore()
            raise
        log.info("doc job %s retried (real, auto)", job_id)
        return {"job_id": job_id, "state": res.get("state", "running")}

    # ------------------------------------------------------------ 수강 (퀴즈, 필수 강의, 수강 기록·현황: api/learning.py)
    def quiz_llm() -> object:
        deck, _ = real_run.load_real_settings()  # 키가 없으면 ApiError: learning 이 규칙 문제로 돌아간다
        return real_run.make_quiz_llm(deck)

    def lecture_version(d: Path, n: int) -> str | None:
        return store.lecture_version(d, n, *([doc_flow.LECTURE_DIR] if store.flow(d) == FLOW_DOC else []))

    learning.add_routes(app, store=store, who=who, precheck=precheck, lock=approve_lock,
                        quiz_llm=quiz_llm if settings.quiz_ai_enabled() else None, version_of=lecture_version,
                        gate_on=gate is not None)

    # ------------------------------------------------------------ 사용량·비용 대시보드 (api/usage_report.py, 로그인이 켜진 서버는 관리자만)
    usage_report.add_routes(app, settings=settings, usage=usage, store=store, who=who, gate_on=gate is not None, clock=usage.clock, precheck=precheck)

    # ------------------------------------------------------------ 영어 자막 (api/translate.py): 실제 AI 모드만 Claude, 아니면 가짜 번역 (호출 0회)
    def subtitle_translator():  # noqa: ANN202
        if not settings.real_enabled():
            return translate.mock_translate
        deck, _ = real_run.load_real_settings()  # 키가 없으면 real_not_configured (호출 0회)
        return translate.llm_translator(real_run.make_translate_llm(deck))

    translate.add_routes(app, store=store, precheck=precheck, translator=subtitle_translator,
                         sign=lambda body, request, d: gate.sign_urls(body, who(request), store.meta(d)) if gate else body)

    @app.post("/api/jobs/{job_id}/name")
    async def rename_job(request: Request, job_id: str):
        """영상 제목 저장: JSON {"name": 문자열}. display_name 과 같은 정리(제어문자·경로 제거, 80자) 뒤 job.json 의 display_name 만 바꾼다. 예시 작업은 거절."""
        precheck(request, forms=("application/json",), busy=False, edit=True)
        d = store.job_dir(job_id)
        raw = bytearray()
        async for part in request.stream():  # Content-Length 가 없거나 거짓이어도 읽는 도중에 끊는다
            raw += part
            if len(raw) > NAME_BODY_MAX_BYTES:
                raise ApiError("approve_body_too_large")
        try:
            body = json.loads(bytes(raw))
        except ValueError:
            raise ApiError("bad_name") from None
        name = title_name(body.get("name")) if isinstance(body, dict) and isinstance(body.get("name"), str) else ""
        if not name:
            raise ApiError("bad_name")

        def work() -> dict:
            with approve_lock:  # 다른 job.json 쓰기와 겹치지 않게
                meta = store.meta(d)
                if store.kind(d) == "example":
                    raise ApiError("not_renamable")
                write_json_atomic(d / "job.json", {**meta, "display_name": name})
            return {"job_id": job_id, "name": name}

        return await run_in_threadpool(work)

    @app.post("/api/jobs/{job_id}/cancel", status_code=202)
    async def cancel_job(request: Request, job_id: str):
        """[취소]: 만드는 중인 내 작업을 멈춘다 (돌고 있는 렌더·ffmpeg 를 끄고 failed(cancelled) 로 남긴다). 본문은 없다. 대본 수정 중인 작업은 대상이 아니다."""
        precheck(request, forms=(), busy=False, edit=True)
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > CANCEL_BODY_MAX_BYTES:
            raise ApiError("approve_body_too_large")
        got = 0
        async for part in request.stream():  # Content-Length 가 없거나 거짓이어도 읽는 도중에 끊는다
            got += len(part)
            if got > CANCEL_BODY_MAX_BYTES:
                raise ApiError("approve_body_too_large")
        d = store.job_dir(job_id)
        st = store.status(d)
        if st.get("state") != "running" or (st.get("edit") or {}).get("state") == "running" or not manager.cancel(job_id):
            raise ApiError("not_cancellable")
        log.info("job %s cancel requested", job_id)
        return {"job_id": job_id, "state": "running", "cancelling": True}

    @app.delete("/api/jobs/{job_id}")
    async def delete_job(request: Request, job_id: str):
        """[휴지통]: 내 작업(대기 중, 만드는 중, 목차 확인 대기, 실패, 다 만든 영상)의 작업 폴더를 지운다. 본문은 없다. 만든 사람과 관리자만
        (GET 이 아니라 미들웨어가 can_edit 로 거른다. 남의 작업은 job_not_found. 관리자는 남의 영상도 지운다). 예시, 대본 수정 중인 작업은 not_deletable.
        만드는 중이면 먼저 취소하고 러너가 끝나길 DELETE_STOP_WAIT_SEC 까지 기다린다 (못 멈추면 지우지 않는다).
        공유 캐시(TTS·LLM, 작업 폴더 밖)와 하루 한도 카운터는 건드리지 않는다."""
        precheck(request, forms=(), busy=False, edit=True)
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > DELETE_BODY_MAX_BYTES:
            raise ApiError("approve_body_too_large")
        got = 0
        async for part in request.stream():  # Content-Length 가 없거나 거짓이어도 읽는 도중에 끊는다
            got += len(part)
            if got > DELETE_BODY_MAX_BYTES:
                raise ApiError("approve_body_too_large")
        d = store.job_dir(job_id)  # 형식(32자리 16진수), JOBS_DIR 밖, 심볼릭 링크를 여기서 거른다

        def deletable() -> bool:
            st = store.status(d)
            return (store.kind(d) != KIND_EXAMPLE and st.get("state") in DELETABLE_STATES
                    and (st.get("edit") or {}).get("state") != "running")  # fmt: skip

        def work() -> None:
            if not deletable():
                raise ApiError("not_deletable")
            if manager.is_active(job_id):  # 만드는 중: 멈춘 것을 확인한 뒤에만 지운다 (돌던 러너가 지운 폴더에 다시 쓰지 않게)
                if not manager.cancel(job_id) and manager.is_active(job_id):
                    raise ApiError("not_deletable")  # 취소할 수 없는 실행 (대본·읽는 법 수정)
            if not manager.wait_stopped(job_id, DELETE_STOP_WAIT_SEC):  # 슬롯을 돌려준 뒤 썸네일을 만드는 중이어도 끝나길 기다린다
                raise ApiError("not_deletable")
            trash = store.root / f".deleting-{job_id}"  # JOB_ID_RE 와 맞지 않아 목록·주소에서 바로 사라진다
            with approve_lock:  # 기다리는 사이 다시 시도·승인으로 다시 시작되지 않았는지 이 잠금 안에서 다시 본다
                if not d.is_dir():
                    raise ApiError("job_not_found")  # 같은 작업의 다른 삭제가 먼저 끝났다
                if manager.is_active(job_id) or not deletable():
                    raise ApiError("not_deletable")
                safe_rmtree(trash, store.root)  # 예전에 지우다 남은 것이 있으면 먼저 치운다 (rename 이 실패하지 않게)
                os.rename(d, trash)
            safe_rmtree(trash, store.root)  # root 아래, 심볼릭 링크가 아닌 폴더만

        await run_in_threadpool(work)
        p = who(request)
        log.info("job %s deleted by %s", job_id, p.email if p else "-")
        return {"job_id": job_id, "deleted": True}

    @app.put("/api/jobs/{job_id}/outline")
    async def save_outline(request: Request, job_id: str):
        """확인 화면의 "수정하기" 저장. JSON {base_sha256, title, objectives, sections}. review 대기 중인 흐름 B 작업만, 승인은 하지 않는다."""
        precheck(request, forms=("application/json",), busy=False, edit=True)
        d = store.job_dir(job_id)
        if store.flow(d) != FLOW_DOC:
            raise ApiError("not_in_review")
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > OUTLINE_EDIT_MAX_BYTES:
            raise ApiError("outline_too_large")
        raw = bytearray()
        async for part in request.stream():  # Content-Length 가 없거나 거짓이어도 읽는 도중에 끊는다
            raw += part
            if len(raw) > OUTLINE_EDIT_MAX_BYTES:
                raise ApiError("outline_too_large")
        base, edit = outline_edit.parse_request(bytes(raw))

        def work() -> dict:
            with approve_lock:  # 저장과 승인이 겹치지 않게 (승인은 이 잠금 안에서 review 를 running 으로 바꾼다)
                return outline_edit.save_edit(d, edit, base_sha256=base)

        view = await run_in_threadpool(work)
        log.info("doc job %s outline edited", job_id)
        return view

    @app.put("/api/jobs/{job_id}/outline/minutes")
    async def change_outline_minutes(request: Request, job_id: str):
        """목차 확인 화면의 "N분으로 바꾸기". JSON {base_sha256, minutes}. review 대기 중인 흐름 B 작업의 목차 minutes 만 바꾼다 (job.json 은 그대로)."""
        precheck(request, forms=("application/json",), busy=False, edit=True)
        d = store.job_dir(job_id)
        if store.flow(d) != FLOW_DOC:
            raise ApiError("not_in_review")
        raw = bytearray()
        async for part in request.stream():  # Content-Length 가 없거나 거짓이어도 읽는 도중에 끊는다
            raw += part
            if len(raw) > 1024:
                raise ApiError("bad_minutes")
        base, minutes = outline_edit.parse_minutes_request(bytes(raw))

        def work() -> dict:
            with approve_lock:
                return outline_edit.change_minutes(d, minutes, base_sha256=base)

        view = await run_in_threadpool(work)
        log.info("doc job %s outline minutes changed", job_id)
        return view

    return app


def _text_field(value: object) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ApiError("bad_form")
    return value.strip()


def _doc_meta(fields: dict[str, str]) -> dict:
    topic, audience, minutes = fields["topic"], fields["audience"], fields["minutes"]
    if len(topic) > doc_flow.TOPIC_MAX_LEN or _CONTROL.search(topic):  # 비어 있어도 된다 (문서에서 정한다)
        raise ApiError("bad_topic")
    if len(audience) > doc_flow.AUDIENCE_MAX_LEN or _CONTROL.search(audience):
        raise ApiError("bad_audience")
    if minutes == "":
        n = DEFAULT_MINUTES
    elif re.fullmatch(r"[0-9]{1,2}", minutes) and MIN_MINUTES <= int(minutes) <= MAX_MINUTES:
        n = int(minutes)
    else:
        raise ApiError("bad_minutes")
    return {"topic": topic, "audience": audience, "minutes": n}


app = create_app()

"""로그인(Supabase) 확인과 작업 접근 규칙. AUTH_REQUIRED 가 꺼져 있으면 이 파일은 어디서도 불리지 않는다 (docs/Architecture.md 11-6 "로그인").

- 브라우저가 Supabase 에서 받은 access token(JWT)을 헤더 X-Auth-Token 에 실어 보낸다 (Caddy 비밀번호가 Authorization 을 쓰는 동안 충돌하지 않게).
- 서버는 Supabase JWKS 공개키로만 검증한다 (ES256 만 받는다. HS256 같은 공유 비밀 방식은 거절). service role 키는 어디에도 두지 않는다.
- 허용 이메일(ALLOWED_EMAILS)과 관리자 이메일(ADMIN_EMAILS)은 환경변수로만 읽는다.
- <video>, <track>, <a download> 는 헤더를 못 보내므로 영상·자막·PPT 주소에는 서명(HMAC, 만료)을 붙인다.
"""

import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qsl

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils

from api.uploads import JOB_ID_RE, ApiError

log = logging.getLogger("api.auth")

TOKEN_HEADER = b"x-auth-token"
MAX_TOKEN_BYTES = 8 * 1024
JWKS_TTL_SEC = 600
JWKS_RETRY_SEC = 30  # 모르는 kid 때문에 공개키를 다시 받는 간격 (가짜 토큰으로 바깥 호출을 부추기지 못하게)
JWKS_MAX_BYTES = 64 * 1024
AUDIENCE = "authenticated"
PUBLIC = "public"  # job.json 의 visibility 값(예전에는 owner 값): 로그인한 허용 사용자 누구나 볼 수 있다 (docs/visibility/README.md)
PRIVATE = "private"  # job.json 의 visibility 값: 소유자와 관리자만 (없을 때의 기본)
LINK = "link"  # job.json 의 visibility 값: 주소(#job=…)를 아는 로그인한 허용 사용자가 영상·자막·확인 문제·자기 수강 기록만 (목록에는 안 나온다)
VISIBILITIES = (PRIVATE, LINK, PUBLIC)
PUBLIC_PATHS = ("/api/health", "/api/config")
# scenes/N/image: 화면 배치 편집 화면의 장면 사진 (<img> 라 헤더를 못 보낸다, api/scene_layout.py)
MEDIA_RE = re.compile(r"^/api/jobs/([0-9a-f]{32})/(?:lectures/[0-9]{1,3}/(?:video|preview\.jpg|subtitles\.(?:en\.)?(?:vtt|srt))|scenes/[0-9]{1,3}/image|deck\.pptx|thumb)$")
JOB_PATH_RE = re.compile(r"^/api/jobs/([0-9a-f]{32})(?:/.*)?$")
# 수강 기록·퀴즈 답(api/learning.py): 영상을 볼 수 있는 사람이면 POST 도 된다 (편집 권한이 아니라 보기 권한)
LEARN_POST_RE = re.compile(r"^/api/jobs/[0-9a-f]{32}/lectures/[0-9]{1,3}/(?:watch|quiz/answer)$")
# 링크 공개(visibility: link) 작업을 주소로 받은 사람이 부를 수 있는 GET: 상태, 썸네일, 영상, 재생바 미리보기, 자막(한국어·영어), 수강 화면(설정·문제·내 기록).
# 대본(scenes), 장면 사진, 목차, 원본 자료, 읽는 법, PPT, 번역 요청 결과, 수강 현황은 여기 없으므로 막힌다 (docs/visibility/README.md)
LINK_VIEW_RE = re.compile(r"^/api/jobs/[0-9a-f]{32}(?:/thumb|/lectures/[0-9]{1,3}/(?:video|preview\.jpg|subtitles\.(?:en\.)?(?:vtt|srt)|learn))?$")
REAL_PATH_RE = re.compile(r"^/api/jobs/[0-9a-f]{32}/real-(?:estimate|approve)$")
_SIGNABLE_RE = re.compile(r"^/api/jobs/[0-9a-f]{32}/(?:lectures/[0-9]{1,3}/(?:video|preview\.jpg|subtitles\.(?:en\.)?(?:vtt|srt))|scenes/[0-9]{1,3}/image|deck\.pptx|thumb)$")
Fetch = Callable[[], dict]


@dataclass(frozen=True)
class Principal:
    email: str
    sub: str
    is_admin: bool


def split_emails(raw: str) -> frozenset[str]:
    return frozenset(e.strip().lower() for e in (raw or "").split(",") if e.strip())


_DOMAIN_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+")


def split_domains(raw: str) -> frozenset[str]:
    """ALLOWED_EMAIL_DOMAINS (쉼표 구분, 앞의 @ 는 떼어 낸다). 형식이 틀린 값이 있으면 ValueError (조용히 넓게 열리지 않게 시작을 거절한다)."""
    out = set()
    for part in (raw or "").split(","):
        d = part.strip().lower().removeprefix("@")
        if not d:
            continue
        if not _DOMAIN_RE.fullmatch(d):
            raise ValueError(f"ALLOWED_EMAIL_DOMAINS 의 도메인 형식이 틀렸습니다: {part.strip()!r}")
        out.add(d)
    return frozenset(out)


def _b64(part: str) -> bytes:
    if not re.fullmatch(r"[A-Za-z0-9_-]*", part):
        raise ValueError("base64url")
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


# ---------------------------------------------------------------- JWT (ES256) 와 JWKS


class JwksCache:
    """Supabase 공개키 목록(JWKS). 10분 캐시, 모르는 kid 가 오면 30초에 한 번만 다시 받는다."""

    def __init__(self, fetch: Fetch, clock: Callable[[], float] = time.monotonic) -> None:
        self._fetch, self._clock = fetch, clock
        self._lock = threading.Lock()
        self._keys: dict[str, ec.EllipticCurvePublicKey] = {}
        self._loaded_at: float | None = None
        self._tried_at: float | None = None

    def get(self, kid: str) -> ec.EllipticCurvePublicKey | None:
        with self._lock:
            now = self._clock()
            fresh = self._loaded_at is not None and now - self._loaded_at < JWKS_TTL_SEC
            if kid in self._keys and fresh:
                return self._keys[kid]
            if self._tried_at is None or now - self._tried_at >= JWKS_RETRY_SEC:
                self._tried_at = now
                try:
                    keys = _parse_jwks(self._fetch())
                except Exception as e:  # noqa: BLE001  (공개키를 못 받으면 낡은 캐시로 계속. 메시지는 남기지 않는다)
                    log.warning("jwks fetch failed: %s", type(e).__name__)
                else:
                    self._keys, self._loaded_at = keys, now
            return self._keys.get(kid)


def _parse_jwks(doc: object) -> dict[str, ec.EllipticCurvePublicKey]:
    keys = {}
    for k in (doc.get("keys") if isinstance(doc, dict) else None) or []:
        if not (isinstance(k, dict) and k.get("kty") == "EC" and k.get("crv") == "P-256" and isinstance(k.get("kid"), str)):
            continue  # 지원하지 않는 키(RSA, 공유 비밀 등)는 건너뛴다
        try:
            x, y = int.from_bytes(_b64(k["x"]), "big"), int.from_bytes(_b64(k["y"]), "big")
            keys[k["kid"]] = ec.EllipticCurvePublicNumbers(x, y, ec.SECP256R1()).public_key()
        except (KeyError, ValueError, TypeError):
            continue
    return keys


def fetch_jwks_from(url: str, timeout: float = 5.0) -> dict:
    if not url.startswith(("https://", "http://localhost", "http://127.0.0.1")):
        raise ValueError("jwks url")
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "edu-studio"})  # noqa: S310
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        raw = resp.read(JWKS_MAX_BYTES + 1)
    if len(raw) > JWKS_MAX_BYTES:
        raise ValueError("jwks too large")
    return json.loads(raw)


def verify_jwt(token: str, jwks: JwksCache, *, issuer: str, now: float) -> dict:
    """서명과 클레임을 확인하고 payload 를 돌려준다. 실패하면 ApiError(invalid_token). 알고리즘은 ES256 만 받는다 (none, HS256 거절)."""
    try:
        if len(token) > MAX_TOKEN_BYTES:
            raise ValueError("size")
        head_b64, body_b64, sig_b64 = token.split(".")
        header, payload = json.loads(_b64(head_b64)), json.loads(_b64(body_b64))
        if not isinstance(header, dict) or not isinstance(payload, dict) or header.get("alg") != "ES256":
            raise ValueError("alg")
        kid = header.get("kid")
        sig = _b64(sig_b64)
        key = jwks.get(kid) if isinstance(kid, str) else None
        if key is None or len(sig) != 64:
            raise ValueError("key")
        der = utils.encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big"))
        key.verify(der, f"{head_b64}.{body_b64}".encode("ascii"), ec.ECDSA(hashes.SHA256()))
        exp, nbf = payload.get("exp"), payload.get("nbf")
        if isinstance(exp, bool) or not isinstance(exp, int | float) or exp <= now:
            raise ValueError("exp")
        if nbf is not None and (isinstance(nbf, bool) or not isinstance(nbf, int | float) or nbf > now + 5):
            raise ValueError("nbf")
        aud = payload.get("aud")
        if payload.get("iss") != issuer or not (aud == AUDIENCE or (isinstance(aud, list) and AUDIENCE in aud)):
            raise ValueError("iss/aud")
        if not isinstance(payload.get("sub"), str) or not payload["sub"] or not isinstance(payload.get("email"), str) or payload.get("is_anonymous"):
            raise ValueError("claims")
    except (ValueError, TypeError, InvalidSignature, UnicodeDecodeError):
        raise ApiError("invalid_token") from None
    return payload


def email_verified(payload: dict) -> bool:
    """JWT 의 user_metadata.email_verified 가 True 인가 (Supabase 가 인증 메일 확인 때 적는다). 이 값은 세션을 가진 사용자가 직접 바꿀 수 있으므로
    AUTH_OPEN_SIGNUP=1 은 Supabase 의 Confirm email 이 켜져 있어야 안전하다 (켜져 있으면 인증 전에는 세션 자체가 없다)."""
    meta = payload.get("user_metadata")
    return isinstance(meta, dict) and meta.get("email_verified") is True


# ---------------------------------------------------------------- 서명 주소 (영상, 자막, PPT)


class UrlSigner:
    def __init__(self, secret: bytes, ttl_sec: int, clock: Callable[[], float] = time.time) -> None:
        self._secret, self.ttl, self._clock = secret, ttl_sec, clock

    def _mac(self, path: str, exp: int) -> str:
        return hmac.new(self._secret, f"{path}|{exp}".encode(), hashlib.sha256).hexdigest()

    def sign(self, path: str) -> str:
        exp = int(self._clock()) + self.ttl
        return f"{path}?exp={exp}&sig={self._mac(path, exp)}"

    def valid(self, path: str, query: str) -> bool:
        """쿼리가 정확히 exp 와 sig 두 개이고, 이 경로에 대한 서명이 맞고 만료 전일 때만."""
        q = parse_qsl(query, keep_blank_values=True)
        found = dict(q)
        if len(q) != 2 or set(found) != {"exp", "sig"} or not re.fullmatch(r"[0-9]{1,12}", found["exp"]) or not re.fullmatch(r"[0-9a-f]{64}", found["sig"]):
            return False
        exp = int(found["exp"])
        return exp > self._clock() and hmac.compare_digest(self._mac(path, exp), found["sig"])


# ---------------------------------------------------------------- 접근 규칙


def owner_of(meta: dict) -> str | None:
    """작업의 소유자 이메일. 없거나 public 이면 None."""
    o = meta.get("owner")
    return o.lower() if isinstance(o, str) and "@" in o else None


def is_public(meta: dict) -> bool:
    """전체 공개한 작업: visibility 가 public, 또는 예전 방식으로 owner 를 public 으로 덮어쓴 작업."""
    return meta.get("visibility") == PUBLIC or meta.get("owner") == PUBLIC


def is_link(meta: dict) -> bool:
    """링크 공개한 작업. 전체 공개(예전 방식 owner: public 포함)가 먼저다."""
    return meta.get("visibility") == LINK and not is_public(meta)


def visibility_of(meta: dict) -> str:
    return PUBLIC if is_public(meta) else LINK if is_link(meta) else PRIVATE


def can_view(meta: dict, p: Principal) -> bool:
    """상태, 결과, 영상, 자막: 관리자, 소유자, 전체 공개한 작업, 등록한 예시. (전체 공개한 작업은 check() 에서 GET 전부를 본다)"""
    return p.is_admin or owner_of(meta) == p.email or is_public(meta) or meta.get("kind") == "example"


def can_edit(meta: dict, p: Principal) -> bool:
    """대본, 목차, PPT(대본이 노트에 들어 있다), 승인, 수정: 관리자와 소유자만. 소유자 없는 작업은 관리자만."""
    return p.is_admin or owner_of(meta) == p.email


def scope_of(meta: dict, p: Principal) -> str | None:
    """목록의 한 줄이 이 사용자에게 어떻게 보이는지: mine | public | other(관리자만) | None(안 보임)."""
    if owner_of(meta) == p.email:
        return "mine"
    if is_public(meta) or meta.get("kind") == "example":
        return "public"
    return "other" if p.is_admin else None


class AuthGate:
    def __init__(self, *, supabase_url: str, allowed: frozenset[str], admins: frozenset[str], signer: UrlSigner,
                 jwks: JwksCache, job_meta: Callable[[str], dict | None], clock: Callable[[], float] = time.time, open_signup: bool = False,
                 allowed_domains: frozenset[str] = frozenset()) -> None:  # fmt: skip
        self.issuer = f"{supabase_url.rstrip('/')}/auth/v1"
        self.allowed, self.admins, self.signer, self.jwks, self.job_meta, self.clock = allowed | admins, admins, signer, jwks, job_meta, clock
        self.open_signup, self.allowed_domains = open_signup, allowed_domains

    def principal(self, token: str) -> Principal:
        payload = verify_jwt(token, self.jwks, issuer=self.issuer, now=self.clock())
        email = payload["email"].strip().lower()
        # 허용 목록, 또는 이메일 인증을 마친 계정 중 공개 가입(AUTH_OPEN_SIGNUP)이거나 회사 도메인(ALLOWED_EMAIL_DOMAINS, 정확히 같은 도메인만)
        by_domain = email.rpartition("@")[2] in self.allowed_domains
        if email not in self.allowed and not ((self.open_signup or by_domain) and email_verified(payload)):
            raise ApiError("forbidden")
        return Principal(email=email, sub=payload["sub"], is_admin=email in self.admins)

    def check(self, method: str, path: str, query: str, token: str | None) -> Principal | None:
        """요청을 통과시킬지 정한다. 통과하면 Principal(서명 주소로 들어온 요청은 None), 아니면 ApiError."""
        if method == "OPTIONS" or not path.startswith("/api") or path in PUBLIC_PATHS:
            return None
        if method == "GET" and MEDIA_RE.match(path) and query and self.signer.valid(path, query):
            return None  # 서버가 로그인한 사용자에게 내준 서명 주소 (<video>, <track>, 내려받기)
        if not token:
            raise ApiError("login_required")
        p = self.principal(token)
        m = JOB_PATH_RE.match(path)
        if not m:
            return p  # 업로드(POST /api/jobs, /api/doc-jobs)와 목록(GET /api/jobs)은 허용 사용자 누구나. 목록은 엔드포인트가 거른다
        if REAL_PATH_RE.match(path) and not p.is_admin:
            raise ApiError("forbidden")
        meta = self.job_meta(m.group(1))
        if meta is None:
            return p  # 없는 작업: 엔드포인트가 job_not_found
        # 보기: 상태와 영상·자막. 전체 공개한 작업은 GET 전부(대본, 목차, 읽는 법, PPT, 원본 자료). 그 밖은 편집 권한
        viewing = method == "GET" and (is_public(meta) or path == f"/api/jobs/{m.group(1)}" or MEDIA_RE.match(path) and not path.endswith("/deck.pptx"))
        viewing = viewing or (method == "POST" and bool(LEARN_POST_RE.match(path)))
        allowed = can_view(meta, p) if viewing else can_edit(meta, p)
        # 링크 공개: 주소를 받은 사람은 영상·자막·문제·자기 기록만 (can_view 는 넓히지 않는다: 목록과 장면 사진은 그대로 막힌다)
        allowed = allowed or (is_link(meta) and ((method == "GET" and bool(LINK_VIEW_RE.match(path))) or (method == "POST" and bool(LEARN_POST_RE.match(path)))))
        if not allowed:
            raise ApiError("job_not_found")  # 남의 작업은 있는지도 알려 주지 않는다
        return p

    def sign_urls(self, body: object, p: Principal | None, meta: dict) -> object:
        """응답 안의 영상·자막·PPT 주소(문자열)에 서명을 붙인다. PPT 는 편집 권한이 있거나 전체 공개한 작업일 때만."""
        pptx_ok = p is not None and (can_edit(meta, p) or is_public(meta))

        def walk(v: object) -> object:
            if isinstance(v, str) and _SIGNABLE_RE.match(v):
                return self.signer.sign(v) if pptx_ok or not v.endswith("/deck.pptx") else v
            if isinstance(v, dict):
                return {k: walk(x) for k, x in v.items()}
            if isinstance(v, list):
                return [walk(x) for x in v]
            return v

        return walk(body)


def require_login_in_prod(settings) -> None:  # noqa: ANN001  (settings: ApiSettings)
    """운영 환경(ENV=prod/production)인데 로그인(AUTH_REQUIRED)이 꺼져 있으면 시작을 거절한다.
    mock 모드여도 거절한다: 로그인은 AI 비용이 아니라 올린 파일·작업·대본을 남이 보지 못하게 막는 장치다."""
    if settings.is_prod() and not settings.auth_enabled():
        raise ValueError(
            f"서버 시작을 거절합니다: 운영 환경(ENV={settings.env.strip()})인데 로그인(AUTH_REQUIRED)이 꺼져 있어 "
            "누구나 모든 작업과 대본을 볼 수 있습니다. "
            "고치는 방법: .env 에 AUTH_REQUIRED=1 과 SUPABASE_URL(https), ADMIN_EMAILS 를 넣고 다시 켜세요 "
            '(docs/Install.md 5장 "로그인"). 운영 서버가 아니면 ENV=dev 로 두세요.'
        )


def make_gate(settings, job_meta: Callable[[str], dict | None]) -> AuthGate:  # noqa: ANN001
    """설정에서 AuthGate 를 만든다. 필요한 설정이 빠졌으면 시작을 거절한다 (로그인이 켜졌는데 조용히 열려 있으면 안 된다)."""
    url = (settings.supabase_url or "").strip().rstrip("/")
    allowed, admins = split_emails(settings.allowed_emails), split_emails(settings.admin_emails)
    if not url.startswith(("https://", "http://localhost", "http://127.0.0.1")):
        raise ValueError("AUTH_REQUIRED 에는 SUPABASE_URL(https)이 필요합니다")
    if not admins:
        raise ValueError("AUTH_REQUIRED 에는 ADMIN_EMAILS 가 필요합니다")
    secret = settings.auth_url_secret.get_secret_value().encode() if settings.auth_url_secret else secrets.token_bytes(32)  # 없으면 이 프로세스에서만 유효
    return AuthGate(supabase_url=url, allowed=allowed, admins=admins, signer=UrlSigner(secret, settings.auth_url_ttl_sec),
                    jwks=JwksCache(lambda: fetch_jwks_from(f"{url}/auth/v1/.well-known/jwks.json")), job_meta=job_meta,
                    open_signup=bool(settings.auth_open_signup), allowed_domains=split_domains(getattr(settings, "allowed_email_domains", "")))  # fmt: skip


def job_meta_reader(root: Path) -> Callable[[str], dict | None]:
    """job.json 을 읽는다 (없는 작업이면 None). 심볼릭 링크와 JOBS_DIR 밖은 없는 작업으로 본다."""

    def read(job_id: str) -> dict | None:
        if not JOB_ID_RE.match(job_id):
            return None
        d = root / job_id
        if d.is_symlink() or not d.is_dir():
            return None
        try:
            data = json.loads((d / "job.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    return read

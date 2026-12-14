"""설치 점검: cd server && .venv/bin/python -m api.doctor [--network]

설치형 서버(또는 새 서버)에서 영상 만들기에 필요한 프로그램·글꼴·렌더러·저장 폴더·설정을 한 번에 확인한다 (docs/Install.md).
- 키·토큰 값은 출력하지 않는다. 있는지만 본다.
- 기본은 바깥 접속 0회. --network 를 주면 AI 서비스와 로그인 서버 주소에 접속되는지만 본다 (키를 보내지 않는다).
- 아무것도 고치거나 만들지 않는다 (쓰기 확인용 임시 파일은 바로 지운다).
종료 코드: 문제가 하나라도 있으면 1, 아니면 0.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from core.config import REPO_ROOT, Settings, clean_base_url
from core.proc import child_env

OK, WARN, FAIL = "정상", "주의", "문제"
RENDERER_DIR = REPO_ROOT / "renderer"
MIN_PYTHON = (3, 12)
FREE_WARN_GB, FREE_FAIL_GB = 5.0, 1.0
NET_TIMEOUT_SEC = 5.0


@dataclass(frozen=True)
class Check:
    level: str
    name: str
    detail: str


# ---------------------------------------------------------------- 프로그램


REQUIRED_TOOLS = {  # FFmpeg 는 시스템 것이 아니라 렌더러에 들어 있는 것(npx remotion ffmpeg)을 쓴다: check_renderer 가 본다
    "node": "Remotion 렌더러를 실행합니다",
    "npx": "Remotion 렌더 명령을 부릅니다",
    "pdftoppm": "PDF 쪽을 그림으로 바꿉니다 (poppler-utils)",
    "pdfinfo": "PDF 쪽 수를 셉니다 (poppler-utils)",
}


def check_python(version: tuple[int, int] = sys.version_info[:2]) -> list[Check]:
    v = f"{version[0]}.{version[1]}"
    if tuple(version) < MIN_PYTHON:
        return [Check(FAIL, "Python", f"{v} — {MIN_PYTHON[0]}.{MIN_PYTHON[1]} 이상이 필요해요")]
    return [Check(OK, "Python", v)]


def check_tools(which: Callable[[str], str | None] = shutil.which, slide_images: bool = True) -> list[Check]:
    out = [Check(OK if which(t) else FAIL, t, why if which(t) else f"없어요 — {why}") for t, why in REQUIRED_TOOLS.items()]
    if which("soffice"):
        out.append(Check(OK, "soffice", "LibreOffice 가 있어요 (표·도형 슬라이드 원본 그림)"))
    elif slide_images:
        out.append(Check(WARN, "soffice", "LibreOffice 가 없어요 — 표·도형이 많은 슬라이드를 원본 그림으로 넣지 못하고 건너뛰어요"))
    else:
        out.append(Check(OK, "soffice", "없지만 SLIDE_IMAGES=0 이라 쓰지 않아요"))
    return out


def check_fonts(run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> list[Check]:
    """LibreOffice 가 슬라이드 그림을 그릴 때 쓰는 한글 글꼴 (영상 화면 글꼴 Pretendard 는 렌더러에 들어 있다)."""
    try:
        r = run(["fc-list", ":lang=ko", "family"], capture_output=True, text=True, timeout=20, env=child_env())
    except (OSError, subprocess.TimeoutExpired):
        return [Check(WARN, "한글 글꼴", "fc-list 를 실행하지 못해 확인하지 못했어요 (fontconfig)")]
    families = {line.strip() for line in r.stdout.splitlines() if line.strip()}
    if not families:
        return [Check(WARN, "한글 글꼴", "시스템에 한글 글꼴이 없어요 — 원본 슬라이드 그림의 한글이 깨져요 (fonts-noto-cjk 또는 fonts-nanum)")]
    return [Check(OK, "한글 글꼴", f"{len(families)}종")]


# ---------------------------------------------------------------- 렌더러


def find_browser(renderer_dir: Path = RENDERER_DIR) -> Path | None:
    """`npx remotion browser ensure` 가 받아 두는 Chrome Headless Shell 실행 파일."""
    base = renderer_dir / "node_modules" / ".remotion" / "chrome-headless-shell"
    if not base.is_dir():
        return None
    for p in base.rglob("chrome-headless-shell"):
        if p.is_file():
            return p
    return None


def check_renderer(renderer_dir: Path = RENDERER_DIR, browser_executable: str | None = None,
                   run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> list[Check]:  # fmt: skip
    out = []
    ready = (renderer_dir / "node_modules" / "remotion").exists() and (renderer_dir / "node_modules" / "@remotion" / "cli").exists()
    if ready:
        out.append(Check(OK, "렌더러 패키지", "renderer/node_modules 준비됨"))
        try:  # 장면을 합치고 길이를 재는 FFmpeg 는 렌더러에 들어 있는 것이다 (pipeline/lecture.py)
            r = run(["npx", "remotion", "ffmpeg", "-version"], cwd=renderer_dir, capture_output=True, text=True, timeout=60, env=child_env())
            first = (r.stdout or "").splitlines()[0] if r.returncode == 0 and r.stdout else ""
            out.append(Check(OK, "렌더러 FFmpeg", first[:60]) if first.startswith("ffmpeg") else Check(FAIL, "렌더러 FFmpeg", f"실행되지 않아요 (exit {r.returncode})"))
        except (OSError, subprocess.TimeoutExpired) as e:
            out.append(Check(FAIL, "렌더러 FFmpeg", f"실행되지 않아요 ({type(e).__name__})"))
    else:
        out.append(Check(FAIL, "렌더러 패키지", "renderer/node_modules 가 없어요 — cd renderer && pnpm install --frozen-lockfile"))
    if browser_executable:
        p = Path(browser_executable)
        if p.is_file() and os.access(p, os.X_OK):
            out.append(Check(OK, "렌더용 브라우저", f"설정한 브라우저를 써요 (RENDER_BROWSER_EXECUTABLE={p})"))
        else:
            out.append(Check(FAIL, "렌더용 브라우저", f"RENDER_BROWSER_EXECUTABLE={p} 가 없거나 실행할 수 없어요"))
    elif find_browser(renderer_dir):
        out.append(Check(OK, "렌더용 브라우저", "Chrome Headless Shell 을 미리 받아 두었어요 (인터넷 없이 렌더 가능)"))
    else:
        out.append(Check(WARN, "렌더용 브라우저", "미리 받아 둔 브라우저가 없어요 — 첫 렌더 때 인터넷에서 받아요. 폐쇄망이면 실패하니 "
                                               "cd renderer && npx remotion browser ensure 를 인터넷이 되는 곳에서 먼저 실행하거나, "
                                               "서버에 있는 Chrome 을 RENDER_BROWSER_EXECUTABLE 로 지정하세요"))  # fmt: skip
    return out


# ---------------------------------------------------------------- 저장 폴더


def _existing_ancestor(p: Path) -> Path:
    while not p.exists() and p != p.parent:
        p = p.parent
    return p


def check_dirs(dirs: dict[str, Path], disk_usage: Callable[[Path], tuple] = shutil.disk_usage) -> list[Check]:
    out = []
    for name, d in dirs.items():
        target = d if d.exists() else _existing_ancestor(d)
        try:
            fd, tmp = tempfile.mkstemp(prefix=".doctor-", dir=target)
            os.close(fd)
            os.unlink(tmp)
            note = "쓸 수 있어요" if d.exists() else "아직 없지만 처음 쓸 때 만들어요"
            out.append(Check(OK, name, f"{d} — {note}"))
        except OSError as e:
            out.append(Check(FAIL, name, f"{d} — 쓸 수 없어요 ({type(e).__name__})"))
    seen = set()
    for d in dirs.values():
        base = _existing_ancestor(d)
        try:
            free_gb = disk_usage(base)[2] / 1024**3
        except OSError:
            continue
        key = round(free_gb, 1)
        if key in seen:
            continue
        seen.add(key)
        level = FAIL if free_gb < FREE_FAIL_GB else WARN if free_gb < FREE_WARN_GB else OK
        out.append(Check(level, "남은 디스크", f"{base} 쪽 {free_gb:.1f}GB (영상 한 편 작업 폴더가 수백 MB 까지 커질 수 있어요)"))
    return out


# ---------------------------------------------------------------- 설정 (값은 출력하지 않는다)


def _has(secret) -> bool:  # noqa: ANN001
    return bool(secret is not None and secret.get_secret_value().strip())


def check_settings(api, core: Settings) -> list[Check]:  # noqa: ANN001  (api: ApiSettings)
    from api import auth
    from api.settings import PROD_ENVS

    out = []
    try:
        api.origins()
    except ValueError as e:
        out.append(Check(FAIL, "CORS_ORIGINS", str(e)))
    for env, value, default in (("ANTHROPIC_BASE_URL", core.anthropic_base_url, "https://api.anthropic.com"),
                                ("ELEVENLABS_BASE_URL", core.elevenlabs_base_url, "https://api.elevenlabs.io"),
                                ("OPENROUTER_BASE_URL", core.openrouter_base_url, "https://openrouter.ai/api/v1")):  # fmt: skip
        try:
            url = clean_base_url(value, default)
            if url != default:
                out.append(Check(OK, env, f"기본 주소 대신 {url} 로 보내요"))
        except ValueError as e:
            out.append(Check(FAIL, env, str(e)))

    if api.auth_enabled():
        if not (api.supabase_url or "").strip().startswith("https://"):
            out.append(Check(FAIL, "로그인", "SUPABASE_URL(https)이 없어요"))
        if not auth.split_emails(api.admin_emails):
            out.append(Check(FAIL, "로그인", "ADMIN_EMAILS 가 없어요 (서버가 시작을 거절해요)"))
        try:
            domains = auth.split_domains(api.allowed_email_domains)
        except ValueError as e:
            out.append(Check(FAIL, "ALLOWED_EMAIL_DOMAINS", str(e)))
            domains = frozenset()
        if not _has(api.auth_url_secret):
            out.append(Check(WARN, "AUTH_URL_SECRET", "없어요 — 서버를 다시 켤 때마다 영상·PPT 내려받기 주소가 모두 무효가 돼요"))
        if not (auth.split_emails(api.allowed_emails) or domains or api.auth_open_signup):
            out.append(Check(WARN, "로그인", "ALLOWED_EMAILS·ALLOWED_EMAIL_DOMAINS·AUTH_OPEN_SIGNUP 이 모두 비어 관리자만 들어올 수 있어요"))
        else:
            ways = [w for w, on in (("허용 이메일", auth.split_emails(api.allowed_emails)), ("회사 도메인 " + ", ".join(sorted(domains)), domains),
                                    ("공개 가입", api.auth_open_signup)) if on]  # fmt: skip
            out.append(Check(OK, "로그인", "켜짐 — " + " · ".join(ways)))
    elif api.is_prod():  # api/auth.py require_login_in_prod 와 같은 조건 (mock 이어도)
        out.append(Check(FAIL, "로그인", f"ENV={api.env.strip()} 인데 꺼져 있어요 — 서버가 시작을 거절해요. "
                                       "AUTH_REQUIRED=1 과 SUPABASE_URL, ADMIN_EMAILS 를 넣으세요 (운영 서버가 아니면 ENV=dev)"))  # fmt: skip
    else:
        out.append(Check(WARN, "로그인", "꺼져 있어요 — 누구나 모든 작업을 볼 수 있어요. 사내 설치여도 AUTH_REQUIRED=1 을 권장해요"))
    if (api.env or "").strip().lower() not in {"", "dev"} | PROD_ENVS:  # 빈 값은 dev 로 본다. 오타(prd, live)면 운영 검사가 조용히 꺼진다
        out.append(Check(WARN, "ENV", f"ENV={api.env.strip()[:40]} 은 dev·prod·production 이 아니라 dev 처럼 동작해요 "
                                      "(운영 서버의 로그인 필수 검사가 꺼져 있어요). 운영 서버면 ENV=prod, 아니면 ENV=dev 로 쓰세요"))  # fmt: skip

    if api.web_allow_real or api.web_real_auto:
        missing = [n for n, ok in (("ANTHROPIC_API_KEY", _has(core.anthropic_api_key)), ("ELEVENLABS_API_KEY", _has(core.elevenlabs_api_key)),
                                   ("ELEVENLABS_DEFAULT_VOICE_ID", bool((core.elevenlabs_default_voice_id or "").strip())),
                                   ("WEB_ADMIN_TOKEN", _has(api.web_admin_token))) if not ok]  # fmt: skip
        if missing:
            out.append(Check(FAIL, "실제 AI 실행", "켜져 있지만 빠진 값이 있어요: " + ", ".join(missing)))
        else:
            mode = "자동 실행(WEB_REAL_AUTO)" if api.real_auto_enabled() else "관리자 승인 실행"
            out.append(Check(OK, "실제 AI 실행", f"켜짐 — {mode}. 하루 한도 {api.real_daily_chars or '없음'}자 / {api.real_daily_jobs or '없음'}회"))
    else:
        out.append(Check(OK, "실제 AI 실행", "꺼짐 — 미리보기(mock) 모드: 외부 AI 를 부르지 않고 소리 없는 영상을 만들어요"))
    if core.assist_provider == "auto" and not _has(core.openrouter_api_key):
        out.append(Check(WARN, "AI 도우미", "OPENROUTER_API_KEY 가 없어 도우미 요청은 '설정이 안 됨'으로 거절돼요"))
    if api.api_host not in ("127.0.0.1", "localhost", "::1") and not api.auth_enabled():
        out.append(Check(WARN, "API_HOST", f"{api.api_host} 로 열려 있는데 로그인이 꺼져 있어요 — 앞단 프록시 없이 밖에 열지 마세요"))
    return out


# ---------------------------------------------------------------- 바깥 접속 (--network 일 때만)


def _probe(url: str) -> str:
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "edu-studio-doctor"})
    try:
        with urllib.request.urlopen(req, timeout=NET_TIMEOUT_SEC) as resp:  # noqa: S310
            return f"HTTP {resp.status}"
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code}"  # 401·404 도 서버에 닿은 것이다


def check_network(api, core: Settings, probe: Callable[[str], str] = _probe) -> list[Check]:  # noqa: ANN001
    targets = [("Claude", clean_base_url(core.anthropic_base_url, "https://api.anthropic.com")),
               ("ElevenLabs", clean_base_url(core.elevenlabs_base_url, "https://api.elevenlabs.io"))]  # fmt: skip
    if _has(core.openrouter_api_key):
        targets.append(("OpenRouter", clean_base_url(core.openrouter_base_url, "https://openrouter.ai/api/v1")))
    if api.auth_enabled() and (api.supabase_url or "").strip():
        targets.append(("Supabase 로그인", api.supabase_url.strip().rstrip("/") + "/auth/v1/.well-known/jwks.json"))
    out = []
    for name, url in targets:
        try:
            out.append(Check(OK, f"접속 {name}", f"{url} — {probe(url)}"))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            out.append(Check(FAIL, f"접속 {name}", f"{url} — 닿지 않아요 ({type(e).__name__}). 방화벽·프록시(HTTPS_PROXY)·회사 인증서(SSL_CERT_FILE)를 확인하세요"))
    return out


# ---------------------------------------------------------------- 실행


def run_all(api, core: Settings, *, network: bool = False) -> list[Check]:  # noqa: ANN001
    dirs = {"작업 폴더(JOBS_DIR)": api.resolved_jobs_dir(), "사용량 기록(REAL_STORAGE_DIR)": api.resolved_real_dir(),
            "용어 사전 폴더": api.resolved_glossary_dir(), "캐시 폴더(tmp)": REPO_ROOT / "tmp"}  # fmt: skip
    checks = [*check_python(), *check_tools(slide_images=core.slide_images), *check_fonts(), *check_renderer(browser_executable=core.render_browser_executable), *check_dirs(dirs), *check_settings(api, core)]
    if network:
        checks += check_network(api, core)
    return checks


def report(checks: list[Check]) -> str:
    lines = [f"[{c.level}] {c.name}: {c.detail}" for c in checks]
    fails, warns = sum(c.level == FAIL for c in checks), sum(c.level == WARN for c in checks)
    lines.append("")
    lines.append(f"문제 {fails}개 · 주의 {warns}개" + (" — 문제를 먼저 고쳐 주세요" if fails else " — 영상을 만들 준비가 됐어요"))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    from api.settings import ApiSettings

    ap = argparse.ArgumentParser(description="설치 점검 (키 값은 출력하지 않는다)")
    ap.add_argument("--network", action="store_true", help="AI 서비스·로그인 서버에 접속되는지도 본다 (키는 보내지 않는다)")
    args = ap.parse_args(argv)
    try:
        api, core = ApiSettings(), Settings()
    except Exception as e:  # noqa: BLE001  (설정 형식 오류: 값은 출력하지 않는다)
        print(f"[{FAIL}] 설정: .env 나 환경변수를 읽지 못했어요 ({type(e).__name__}). 숫자 칸에 글자가 들어갔는지 확인하세요")
        return 1
    checks = run_all(api, core, network=args.network)
    print(report(checks))
    return 1 if any(c.level == FAIL for c in checks) else 0


if __name__ == "__main__":
    raise SystemExit(main())

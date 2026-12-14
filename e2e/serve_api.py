"""E2E 테스트 전용 API 실행기 (Playwright webServer 가 띄운다. 직접 실행할 일은 없다).

server/ 코드는 바꾸지 않고, 서버 모듈을 불러오기 전에 아래 두 가지를 한다.
1. 설정 클래스(ApiSettings, Settings, DeckSettings …)가 루트 .env 를 읽지 않게 한다.
   설정은 playwright.config.js 의 webServer env 로만 들어온다 (테스트가 .env 의 진짜 키를 쓰지 않게).
2. mock 모드, 진짜 실행 꺼짐, 로그인 꺼짐, ENV=dev, 키 빈 값, 작업 폴더가 이번 실행의 임시 폴더 안인지 확인한다.
   하나라도 어긋나면 서버를 띄우지 않는다. 오류에는 환경변수 이름만 쓰고 값은 쓰지 않는다.

끝날 때(Playwright 가 SIGTERM 을 보내 uvicorn 이 멈춘 뒤) 이번 실행의 표식(E2E_RUN_ID)을 물려받은 프로세스
(렌더 Chrome·ffmpeg 등)가 남아 있으면 끈다. 표식이 정확히 같고 내 계정의 프로세스만 대상이다.
"""

import os
import signal
import sys
from pathlib import Path

E2E_DIR = Path(__file__).resolve().parent
REPO_ROOT = E2E_DIR.parent
SERVER_DIR = REPO_ROOT / "server"
TMP_PREFIX = "edustudio-e2e-"
RUN_ID_ENV = "E2E_RUN_ID"


def refuse(names: list[str]) -> None:
    print(f"[e2e serve_api] 시작 거절. 확인할 환경변수(이름만): {', '.join(names)}", file=sys.stderr, flush=True)
    sys.exit(2)


def run_tmp() -> Path:
    """이번 실행의 임시 폴더 (E2E_TMP). 이름이 edustudio-e2e- 로 시작하고 저장소 밖의 절대 경로여야 한다."""
    raw = os.environ.get("E2E_TMP", "")
    p = Path(raw)
    if not raw or not p.is_absolute() or not p.name.startswith(TMP_PREFIX) or not p.is_dir() or p.is_symlink():
        refuse(["E2E_TMP"])
    p = p.resolve()
    if p == REPO_ROOT or REPO_ROOT in p.parents:
        refuse(["E2E_TMP"])
    if os.environ.get(RUN_ID_ENV) != p.name:
        refuse([RUN_ID_ENV])
    return p


def disable_env_files() -> None:
    """이미 불러온 모든 BaseSettings 하위 클래스의 env_file 을 끈다 (클래스를 만들 때 정해지므로 하나씩)."""
    from pydantic_settings import BaseSettings

    stack = list(BaseSettings.__subclasses__())
    while stack:
        cls = stack.pop()
        cls.model_config["env_file"] = None
        stack.extend(cls.__subclasses__())


def env_files_left() -> list[str]:
    from pydantic_settings import BaseSettings

    left, stack = [], list(BaseSettings.__subclasses__())
    while stack:
        cls = stack.pop()
        if cls.model_config.get("env_file") is not None:
            left.append(cls.__name__)
        stack.extend(cls.__subclasses__())
    return left


def blank(secret: object) -> bool:
    if secret is None:
        return True
    value = secret.get_secret_value() if hasattr(secret, "get_secret_value") else str(secret)
    return not value.strip()


def inside(path: Path, root: Path) -> bool:
    path = path.resolve()
    return path == root or root in path.parents


def check_settings(tmp: Path) -> tuple[str, int]:
    from api.settings import ApiSettings
    from core.config import Settings

    api, core = ApiSettings(), Settings()
    bad = []
    if core.provider_mode != "mock":
        bad.append("PROVIDER_MODE")
    if api.web_allow_real or api.real_enabled():
        bad.append("WEB_ALLOW_REAL")
    if api.web_real_auto:
        bad.append("WEB_REAL_AUTO")
    if not blank(api.web_admin_token):
        bad.append("WEB_ADMIN_TOKEN")
    if api.auth_enabled():
        bad.append("AUTH_REQUIRED")
    if api.is_prod() or (api.env or "").strip().lower() != "dev":
        bad.append("ENV")
    for name in ("anthropic_api_key", "elevenlabs_api_key", "openrouter_api_key"):
        if not blank(getattr(core, name)):
            bad.append(name.upper())
    if core.assist_provider != "mock":
        bad.append("ASSIST_PROVIDER")
    if not inside(api.resolved_jobs_dir(), tmp):
        bad.append("JOBS_DIR")
    if not inside(api.resolved_real_dir(), tmp):
        bad.append("REAL_STORAGE_DIR")
    if not inside(api.resolved_glossary_dir(), tmp):
        bad.append("GLOSSARY_STORAGE_DIR")
    if api.api_host != "127.0.0.1":
        bad.append("API_HOST")
    if core.slide_images:
        bad.append("SLIDE_IMAGES")
    if api.upload_rate_per_min != 0:
        bad.append("UPLOAD_RATE_PER_MIN")
    if api.edit_rate_per_min != 0:
        bad.append("EDIT_RATE_PER_MIN")
    if bad:
        refuse(bad)
    return api.api_host, api.api_port


def ancestors() -> set[int]:
    """나와 내 조상 프로세스 (정리할 때 빼기 위해)."""
    out, pid = set(), os.getpid()
    while pid > 1 and pid not in out:
        out.add(pid)
        try:
            with open(f"/proc/{pid}/stat", "rb") as f:
                pid = int(f.read().rsplit(b")", 1)[1].split()[1])  # 4번째 칸이 부모 pid (이름에 공백·괄호가 있어도 되게 마지막 ")" 뒤에서 센다)
        except (OSError, ValueError, IndexError):
            break
    return out


def kill_tagged(run_id: str) -> int:
    """내 계정의 프로세스 중 환경변수 E2E_RUN_ID 가 이번 실행 값과 정확히 같은 것만 SIGKILL. 나와 조상은 뺀다. /proc 이 없으면 건너뛴다."""
    if not run_id.startswith(TMP_PREFIX) or not os.path.isdir("/proc"):
        return 0
    needle = f"{RUN_ID_ENV}={run_id}".encode()
    skip, uid, killed = ancestors(), os.getuid(), 0
    for name in os.listdir("/proc"):
        if not name.isdigit() or int(name) in skip:
            continue
        pid = int(name)
        try:
            if os.stat(f"/proc/{pid}").st_uid != uid:
                continue
            with open(f"/proc/{pid}/environ", "rb") as f:
                if needle not in f.read().split(b"\0"):
                    continue
            os.kill(pid, signal.SIGKILL)
            killed += 1
        except (OSError, ProcessLookupError):
            continue
    return killed


def main() -> None:
    tmp = run_tmp()
    sys.path.insert(0, str(SERVER_DIR))
    # 설정 클래스를 정의한 모듈을 먼저 불러와 .env 읽기를 끈 뒤에 api.main 을 불러온다 (api.main 은 불러올 때 설정을 읽는다)
    import api.settings  # noqa: F401
    import core.config  # noqa: F401
    import pipeline.deck_to_video  # noqa: F401  (DeckSettings)

    disable_env_files()
    host, port = check_settings(tmp)

    import uvicorn

    from api.main import app

    left = env_files_left()  # api.main 을 불러오며 새로 생긴 설정 클래스가 있으면 거절 (그 클래스는 이미 .env 를 읽었을 수 있다)
    if left:
        print(f"[e2e serve_api] .env 를 읽는 설정 클래스가 남아 있어요: {', '.join(left)}", file=sys.stderr, flush=True)
        sys.exit(2)

    run_id = os.environ[RUN_ID_ENV]
    try:
        server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, workers=1, access_log=False, log_level="warning",
                                               timeout_graceful_shutdown=5))
        server.run()
    finally:
        n = kill_tagged(run_id)
        if n:
            print(f"[e2e serve_api] 남은 이번 실행 프로세스 {n}개를 껐어요", file=sys.stderr, flush=True)


if __name__ == "__main__":
    main()

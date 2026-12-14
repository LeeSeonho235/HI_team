"""자식 프로세스를 제한 시간 안에 실행한다. 넘기면 그 프로세스가 띄운 자손(npx 아래의 Chrome·ffmpeg 등)까지 죽인다.
자식에게는 비밀 값(API 키·토큰·비밀번호 등)을 뺀 환경변수만 넘긴다 (child_env)."""

import os
import re
import signal
import subprocess
import threading
import time
import uuid
from collections.abc import Mapping

TAG_ENV = "RUN_LIMITED_TAG"

# ---------------------------------------------------------------- 자식에게 넘길 환경변수
# 사용자가 올린 파일을 여는 LibreOffice·pdftoppm·Chrome(Remotion) 등에 키가 가지 않게, 이름으로 걸러 뺀다 (denylist, 대소문자 무시).
# 필요한 것만 고르는 방식(allowlist)은 npx·node·Chrome·LibreOffice 가 설치 환경마다 다른 변수(npm_config_*, 프록시, 인증서,
# 글꼴, 라이브러리 경로)를 써서 빠뜨리면 렌더가 깨지므로 쓰지 않는다. 이름에 걸리지 않는 비밀(예: 비밀번호가 든 프록시 주소)은 넘어간다.
# - KEY·SECRET·TOKEN·PASSW(ORD/D)·PASSPHRASE·CREDENTIAL 이 이름에 들어 있음
# - _PASS·_PWD 로 끝남 (SMTP_PASS, MYSQL_PWD). 앞에 _ 가 있을 때만이라 PWD·OLDPWD(현재·이전 폴더)와 SSH_ASKPASS 는 남는다
# - DSN·WEBHOOK 이 이름에 들어 있음 (SENTRY_DSN, SLACK_WEBHOOK_URL: 주소 자체에 키가 들어 있다)
# - AUTH 로 시작하거나 _AUTH 를 포함 (AUTH_URL_SECRET, SSH_AUTH_SOCK, npm 의 _auth·_authToken).
#   단어 가운데의 AUTH 는 남긴다 (NODE_TLS_REJECT_UNAUTHORIZED: 폐쇄망 설치에서 쓸 수 있다)
_SECRET_NAME = re.compile(r"KEY|SECRET|TOKEN|PASSW|PASSPHRASE|CREDENTIAL|_PASS$|_PWD$|DSN|WEBHOOK|(?:^|_)AUTH", re.IGNORECASE)
# 서비스 설정 묶음은 통째로 뺀다 (BASE_URL 같은 비밀 아닌 값도 외부 프로그램은 쓰지 않는다)
_SECRET_PREFIXES = ("ANTHROPIC_", "ELEVENLABS_", "OPENROUTER_", "SUPABASE_")
_SECRET_NAMES = frozenset({"DATABASE_URL"})  # Postgres 비밀번호가 들어갈 수 있다
#
# 서버 코드의 subprocess.run·Popen 등은 모두 env= 를 넘긴다 (tests/test_proc_env.py 가 코드를 훑어 확인한다).
# 일부러 child_env 를 쓰지 않는 곳 (quality/, scripts/: 서버가 부르지 않는 개발용 도구, 위 확인에서도 뺀다):
# - quality/claude_code.py: claude CLI 는 로그인 값을 환경변수(CLAUDE_CODE_OAUTH_TOKEN 같은 *_TOKEN)로 받을 수 있는데
#   child_env 는 그 값을 빼서 CLI 가 돌지 않는다. 대신 ANTHROPIC_API_KEY 만 뺀다 (있으면 API 과금으로 바뀐다). 사용자 파일은 열지 않는다
# - quality/generate.py: 같은 claude CLI 의 버전만 읽는다 (claude --version)
# - scripts/make_sample_pdf.py: 저장소의 견본 PDF 를 만드는 개발용 스크립트. 스스로 만든 PPTX 만 LibreOffice 로 연다 (사용자 파일 아님)


def is_secret_env(name: str) -> bool:
    upper = name.upper()
    return bool(_SECRET_NAME.search(name)) or upper.startswith(_SECRET_PREFIXES) or upper in _SECRET_NAMES


def child_env(extra: Mapping[str, str] | None = None) -> dict[str, str]:
    """외부 프로그램에 넘길 환경변수: os.environ 에서 비밀 값을 뺀 사본 (+ extra). os.environ 자체는 바꾸지 않는다.
    PATH·HOME·LANG·TMPDIR·글꼴(FONTCONFIG_*)·XDG_*·프록시·인증서 경로처럼 실행에 필요한 값은 그대로 둔다."""
    env = {k: v for k, v in os.environ.items() if not is_secret_env(k)}
    if extra:
        env.update(extra)
    return env


def _kill_tagged(tag: str) -> None:
    """환경변수 표식을 물려받은 프로세스(자손)를 모두 SIGKILL. /proc 이 없으면 건너뛴다."""
    me = os.getpid()
    needle = f"{TAG_ENV}={tag}".encode()
    try:
        pids = [int(n) for n in os.listdir("/proc") if n.isdigit()]
    except OSError:
        return
    for pid in pids:
        if pid == me:
            continue
        try:
            with open(f"/proc/{pid}/environ", "rb") as f:
                if needle not in f.read().split(b"\0"):
                    continue
            os.kill(pid, signal.SIGKILL)
        except OSError:
            continue


def run_limited(cmd: list[str], *, cwd, timeout: float | None) -> subprocess.CompletedProcess:
    """subprocess.run(capture_output, text) 과 같은 결과. timeout(초)이 None 이거나 0 이하면 제한 없음.
    넘으면 자손까지 죽이고 subprocess.TimeoutExpired 를 낸다."""
    limit = timeout if timeout and timeout > 0 else None
    tag = uuid.uuid4().hex
    env = child_env({TAG_ENV: tag})  # 표식은 거른 뒤에 붙인다 (자손 정리에 필요)
    token = bound_token()
    if token is not None:  # 취소할 수 있는 작업 스레드 (api/jobs.py). 아니면 아래 원래 경로
        check_cancelled()
        return _run_cancellable(cmd, cwd, limit, env, tag, token)
    try:
        return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=limit, env=env)
    except subprocess.TimeoutExpired:
        _kill_tagged(tag)
        raise


# ---------------------------------------------------------------- 작업 취소 (api/jobs.py 가 쓴다)
# 작업 스레드가 bind(token) 한 뒤에 부르는 run_limited 는 0.25초마다 취소 표시를 본다. 표시가 서면 자손까지 죽이고 JobCancelled 를 낸다.
# bind 하지 않은 스레드(CLI, 테스트)의 run_limited 는 위의 원래 경로 그대로다.


class JobCancelled(Exception):  # noqa: N818
    code = "cancelled"


_groups: dict[str, bool] = {}  # token -> 취소 표시
_groups_lock = threading.Lock()
_bound = threading.local()
_POLL_SEC = 0.25


def open_group(token: str) -> None:
    with _groups_lock:
        _groups[token] = False


def close_group(token: str) -> None:
    with _groups_lock:
        _groups.pop(token, None)


def cancel_group(token: str) -> bool:
    """취소 표시를 세운다. 열려 있는 그룹이 없으면 False."""
    with _groups_lock:
        if token not in _groups:
            return False
        _groups[token] = True
        return True


def is_cancelled(token: str | None) -> bool:
    if token is None:
        return False
    with _groups_lock:
        return _groups.get(token, False)


def bind(token: str | None) -> None:
    _bound.token = token


def bound_token() -> str | None:
    return getattr(_bound, "token", None)


def check_cancelled() -> None:
    """단계 사이에서 부른다: 이 스레드의 작업이 취소됐으면 JobCancelled."""
    if is_cancelled(bound_token()):
        raise JobCancelled


def _run_cancellable(cmd: list[str], cwd, limit: float | None, env: dict, tag: str, token: str) -> subprocess.CompletedProcess:
    deadline = time.monotonic() + limit if limit else None
    proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)  # noqa: S603
    try:
        while True:
            try:
                out, err = proc.communicate(timeout=_POLL_SEC)
                break
            except subprocess.TimeoutExpired:
                if is_cancelled(token):
                    _kill_tagged(tag)
                    proc.kill()
                    proc.communicate()
                    raise JobCancelled from None
                if deadline is not None and time.monotonic() >= deadline:
                    _kill_tagged(tag)
                    proc.kill()
                    proc.communicate()
                    raise subprocess.TimeoutExpired(cmd, limit) from None
    except BaseException:
        if proc.poll() is None:
            _kill_tagged(tag)
            proc.kill()
        raise
    if is_cancelled(token):
        raise JobCancelled
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)

"""자식 프로세스를 제한 시간 안에 실행한다. 넘기면 그 프로세스가 띄운 자손(npx 아래의 Chrome·ffmpeg 등)까지 죽인다."""

import os
import signal
import subprocess
import threading
import time
import uuid

TAG_ENV = "RUN_LIMITED_TAG"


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
    env = {**os.environ, TAG_ENV: tag}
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

"""자식 프로세스를 제한 시간 안에 실행한다. 넘기면 그 프로세스가 띄운 자손(npx 아래의 Chrome·ffmpeg 등)까지 죽인다."""

import os
import signal
import subprocess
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
    try:
        return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=limit, env=env)
    except subprocess.TimeoutExpired:
        _kill_tagged(tag)
        raise

"""둘러보기 카드 썸네일: 첫 강의 영상의 2초 지점 프레임을 작업 폴더의 thumb.jpg (폭 640)로 저장한다.

영상이 완성되면 JobManager 가 부른다 (대본 수정으로 다시 만든 뒤에도). 실패해도 작업은 성공이다: 이 모듈은 어떤 오류도 작업 쪽으로 보내지 않는다.
ffmpeg 는 렌더러에 들어 있는 것(`npx remotion ffmpeg`)을 쓰고 제한 시간을 둔다. 외부 서비스 호출은 없다.
"""

import logging
import os
from collections.abc import Callable
from pathlib import Path

from core.config import REPO_ROOT
from core.proc import run_limited

log = logging.getLogger("api.thumbnail")

THUMB_NAME = "thumb.jpg"
WIDTH = 640
AT_SEC = 2.0
TIMEOUT_SEC = 30.0
RENDERER_DIR = REPO_ROOT / "renderer"
Runner = Callable[..., object]


def thumb_file(job_dir: Path) -> Path | None:
    """있는 썸네일 파일. 링크이거나 작업 폴더 밖이거나 비어 있으면 없는 것으로 본다."""
    p = Path(job_dir) / THUMB_NAME
    try:
        if p.is_symlink() or not p.is_file() or p.stat().st_size == 0 or p.resolve().parent != Path(job_dir).resolve():
            return None
    except OSError:
        return None
    return p


def extract(video: Path, out: Path, *, runner: Runner = run_limited, timeout: float = TIMEOUT_SEC) -> bool:
    """video 의 2초 지점(영상이 더 짧으면 첫 프레임)을 out(jpg)으로. 성공하면 True. 실패하면 False (out 은 건드리지 않는다)."""
    tmp = out.with_name("thumb.tmp.jpg")
    for at in (AT_SEC, 0.0):
        tmp.unlink(missing_ok=True)
        cmd = ["npx", "remotion", "ffmpeg", "-y", "-ss", str(at), "-i", str(Path(video).resolve()), "-frames:v", "1",
               "-vf", f"scale={WIDTH}:-2", "-q:v", "4", "-update", "1", str(tmp.resolve())]  # fmt: skip
        try:
            runner(cmd, cwd=RENDERER_DIR, timeout=timeout)
        except Exception as e:  # noqa: BLE001  (제한 시간, 취소, ffmpeg 없음: 모두 썸네일만 없다)
            tmp.unlink(missing_ok=True)
            log.info("thumbnail skipped: %s", type(e).__name__)
            return False
        if tmp.is_file() and tmp.stat().st_size > 0:
            os.replace(tmp, out)
            return True
    tmp.unlink(missing_ok=True)
    return False


def make_for_job(job_dir: Path, video: Path, *, runner: Runner = run_limited) -> bool:
    return extract(video, Path(job_dir) / THUMB_NAME, runner=runner)

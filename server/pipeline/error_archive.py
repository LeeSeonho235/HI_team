"""단계 폴더의 실패 기록(errors.json)을 다시 시도해도 남긴다.

다시 시도하면 단계 폴더를 비우고(run_stage) 대본 단계는 시작할 때 errors.json 을 치워서, 앞선 실패의 원인을 볼 수 없었다
(작업 cd4b1d79, 11/27). 이제 errors.json 은 지우지 않고 errors_<n>.json (n = 1부터 다음 빈 번호, 시도 순서)으로 옮기고,
단계 폴더를 비울 때도 errors_<n>.json 만은 남긴다. 기록 내용은 그대로다 (숫자·종류만, 대본 본문 없음).
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

ERRORS_NAME = "errors.json"
ARCHIVE_RE = re.compile(r"errors_(\d+)\.json")


def _archives(stage_dir: Path) -> list[Path]:
    return [p for p in stage_dir.iterdir() if ARCHIVE_RE.fullmatch(p.name) and p.is_file() and not p.is_symlink()]


def archive_errors(stage_dir: Path) -> Path | None:
    """stage_dir/errors.json 을 errors_<n>.json 으로 옮긴다. 없으면 아무것도 안 하고 None."""
    stage_dir = Path(stage_dir)
    cur = stage_dir / ERRORS_NAME
    if not stage_dir.is_dir() or cur.is_symlink() or not cur.is_file():
        return None
    n = 1 + max((int(ARCHIVE_RE.fullmatch(p.name).group(1)) for p in _archives(stage_dir)), default=0)
    dst = stage_dir / f"errors_{n}.json"
    os.replace(cur, dst)
    return dst


def reset_stage_dir(stage_dir: Path) -> None:
    """단계 폴더를 비운다 (shutil.rmtree 와 같다). 실패 기록만 errors_<n>.json 으로 남긴다."""
    stage_dir = Path(stage_dir)
    archive_errors(stage_dir)
    keep = {p.name: p.read_bytes() for p in _archives(stage_dir)}
    shutil.rmtree(stage_dir)
    if keep:
        stage_dir.mkdir(parents=True)
        for name, raw in keep.items():
            (stage_dir / name).write_bytes(raw)

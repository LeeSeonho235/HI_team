"""렌더·합치기 제한 시간: 오래 자는 가짜 명령으로 시간 초과와 자손 정리를 확인한다."""
import os
import subprocess
import time

import pytest

import pipeline.lecture as lecture
import pipeline.scene as scene
from core.proc import run_limited


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:  # 좀비는 죽은 것으로 본다
        return "Z" not in open(f"/proc/{pid}/stat").read().split(") ")[-1][:2]
    except OSError:
        return False


def test_run_limited_kills_grandchild(tmp_path):
    pidfile = tmp_path / "pid"
    cmd = ["sh", "-c", f"sleep 60 & echo $! > {pidfile}; wait"]
    t = time.time()
    with pytest.raises(subprocess.TimeoutExpired):
        run_limited(cmd, cwd=tmp_path, timeout=1)
    assert time.time() - t < 10
    time.sleep(0.3)
    assert not _alive(int(pidfile.read_text()))


def test_run_limited_zero_means_no_limit(tmp_path):
    assert run_limited(["echo", "hi"], cwd=tmp_path, timeout=0).stdout.strip() == "hi"


def test_render_timeout_becomes_render_error(tmp_path, monkeypatch):
    monkeypatch.setenv("RENDER_TIMEOUT_SEC", "1")
    monkeypatch.setattr(scene, "run_limited", lambda cmd, cwd, timeout: run_limited(["sleep", "30"], cwd=tmp_path, timeout=timeout))
    with pytest.raises(scene.RenderError, match="제한 시간"):
        scene.remotion_render(tmp_path / "p.json", tmp_path, tmp_path / "o.mp4")


def test_concat_timeout_becomes_concat_error(tmp_path, monkeypatch):
    monkeypatch.setenv("CONCAT_TIMEOUT_SEC", "1")
    monkeypatch.setattr(lecture, "run_limited", lambda cmd, cwd, timeout: run_limited(["sleep", "30"], cwd=tmp_path, timeout=timeout))
    with pytest.raises(lecture.ConcatError, match="제한 시간"):
        lecture._remotion("ffprobe", ["x"])

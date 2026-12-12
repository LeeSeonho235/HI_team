"""렌더용 브라우저 설정 (RENDER_BROWSER_EXECUTABLE, RENDER_CHROME_MODE). 폐쇄망 설치형에서 서버에 있는 Chrome 을 쓸 때만 켠다.
비우면 Remotion 명령이 예전과 같아야 한다. 실제 렌더 없음 (subprocess.run 을 가로챈다)."""

import subprocess

import pytest

from core.config import Settings
from pipeline import scene


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ("RENDER_BROWSER_EXECUTABLE", "RENDER_CHROME_MODE", "RENDER_CONCURRENCY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(scene, "cpu_limit", lambda: 2)


def _cmd(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(scene.subprocess, "run", lambda cmd, **kw: seen.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    scene.remotion_render(tmp_path / "p.json", tmp_path / "pub", tmp_path / "o.mp4")
    return seen[0]


def test_unset_keeps_the_old_command(monkeypatch, tmp_path):
    cmd = _cmd(monkeypatch, tmp_path)
    assert cmd[:5] == ["npx", "remotion", "render", "src/index.ts", scene.COMPOSITION_ID]
    assert cmd[-1] == "--concurrency=2"
    assert not any(a.startswith(("--browser-executable", "--chrome-mode")) for a in cmd)


def test_set_adds_the_browser_flags(monkeypatch, tmp_path):
    monkeypatch.setenv("RENDER_BROWSER_EXECUTABLE", "/opt/chrome/chrome")
    monkeypatch.setenv("RENDER_CHROME_MODE", "chrome-for-testing")
    cmd = _cmd(monkeypatch, tmp_path)
    assert cmd[-2:] == ["--browser-executable=/opt/chrome/chrome", "--chrome-mode=chrome-for-testing"]


def test_blank_values_are_unset_and_bad_mode_is_refused():
    assert Settings(_env_file=None, render_browser_executable="  ", render_chrome_mode="").render_browser_executable is None
    with pytest.raises(ValueError):
        Settings(_env_file=None, render_chrome_mode="firefox")

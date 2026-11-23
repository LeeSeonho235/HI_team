"""WEB_OUTLINE_AI: 자동 진짜 실행 서버에서만 목차를 Claude 로 만든다. 가짜 LLM 만 쓴다 (실제 호출 없음). 꺼진 서버는 호출 0회에 결과가 예전과 같다."""

import json
from functools import partial
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_api import KEY, FakeRender, wait_state
from test_api_doc import MD, post_doc

from api.jobs import JobManager
from api.main import create_app
from api.settings import ApiSettings
from api.uploads import ApiError
from core.config import Settings
from pipeline.deck_to_video import run_deck_to_video
from pipeline.outline import OutlineOut, PointOut, SectionOut
from pipeline.outline_to_video import run_outline_to_video
from providers.llm.claude import LLMError

TOKEN = "tok-ADMIN-789"


@pytest.fixture(autouse=True)
def env(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 네트워크 호출 시도")

    monkeypatch.setattr("providers.llm.claude._urllib_post", boom)
    monkeypatch.setattr("providers.tts.elevenlabs._urllib_post", boom)
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setenv("ELEVENLABS_API_KEY", "el-SECRET456")
    monkeypatch.setenv("ELEVENLABS_DEFAULT_VOICE_ID", "VOICE-SECRET-ID")


class FakeOutlineLLM:
    """작업 폴더의 sources.json 에서 조각을 골라 근거가 있는 목차를 돌려준다 (호출을 센다). fail 이면 호출 때 LLMError."""

    max_input_chars = 10**9

    def __init__(self, root: Path, fail: bool = False):
        self.root, self.fail, self.calls = root, fail, 0

    def generate_json(self, system, prompt, schema, images=None, timeout=None):
        self.calls += 1
        if self.fail:
            raise LLMError("가짜 호출 실패")
        src = json.loads(next(self.root.glob("*/src/sources.json")).read_text(encoding="utf-8"))
        chunks = [c for s in src["sources"] for c in s["chunks"]][:6]
        pts = [PointOut(text=c["text"].strip().splitlines()[0][:50] or "내용", sources=[c["id"]]) for c in chunks]
        return OutlineOut(title="AI 목차", audience="입문자", objectives=["AI 가 만든 목표를 말할 수 있다"],
                          sections=[SectionOut(title="AI 섹션 1", points=pts[:3]), SectionOut(title="AI 섹션 2", points=pts[3:6])])  # fmt: skip


def build(tmp_path, *, outline_ai=True, auto=True, factory=None, **kw):
    kw.setdefault("jobs_dir", tmp_path / "jobs")
    kw.setdefault("real_storage_dir", tmp_path / "real")
    kw.setdefault("upload_rate_per_min", 0)
    settings = ApiSettings(_env_file=None, web_allow_real=True, web_admin_token=TOKEN, web_real_auto=auto, web_outline_ai=outline_ai, **kw)
    render = FakeRender()
    manager = JobManager(settings, run_fn=partial(run_deck_to_video, render=render, probe=render.probe, concat=render.concat),
                         video_fn=partial(run_outline_to_video, render=render, probe=render.probe, concat=render.concat))  # fmt: skip
    return create_app(settings, manager=manager, outline_llm_factory=factory), manager, settings


def outline_job(c, manager):
    job_id = post_doc(c).json()["job_id"]
    body = wait_state(c, job_id, {"review", "failed"})
    assert manager.wait_idle()
    return job_id, body


def llm_mode(settings, job_id):
    return json.loads((settings.resolved_jobs_dir() / job_id / "outline" / "outline.json").read_text(encoding="utf-8"))["llm"]["mode"]


def test_on_in_auto_mode_makes_the_outline_with_the_llm(tmp_path):
    llm = FakeOutlineLLM(tmp_path / "jobs")
    app, manager, settings = build(tmp_path, factory=lambda: (llm, "claude-haiku-5-5"))
    with TestClient(app) as c:
        job_id, body = outline_job(c, manager)
        assert body["state"] == "review" and llm.calls >= 1 and llm_mode(settings, job_id) == "real"
        view = c.get(f"/api/jobs/{job_id}/outline").json()
        assert view["title"] == "AI 목차" and view["sections"][0]["title"] == "AI 섹션 1"
        assert all(n["code"] != "outline_ai_fallback" for n in view["notices"])


def test_off_by_default_calls_nothing_and_keeps_the_rule_outline(tmp_path):
    calls = []
    app, manager, settings = build(tmp_path, outline_ai=False, factory=lambda: calls.append(1) or (FakeOutlineLLM(tmp_path), "m"))
    ref_app, ref_manager, ref_settings = build(tmp_path / "ref", outline_ai=False, auto=False)  # 자동 모드도 꺼진 서버
    with TestClient(app) as c, TestClient(ref_app) as rc:
        job_id, _ = outline_job(c, manager)
        ref_id, _ = outline_job(rc, ref_manager)
        assert calls == [] and llm_mode(settings, job_id) == "mock"
        a, b = c.get(f"/api/jobs/{job_id}/outline").json(), rc.get(f"/api/jobs/{ref_id}/outline").json()
        assert a == b  # 목차 결과가 같다
        assert (settings.resolved_jobs_dir() / job_id / "outline" / "outline.md").read_bytes() == (ref_settings.resolved_jobs_dir() / ref_id / "outline" / "outline.md").read_bytes()
        assert "outline_ai_fallback" not in json.loads((settings.resolved_jobs_dir() / job_id / "job.json").read_text(encoding="utf-8"))


def test_switch_without_auto_mode_does_nothing(tmp_path):
    calls = []
    app, manager, settings = build(tmp_path, auto=False, factory=lambda: calls.append(1) or (FakeOutlineLLM(tmp_path), "m"))
    assert settings.outline_ai_enabled() is False
    with TestClient(app) as c:
        job_id, body = outline_job(c, manager)
        assert calls == [] and llm_mode(settings, job_id) == "mock"


def test_missing_key_falls_back_and_tells_the_user(tmp_path):
    def no_key():
        raise ApiError("real_not_configured")

    app, manager, settings = build(tmp_path, factory=no_key)
    with TestClient(app) as c:
        job_id, body = outline_job(c, manager)
        assert body["state"] == "review" and llm_mode(settings, job_id) == "mock"
        assert {"code": "outline_ai_fallback", "files": []} in c.get(f"/api/jobs/{job_id}/outline").json()["notices"]  # 규칙 목차로 대신했다고 화면에 알린다
        assert json.loads((settings.resolved_jobs_dir() / job_id / "job.json").read_text(encoding="utf-8"))["outline_ai_fallback"] is True


def test_call_failure_falls_back_to_rules_and_tells_the_user(tmp_path):
    llm = FakeOutlineLLM(tmp_path / "jobs", fail=True)
    app, manager, settings = build(tmp_path, factory=lambda: (llm, "claude-haiku-5-5"))
    with TestClient(app) as c:
        job_id, body = outline_job(c, manager)
        assert body["state"] == "review" and llm.calls >= 1  # 작업은 실패하지 않는다
        assert llm_mode(settings, job_id) == "mock" and not (settings.resolved_jobs_dir() / job_id / "outline" / "errors.json").exists()
        view = c.get(f"/api/jobs/{job_id}/outline").json()
        assert {"code": "outline_ai_fallback", "files": []} in view["notices"]
        assert c.post(f"/api/jobs/{job_id}/approve").status_code == 202  # 규칙 목차로 계속 만들 수 있다


def test_input_over_the_limit_is_not_sent(tmp_path, monkeypatch):
    monkeypatch.setattr("pipeline.outline.get_settings", lambda: Settings(llm_outline_max_input_chars=200))
    llm = FakeOutlineLLM(tmp_path / "jobs")
    app, manager, settings = build(tmp_path, factory=lambda: (llm, "claude-haiku-5-5"))
    with TestClient(app) as c:
        job_id, body = outline_job(c, manager)
        assert body["state"] == "review" and llm.calls == 0  # 호출하지 않았다
        assert llm_mode(settings, job_id) == "mock"
        assert {"code": "outline_ai_fallback", "files": []} in c.get(f"/api/jobs/{job_id}/outline").json()["notices"]


def test_setting_defaults_to_off():
    s = ApiSettings(_env_file=None)
    assert s.web_outline_ai is False and s.outline_ai_enabled() is False
    assert ApiSettings(_env_file=None, web_outline_ai=True).outline_ai_enabled() is False  # 자동 모드가 꺼져 있으면 켜도 안 쓴다

"""문서 목차·제목은 실제 AI 모드(WEB_ALLOW_REAL + 관리자 토큰)에서 WEB_OUTLINE_AI 와 상관없이 항상 Claude 로 만든다 (WEB_OUTLINE_AI=0 만 끈다).
가짜 LLM 만 쓴다 (실제 호출 없음). 실패하면 2회 더 시도하고 그래도 안 되면 규칙 목차로 대신하지 않고 작업을 오류(outline_failed)로 처리한다. mock 환경은 규칙 목차 그대로."""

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
import api.doc_flow as doc_flow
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
    monkeypatch.setattr(doc_flow, "OUTLINE_RETRY_WAIT_SEC", 0)  # 다시 시도 사이의 쉬는 시간은 시험에서 뺀다


class FakeOutlineLLM:
    """작업 폴더의 sources.json 에서 조각을 골라 근거가 있는 목차를 돌려준다 (호출을 센다). fail 이면 호출 때 LLMError."""

    max_input_chars = 10**9

    def __init__(self, root: Path, fail: bool = False, fail_first: int = 0, title: str = "AI 목차"):
        self.root, self.fail, self.fail_first, self.title, self.calls, self.prompts = root, fail, fail_first, title, 0, []

    def generate_json(self, system, prompt, schema, images=None, timeout=None):
        self.calls += 1
        self.prompts.append(prompt)
        if self.fail or self.calls <= self.fail_first:
            raise LLMError("가짜 호출 실패")
        src = json.loads(next(self.root.glob("*/src/sources.json")).read_text(encoding="utf-8"))
        chunks = [c for s in src["sources"] for c in s["chunks"]][:6]
        pts = [PointOut(text=c["text"].strip().splitlines()[0][:50] or "내용", sources=[c["id"]]) for c in chunks]
        return OutlineOut(title=self.title, audience="입문자", objectives=["AI 가 만든 목표를 말할 수 있다"],
                          sections=[SectionOut(title="AI 섹션 1", points=pts[:3]), SectionOut(title="AI 섹션 2", points=pts[3:6])])  # fmt: skip


def build(tmp_path, *, outline_ai=None, auto=False, real=True, factory=None, **kw):
    kw.setdefault("jobs_dir", tmp_path / "jobs")
    kw.setdefault("real_storage_dir", tmp_path / "real")
    kw.setdefault("upload_rate_per_min", 0)
    settings = ApiSettings(_env_file=None, web_allow_real=real, web_admin_token=TOKEN if real else None, web_real_auto=auto, web_outline_ai=outline_ai, **kw)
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


def test_always_uses_claude_in_real_mode_even_without_the_switch_or_auto_mode(tmp_path):
    llm = FakeOutlineLLM(tmp_path / "jobs")
    app, manager, settings = build(tmp_path, outline_ai=None, auto=False, factory=lambda: (llm, "claude-haiku-5-5"))  # WEB_OUTLINE_AI 도 WEB_REAL_AUTO 도 없다
    assert settings.outline_ai_enabled() is True
    with TestClient(app) as c:
        job_id, body = outline_job(c, manager)
        assert body["state"] == "review" and llm.calls >= 1 and llm_mode(settings, job_id) == "real"
        view = c.get(f"/api/jobs/{job_id}/outline").json()
        assert view["title"] == "AI 목차" and view["sections"][0]["title"] == "AI 섹션 1"
        assert all(n["code"] != "outline_ai_fallback" for n in view["notices"])


def test_switch_zero_turns_it_off_and_keeps_the_rule_outline(tmp_path):
    calls = []
    app, manager, settings = build(tmp_path, outline_ai=False, factory=lambda: calls.append(1) or (FakeOutlineLLM(tmp_path), "m"))
    ref_app, ref_manager, ref_settings = build(tmp_path / "ref", real=False)  # 실제 AI 모드가 아닌 개발·테스트 서버
    assert settings.outline_ai_enabled() is False and ref_settings.outline_ai_enabled() is False
    with TestClient(app) as c, TestClient(ref_app) as rc:
        job_id, _ = outline_job(c, manager)
        ref_id, _ = outline_job(rc, ref_manager)
        assert calls == [] and llm_mode(settings, job_id) == "mock"
        assert c.get(f"/api/jobs/{job_id}/outline").json() == rc.get(f"/api/jobs/{ref_id}/outline").json()  # 목차 결과가 같다
        assert "outline_ai_fallback" not in json.loads((settings.resolved_jobs_dir() / job_id / "job.json").read_text(encoding="utf-8"))


def test_mock_environment_uses_rule_outline_without_calls(tmp_path):
    calls = []
    app, manager, settings = build(tmp_path, real=False, factory=lambda: calls.append(1) or (FakeOutlineLLM(tmp_path), "m"))
    assert settings.outline_ai_enabled() is False
    with TestClient(app) as c:
        job_id, body = outline_job(c, manager)
        assert body["state"] == "review" and calls == [] and llm_mode(settings, job_id) == "mock"


def test_missing_key_falls_back_and_tells_the_user(tmp_path):
    def no_key():
        raise ApiError("real_not_configured")

    app, manager, settings = build(tmp_path, factory=no_key)
    with TestClient(app) as c:
        job_id, body = outline_job(c, manager)
        assert body["state"] == "review" and llm_mode(settings, job_id) == "mock"
        assert {"code": "outline_ai_fallback", "files": []} in c.get(f"/api/jobs/{job_id}/outline").json()["notices"]  # 규칙 목차로 대신했다고 화면에 알린다
        assert json.loads((settings.resolved_jobs_dir() / job_id / "job.json").read_text(encoding="utf-8"))["outline_ai_fallback"] is True


def test_call_failure_is_retried_twice_then_the_job_fails_without_rule_outline(tmp_path):
    llm = FakeOutlineLLM(tmp_path / "jobs", fail=True)
    app, manager, settings = build(tmp_path, factory=lambda: (llm, "claude-haiku-5-5"))
    with TestClient(app) as c:
        job_id, body = outline_job(c, manager)
        assert llm.calls == 3  # 처음 1회 + 다시 시도 2회
        assert body["state"] == "failed" and body["stages"]["outline"]["error"] == "outline_failed"
        assert not (settings.resolved_jobs_dir() / job_id / "outline" / "outline.json").exists()  # 규칙 목차로 조용히 대신하지 않는다
        assert c.get(f"/api/jobs/{job_id}/outline").status_code != 200


def test_a_flaky_call_succeeds_on_retry(tmp_path):
    llm = FakeOutlineLLM(tmp_path / "jobs", fail_first=2)
    app, manager, settings = build(tmp_path, factory=lambda: (llm, "claude-haiku-5-5"))
    with TestClient(app) as c:
        job_id, body = outline_job(c, manager)
        assert llm.calls >= 3 and body["state"] == "review" and llm_mode(settings, job_id) == "real"  # 앞 2번 실패, 3번째 시도에서 성공
        assert all(n["code"] != "outline_ai_fallback" for n in c.get(f"/api/jobs/{job_id}/outline").json()["notices"])


def test_input_over_the_limit_is_an_error_not_a_rule_outline(tmp_path, monkeypatch):
    monkeypatch.setattr("pipeline.outline.get_settings", lambda: Settings(llm_outline_max_input_chars=200))
    llm = FakeOutlineLLM(tmp_path / "jobs")
    app, manager, settings = build(tmp_path, factory=lambda: (llm, "claude-haiku-5-5"))
    with TestClient(app) as c:
        job_id, body = outline_job(c, manager)
        assert llm.calls == 0  # 호출하지 않았다
        assert body["state"] == "failed" and body["stages"]["outline"]["error"] == "outline_failed"


def test_title_is_recommended_by_claude_when_topic_is_blank(tmp_path):
    long_title = "이 영상을 만든 프로그램의 제한, 기업에서는 이렇게 풀린다"
    llm = FakeOutlineLLM(tmp_path / "jobs", title=long_title)
    app, manager, settings = build(tmp_path, factory=lambda: (llm, "claude-haiku-5-5"))
    with TestClient(app) as c:
        job_id = post_doc(c, topic="").json()["job_id"]
        body = wait_state(c, job_id, {"review", "failed"})
        assert manager.wait_idle() and body["state"] == "review"
        job = json.loads((settings.resolved_jobs_dir() / job_id / "job.json").read_text(encoding="utf-8"))
        outline = json.loads((settings.resolved_jobs_dir() / job_id / "outline" / "outline.json").read_text(encoding="utf-8"))
        assert job["topic_auto"] is True and job["display_name"] == outline["title"]
        assert 0 < len(outline["title"]) <= 20 and long_title.startswith(outline["title"])  # 20자 보조 상한 (안전장치)
        assert "스스로 정하세요" in llm.prompts[0]  # 자료에서 뽑은 임시 주제를 주제로 보여 주지 않는다


def test_user_topic_is_kept_as_is(tmp_path):
    llm = FakeOutlineLLM(tmp_path / "jobs")
    app, manager, settings = build(tmp_path, factory=lambda: (llm, "claude-haiku-5-5"))
    with TestClient(app) as c:
        topic = "내가 직접 쓴 아주 긴 주제 문장입니다 스물 글자를 넘습니다"
        job_id = post_doc(c, topic=topic).json()["job_id"]
        wait_state(c, job_id, {"review", "failed"})
        assert manager.wait_idle()
        job = json.loads((settings.resolved_jobs_dir() / job_id / "job.json").read_text(encoding="utf-8"))
        assert job["topic"] == topic and "topic_auto" not in job and job["display_name"] == topic  # 사용자가 쓴 값은 그대로
        assert f"주제: {topic}" in llm.prompts[0]


def test_setting_defaults_and_blank_env_value(monkeypatch):
    monkeypatch.delenv("WEB_OUTLINE_AI", raising=False)  # conftest 가 기본으로 0 을 넣어 둔다
    s = ApiSettings(_env_file=None)
    assert s.web_outline_ai is None and s.outline_ai_enabled() is False  # 실제 AI 모드가 아니면 꺼져 있다
    real = ApiSettings(_env_file=None, web_allow_real=True, web_admin_token=TOKEN)
    assert real.outline_ai_enabled() is True and ApiSettings(_env_file=None, web_allow_real=True, web_admin_token=TOKEN, web_outline_ai=False).outline_ai_enabled() is False
    assert ApiSettings(_env_file=None, web_outline_ai=True).outline_ai_enabled() is False  # 켜도 실제 AI 모드가 아니면 쓰지 않는다


def test_blank_web_outline_ai_in_env_is_accepted(monkeypatch):
    monkeypatch.setenv("WEB_OUTLINE_AI", "")
    assert ApiSettings(_env_file=None).web_outline_ai is None

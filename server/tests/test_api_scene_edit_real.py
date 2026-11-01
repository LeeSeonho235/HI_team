"""웹 대본 수정, 진짜 음성 영상 (WEB_REAL_AUTO 가 켜진 서버만): 가짜 http 를 꽂은 ElevenLabsTTS 와 가짜 렌더러만 쓴다. 실제 API 호출 없음.

진짜 영상은 mock 으로 끝까지 만든 작업(자동 모드 꺼진 서버)의 결과 표시를 real 로 바꾸고 씬 음성을 캐시에 미리 넣어 만든다.
같은 폴더를 자동 모드가 켜진 서버(새 앱)로 다시 연다.
"""

import json
import threading
import time
from functools import partial
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pptx import Presentation
from test_api import GOOD, KEY, upload, wait_state
from test_api_doc import MD
from test_api_scene_edit import OLD, SCENE, Env, EditRender, _NoSubprocess
from test_api_scene_edit import build as build_mock
from test_api_scene_edit_doc import SCENE as DOC_SCENE
from test_api_scene_edit_doc import DocEnv, approved, build_doc
from test_edit_scene_real import FakeHttp, make_tts, prime_cache, speech_of

from api import real_run
from api.jobs import JobManager
from api.main import create_app
from api.settings import ApiSettings
from pipeline.edit_scene import apply_scene_edit
from pipeline.scene import RenderError
from pipeline.scenes_to_pptx import notes_text
from providers.tts.elevenlabs import TTSLimitError

pytestmark = pytest.mark.skipif(not GOOD.exists() or not MD.exists(), reason="samples/ missing")

TOKEN = "tok-ADMIN-789"
VOICE = "VOICE-SECRET-ID"
EL_KEY = "el-SECRET456"
SECRETS = (KEY, EL_KEY, TOKEN, VOICE)


@pytest.fixture(autouse=True)
def no_real_calls(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 네트워크 호출 시도")

    monkeypatch.setattr("providers.llm.claude._urllib_post", boom)
    monkeypatch.setattr("providers.tts.elevenlabs._urllib_post", boom)
    monkeypatch.setattr("pipeline.scene.subprocess", _NoSubprocess())  # 진짜 렌더가 뜨면 테스트가 실패한다
    monkeypatch.setattr("providers.tts.elevenlabs.DEFAULT_CACHE_DIR", tmp_path / "tts_cache")
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setenv("ELEVENLABS_API_KEY", EL_KEY)
    monkeypatch.setenv("ELEVENLABS_DEFAULT_VOICE_ID", VOICE)


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data), encoding="utf-8")


def make_real(job_dir: Path, tmp_path: Path, flow: str) -> None:
    """끝난 mock 작업을 진짜 음성으로 만든 결과처럼 바꾼다: 결과 표시와 보이스, 씬 음성 캐시."""
    video = job_dir / "video" if flow == "doc" else job_dir
    result = video / ("video_result.json" if flow == "doc" else "deck_result.json")
    data = read(result)
    write(result, {**data, "models": {**data["models"], "tts": "real", "voice_id": VOICE}})
    write(job_dir / "job.json", {**read(job_dir / "job.json"), "mode": "real"})
    scenes = read(video / ("2_script" if flow == "doc" else "3_script") / "scenes.json")["scenes"]
    prime_cache(make_tts(tmp_path, FakeHttp()), scenes, VOICE)


def build_real(tmp_path, http, *, edit_render=None, edit_fn=None, **kw):
    """자동 모드가 켜진 서버. 수정에 쓰는 TTS 는 가짜 http 를 꽂은 ElevenLabsTTS."""
    kw.setdefault("jobs_dir", tmp_path / "jobs")
    kw.setdefault("upload_rate_per_min", 0)
    kw.setdefault("real_storage_dir", tmp_path / "real")
    kw.setdefault("web_allow_real", True)
    kw.setdefault("web_admin_token", TOKEN)
    kw.setdefault("web_real_auto", True)
    settings = ApiSettings(_env_file=None, **kw)
    edit_render = edit_render or EditRender()
    edit_fn = edit_fn or partial(apply_scene_edit, render=edit_render, probe=edit_render.probe, concat=edit_render.concat)
    manager = JobManager(settings, edit_fn=edit_fn, tts_fn=lambda deck: make_tts(tmp_path, http))
    return create_app(settings, manager=manager), manager, settings, edit_render


def usage_of(settings) -> real_run.Usage:
    return real_run.Usage(settings.resolved_real_dir())


def mock_deck_job(tmp_path) -> str:
    app, manager, settings, render = build_mock(tmp_path)
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, ("done",))
        assert manager.wait_idle()
    return job_id


def mock_doc_job(tmp_path) -> str:
    app, manager, settings, render = build_doc(tmp_path)
    with TestClient(app) as c:
        env = approved(c, manager, settings, render)
        assert manager.wait_idle()
    return env.job_id


@pytest.fixture(params=["deck", "doc"])
def flow(request):
    return request.param


class Real:
    """진짜 음성 영상 하나와 자동 모드가 켜진 서버."""

    def __init__(self, tmp_path, flow, **kw):
        self.flow, self.tmp = flow, tmp_path
        self.http = FakeHttp()
        job_id = mock_deck_job(tmp_path) if flow == "deck" else mock_doc_job(tmp_path)
        make_real(tmp_path / "jobs" / job_id, tmp_path, flow)
        self.app, self.manager, self.settings, self.render = build_real(tmp_path, self.http, **kw)
        self.job_id, self.scene = job_id, SCENE if flow == "deck" else DOC_SCENE
        self.dir = self.settings.resolved_jobs_dir() / job_id
        self.out = self.dir / "video" if flow == "doc" else self.dir
        self.c = None

    def open(self):
        self.c = TestClient(self.app)
        self.c.__enter__()
        return self

    def close(self):
        assert self.manager.wait_idle()
        self.c.__exit__(None, None, None)

    def scenes(self):
        return self.c.get(f"/api/jobs/{self.job_id}/scenes").json()

    def url(self, action, n=None):
        return f"/api/jobs/{self.job_id}/scenes/{n or self.scene}/{action}"

    def post(self, action, script, n=None, **kw):
        return self.c.post(self.url(action, n), json={"script": script}, **kw)

    def new_script(self):
        script = self.scenes()["scenes"][self.scene - 1]["script"]
        return script.replace(OLD, "잠시 쉬었다가 다음 내용으로 넘어갈게요.") if self.flow == "deck" else script + " 새고침검증문장이에요."

    def wait_edit(self, timeout=30):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            body = self.c.get(f"/api/jobs/{self.job_id}").json()
            if (body.get("edit") or {}).get("state") in ("done", "failed") and body["state"] in ("done", "failed"):
                return body
            time.sleep(0.02)
        raise AssertionError(f"timeout: {body}")

    def files(self) -> dict[str, bytes]:
        return {str(p.relative_to(self.dir)): p.read_bytes() for p in sorted(self.dir.rglob("*")) if p.is_file() and not p.is_symlink()}

    def reserved(self) -> int:
        return usage_of(self.settings).used()


@pytest.fixture
def real(tmp_path, flow):
    r = Real(tmp_path, flow).open()
    yield r
    r.close()


# ---------------------------------------------------------------- 켜진 서버에서만

def test_view_and_check_describe_the_real_edit_without_calling(real):
    body = real.scenes()
    assert body["editable"] is True and body["reason"] is None and body["real"] is True
    assert body["limits"]["real_edit_max_chars"] == 600 and body["limits"]["real_edit_max_count"] == 5
    script = real.new_script()
    before = real.files()
    r = real.post("check", script)
    assert r.status_code == 200
    tts = r.json()["tts"]
    assert tts == {"mode": "real", "new_chars": len(speech_of(script)), "exceeded": []}
    assert real.http.texts == [] and real.files() == before and real.reserved() == 0  # 호출 0회, 저장 없음, 예약 없음
    assert "daily" not in json.dumps(r.json())  # 하루 사용량 숫자는 나가지 않는다


def test_real_edit_regenerates_only_the_edited_scene_and_reserves_exactly_those_chars(real):
    script = real.new_script()
    r = real.post("edit", script)
    assert r.status_code == 202 and r.json()["state"] == "running"
    body = real.wait_edit()
    assert body["state"] == "done" and body["edit"] == {"state": "done", "scene": real.scene, "error": None}
    assert real.http.texts == [speech_of(script)]  # 고친 씬 하나만 ElevenLabs 로 보냈다
    assert real.reserved() == len(speech_of(script))  # 예약 = 새 글자 수 (1.0배)
    res = read(real.out / ("video_result.json" if real.flow == "doc" else "deck_result.json"))
    assert res["models"]["tts"] == "real" and res["edits"]["edited_scenes"] == [real.scene]
    entry = read(real.out / "edits/history.json")["edits"][-1]
    assert entry["tts_mode"] == "real" and entry["speech_chars_new"] == len(speech_of(script)) and entry["state"] == "done"
    assert real.scenes()["scenes"][real.scene - 1]["script"] == script
    keys = [k for k in read(next((real.settings.resolved_real_dir()).glob("usage-*.json")))["jobs"]]
    assert len(keys) == 1 and keys[0].startswith(f"{real.job_id}:edit:")  # 원래 작업의 예약을 덮어쓰지 않는 따로 센 키


def test_doc_flow_refreshes_pptx_notes_after_a_real_edit(tmp_path):
    r = Real(tmp_path, "doc").open()
    try:
        script = r.new_script()
        assert r.post("edit", script).status_code == 202
        assert r.wait_edit()["edit"]["state"] == "done"
        notes = [sl.notes_slide.notes_text_frame.text for sl in Presentation(str(r.out / "deck.pptx")).slides]
        assert "새고침검증문장이에요." in notes[r.scene - 1] and notes[r.scene - 1] == notes_text({"script": script})
    finally:
        r.close()


def test_unchanged_script_does_not_reserve_or_call(real):
    original = real.scenes()["scenes"][real.scene - 1]["script"]
    r = real.post("edit", original)
    assert r.status_code == 200 and r.json()["changed"] is False
    assert real.http.texts == [] and real.reserved() == 0


def test_other_scenes_and_the_mock_video_are_untouched_in_the_view(real):
    before = [s["script"] for s in real.scenes()["scenes"]]
    assert real.post("edit", real.new_script()).status_code == 202
    real.wait_edit()
    after = [s["script"] for s in real.scenes()["scenes"]]
    assert [a for i, a in enumerate(after) if i != real.scene - 1] == [b for i, b in enumerate(before) if i != real.scene - 1]


# ---------------------------------------------------------------- 꺼진 서버, 요청으로는 못 켠다 (기존 거절 단언 그대로)

@pytest.mark.parametrize("kw", [{"web_real_auto": False}, {"web_admin_token": None}, {"web_allow_real": False}])
def test_server_without_auto_mode_still_refuses_real_results(tmp_path, kw):
    http = FakeHttp()
    job_id = mock_deck_job(tmp_path)
    make_real(tmp_path / "jobs" / job_id, tmp_path, "deck")
    app, manager, settings, _ = build_real(tmp_path, http, **kw)
    with TestClient(app) as c:
        body = c.get(f"/api/jobs/{job_id}/scenes").json()
        assert body["editable"] is False and body["reason"] == "real_edit_not_supported" and body["scenes"] == [] and body["lectures"] == []
        for action in ("check", "edit"):
            r = c.post(f"/api/jobs/{job_id}/scenes/{SCENE}/{action}", json={"script": "x"})
            assert r.status_code == 409 and r.json()["error"] == "real_edit_not_supported", action
    assert not (tmp_path / "jobs" / job_id / "edits").exists() and http.texts == [] and usage_of(settings).used() == 0


def test_example_stays_refused_even_when_auto_mode_is_on(real):
    write(real.dir / "job.json", {**read(real.dir / "job.json"), "kind": "example"})
    assert real.scenes()["reason"] == "real_edit_not_supported"
    assert real.post("edit", "x").json()["error"] == "real_edit_not_supported" and real.http.texts == []


def test_request_cannot_ask_for_real(real):
    before = real.files()
    assert real.c.post(real.url("edit") + "?tts=real", json={"script": "x"}).json()["error"] == "unsupported_param"
    assert real.c.post(real.url("edit") + "?real=1", json={"script": "x"}).json()["error"] == "unsupported_param"
    assert real.c.post(real.url("edit"), json={"script": "x", "tts": "real"}).json()["error"] == "bad_request"
    assert real.c.post(real.url("edit"), json={"script": "x", "allow_real": True}).json()["error"] == "bad_request"
    assert real.http.texts == [] and real.files() == before


def test_mock_job_on_an_auto_server_keeps_the_old_response_shapes(tmp_path):
    job_id = mock_deck_job(tmp_path)
    app, manager, settings, _ = build_real(tmp_path, FakeHttp())
    with TestClient(app) as c:
        view = c.get(f"/api/jobs/{job_id}/scenes").json()
        assert view["editable"] is True and "real" not in view and "real_edit_max_chars" not in view["limits"]
        script = view["scenes"][SCENE - 1]["script"].replace(OLD, "잠시 쉬었다가 다음 내용으로 넘어갈게요.")
        body = c.post(f"/api/jobs/{job_id}/scenes/{SCENE}/check", json={"script": script}).json()
        assert "tts" not in body and set(body) == {"ok", "changed", "chars", "target_chars", "errors", "warnings"}
        assert c.post(f"/api/jobs/{job_id}/scenes/{SCENE}/edit", json={"script": script}).status_code == 202
        assert manager.wait_idle()
    assert usage_of(settings).used() == 0  # mock 수정은 카운터를 쓰지 않는다


# ---------------------------------------------------------------- 상한: 호출 0회로 거절

def test_daily_limit_rejects_with_zero_calls_and_writes_nothing(tmp_path, flow):
    r = Real(tmp_path, flow, real_daily_chars=10).open()
    try:
        script = r.new_script()
        before = r.files()
        check = r.post("check", script).json()
        assert check["tts"]["exceeded"] == ["daily_chars_exceeded"]
        res = r.post("edit", script)
        assert res.status_code == 400 and res.json()["error"] == "estimate_exceeded" and res.json()["exceeded"] == ["daily_chars_exceeded"]
        assert r.http.texts == [] and r.files() == before and r.reserved() == 0
        assert (r.c.get(f"/api/jobs/{r.job_id}").json().get("edit")) is None
    finally:
        r.close()


def test_per_edit_chars_limit_rejects_with_zero_calls(tmp_path, flow):
    r = Real(tmp_path, flow, real_edit_max_chars=5).open()
    try:
        script = r.new_script()
        before = r.files()
        assert r.post("check", script).json()["tts"]["exceeded"] == ["edit_chars_exceeded"]
        res = r.post("edit", script)
        assert res.status_code == 400 and res.json()["error"] == "edit_chars_exceeded"
        assert r.http.texts == [] and r.files() == before and r.reserved() == 0
    finally:
        r.close()


def test_edit_count_limit_per_job(tmp_path, flow):
    r = Real(tmp_path, flow, real_edit_max_count=1).open()
    try:
        first = r.new_script()
        assert r.post("edit", first).status_code == 202
        assert r.wait_edit()["edit"]["state"] == "done"
        reserved, calls = r.reserved(), list(r.http.texts)
        second = first + " 한 번 더 고쳐요."
        assert r.post("check", second).json()["tts"]["exceeded"] == ["edit_count_exceeded"]
        res = r.post("edit", second)
        assert res.status_code == 400 and res.json()["error"] == "edit_count_exceeded"
        assert r.http.texts == calls and r.reserved() == reserved
    finally:
        r.close()


def test_missing_keys_reject_before_any_write(tmp_path, monkeypatch):
    r = Real(tmp_path, "deck").open()
    try:
        monkeypatch.delenv("ELEVENLABS_API_KEY")
        monkeypatch.setenv("ELEVENLABS_API_KEY", "")
        before = r.files()
        res = r.post("edit", r.new_script())
        assert res.status_code == 503 and res.json()["error"] == "real_not_configured"
        assert r.http.texts == [] and r.files() == before and r.reserved() == 0
    finally:
        r.close()


def test_real_edits_do_not_count_as_daily_starts(real):
    assert real.post("edit", real.new_script()).status_code == 202
    real.wait_edit()
    assert usage_of(real.settings).starts() == 0


# ---------------------------------------------------------------- 정산: 음성 전 실패는 환불, 음성 뒤 실패와 재시작은 그대로

def test_failure_before_the_voice_stage_refunds(tmp_path, flow):
    from pipeline.edit_scene import EditError

    def fails_first(*a, **k):
        raise EditError("render_failed", "가짜 실패 (음성 전)")

    r = Real(tmp_path, flow, edit_fn=fails_first).open()
    try:
        assert r.post("edit", r.new_script()).status_code == 202
        body = r.wait_edit()
        assert body["state"] == "done" and body["edit"] == {"state": "failed", "scene": r.scene, "error": "render_failed"}
        assert r.http.texts == [] and r.reserved() == 0  # 환불
    finally:
        r.close()


class FailAt(EditRender):
    """고친 씬을 렌더할 때 실패한다 (그 씬의 음성은 이미 불렀다)."""

    def __init__(self, scene):
        super().__init__()
        self.at = scene

    def __call__(self, props_path, public_dir, out_mp4):
        if int(Path(out_mp4).parent.name) == self.at:
            raise RenderError("가짜 렌더 실패")
        super().__call__(props_path, public_dir, out_mp4)


def test_failure_after_the_voice_stage_keeps_the_reservation(tmp_path, flow):
    r = Real(tmp_path, flow, edit_render=FailAt(SCENE if flow == "deck" else DOC_SCENE)).open()
    try:
        script = r.new_script()
        original = (r.out / ("2_script" if flow == "doc" else "3_script") / "scenes.json").read_bytes()
        assert r.post("edit", script).status_code == 202
        body = r.wait_edit()
        assert body["state"] == "done" and body["edit"]["state"] == "failed" and body["edit"]["error"] == "render_failed"
        assert r.http.texts == [speech_of(script)] and r.reserved() == len(speech_of(script))  # 음성은 이미 불렀다: 환불 없음
        assert (r.out / ("2_script" if flow == "doc" else "3_script") / "scenes.json").read_bytes() == original  # 원래 영상 그대로
        assert r.c.get(r.scenes()["lectures"][0]["video_url"]).status_code == 200
    finally:
        r.close()


def test_budget_guard_stops_calls_beyond_the_reservation(tmp_path):
    """예약을 계산한 뒤 음성 캐시가 사라지면 이웃 씬까지 새로 불러야 한다. 껍데기가 예약한 글자를 넘는 요청은 보내지 않는다 (환불 없음)."""
    import shutil

    cache = tmp_path / "tts_cache"
    calls = []

    def wipe_cache_then_edit(*a, **k):
        shutil.rmtree(cache)  # 예약(호출 0회) 뒤, 실행 직전에 캐시가 사라졌다
        calls.append(1)
        return apply_scene_edit(*a, **k)

    http = FakeHttp()
    job_id = mock_deck_job(tmp_path)
    make_real(tmp_path / "jobs" / job_id, tmp_path, "deck")
    er = EditRender()
    inner = partial(wipe_cache_then_edit, render=er, probe=er.probe, concat=er.concat)
    app, manager, settings, _ = build_real(tmp_path, http, edit_fn=inner)
    with TestClient(app) as c:
        env = Env(c, manager, settings, job_id, er)
        script = env.new_script()
        assert env.post(SCENE, "edit", script).status_code == 202
        body = env.wait_edit()
        assert body["edit"] == {"state": "failed", "scene": SCENE, "error": "tts_failed"} and body["state"] == "done"
        reserved = usage_of(settings).used()
        assert reserved == len(speech_of(script)) and sum(len(t) for t in http.texts) <= reserved  # 예약보다 많이 보내지 않았다
        assert manager.wait_idle()


def test_restart_during_a_real_edit_keeps_the_reservation(tmp_path):
    gate = threading.Event()
    http = FakeHttp()
    job_id = mock_deck_job(tmp_path)
    make_real(tmp_path / "jobs" / job_id, tmp_path, "deck")
    er = EditRender(gate)
    app, manager, settings, _ = build_real(tmp_path, http, edit_render=er)
    with TestClient(app) as c:
        env = Env(c, manager, settings, job_id, er)
        script = env.new_script()
        original = (env.dir / "3_script" / "scenes.json").read_bytes()
        assert env.post(SCENE, "edit", script).status_code == 202
        end = time.monotonic() + 10
        while (env.dir / "3_script" / "scenes.json").read_bytes() == original and time.monotonic() < end:
            time.sleep(0.02)  # 음성을 부르고 렌더에서 멈춘 순간 (서버가 끊긴 때)
        reserved = usage_of(settings).used()
        assert reserved == len(speech_of(script))
        app2, manager2, _, _ = build_real(tmp_path, FakeHttp())
        with TestClient(app2) as c2:
            body = c2.get(f"/api/jobs/{job_id}").json()
            assert body["state"] == "done" and body["edit"] == {"state": "failed", "scene": SCENE, "error": "interrupted"}
            assert usage_of(settings).used() == reserved  # 재시작은 환불하지 않는다
        gate.set()
        assert manager.wait_idle()


def test_slot_busy_refunds_the_reservation(tmp_path):
    gate = threading.Event()
    r = Real(tmp_path, "deck", edit_render=EditRender(gate)).open()
    try:
        script = r.new_script()
        r.manager.settings.max_running_jobs = 0  # 슬롯이 없어 시작하지 못한다
        res = r.post("edit", script)
        assert res.status_code == 429 and res.json()["error"] == "busy"
        assert r.reserved() == 0 and r.http.texts == [] and not (r.dir / "edits").exists()
        assert (r.c.get(f"/api/jobs/{r.job_id}").json().get("edit")) is None
    finally:
        gate.set()
        r.close()


# ---------------------------------------------------------------- 비밀

def test_no_key_token_or_voice_in_responses_or_records(real):
    script = real.new_script()
    bodies = [real.c.get(f"/api/jobs/{real.job_id}").text, real.post("check", script).text, real.post("edit", script).text]
    real.wait_edit()
    bodies += [real.c.get(f"/api/jobs/{real.job_id}").text, real.c.get(f"/api/jobs/{real.job_id}/scenes").text, real.c.get("/api/jobs").text, real.c.get("/api/config").text]
    files = [real.dir / "job.json", real.dir / "status.json", real.out / "edits/history.json", *real.settings.resolved_real_dir().glob("usage-*.json")]
    text = "\n".join([*bodies, *(f.read_text(encoding="utf-8") for f in files)])
    for secret in SECRETS:
        assert secret not in text, "비밀 값이 응답이나 기록에 있다"


# ---------------------------------------------------------------- 예산 껍데기, 오류 코드

class _Inner:
    def __init__(self):
        self.calls = []
        self.max_chars = 50
        self.model_id = "eleven_multilingual_v2"
        self.output_format = "mp3_44100_128"
        self.cache_dir = None
        self.last_cached = None

    def synthesize(self, text, voice_id, settings):
        self.calls.append(text)
        return "ok"


def test_budgeted_tts_unit(tmp_path):
    inner = _Inner()
    inner.cache_dir = tmp_path / "empty"
    tts = real_run.BudgetedTTS(inner, 10)
    with pytest.raises(TTSLimitError):
        tts.synthesize("가" * 11, "v", {})  # 예약보다 큰 요청은 보내지 않는다
    assert inner.calls == [] and tts.started is False and tts.spent == 0
    assert tts.synthesize("가" * 6, "v", {}) == "ok" and tts.started is True and tts.spent == 6
    with pytest.raises(TTSLimitError):
        tts.synthesize("나" * 5, "v", {})  # 합쳐서 넘는다
    assert inner.calls == ["가" * 6] and tts.last_cached is None and tts.model_id == "eleven_multilingual_v2"  # 나머지 속성은 안쪽 값


def test_budgeted_tts_does_not_charge_cached_requests(tmp_path):
    import base64

    from providers.tts.elevenlabs import cache_key, request_body

    inner = _Inner()
    inner.cache_dir = tmp_path / "c"
    inner.cache_dir.mkdir()
    key = cache_key("v", request_body("가나다", {}, inner.model_id), inner.output_format)
    (inner.cache_dir / f"{key}.json").write_text("{}")
    (inner.cache_dir / f"{key}.mp3").write_bytes(base64.b64decode(b"AAAA"))
    tts = real_run.BudgetedTTS(inner, 0)
    assert tts.synthesize("가나다", "v", {}) == "ok" and tts.spent == 0 and tts.started is False


def test_new_error_codes_are_registered():
    from api.uploads import ERROR_MESSAGES, STATUS_CODES

    for code in ("edit_chars_exceeded", "edit_count_exceeded"):
        assert STATUS_CODES[code] == 400 and ERROR_MESSAGES[code]

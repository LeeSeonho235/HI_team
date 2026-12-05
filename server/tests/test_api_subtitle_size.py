"""웹 API 자막 크기 수정 (POST .../edit 의 선택 필드 subtitle, GET .../scenes 의 장면별 subtitle): TestClient + 가짜 렌더러만.

진짜 음성 영상은 가짜 http 를 꽂은 ElevenLabsTTS 와 소켓 차단으로만 시험한다. 실제 API·실제 Remotion 렌더·실제 네트워크 없음.
"""

import json
import socket
import time

import pytest
from fastapi.testclient import TestClient
from test_api import GOOD, wait_state
from test_api_doc import MD
from test_api_scene_edit import OLD, EditRender, _NoSubprocess
from test_api_scene_edit import build as build_mock
from test_api_scene_edit_doc import build_doc, make_review_job
from test_api_scene_edit_real import EL_KEY, KEY, VOICE, build_real, make_real, usage_of
from test_edit_scene_real import FakeHttp, speech_of

from api.uploads import ERROR_MESSAGES, STATUS_CODES

pytestmark = pytest.mark.skipif(not GOOD.exists() or not MD.exists(), reason="samples/ missing")

NEW = "잠시 쉬었다가 다음 내용으로 넘어갈게요."
LIFT_MAX = {80: 70, 85: 65, 90: 60, 95: 55, 100: 50, 105: 45, 110: 45, 115: 40, 120: 35, 125: 30, 130: 25, 135: 20, 140: 20}  # floor(138 - 84 x 배율), 5 단위
VIEW_KEYS = {"n", "lecture", "title", "template", "items", "script", "original_script", "edited", "chars", "target_chars",
             "start_sec", "duration_sec", "cues", "cue_remove", "placeable"}  # fmt: skip  (test_api_scene_edit 의 문서 모양, placeable: 화면 배치)


@pytest.fixture(autouse=True)
def no_real_calls(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 네트워크 호출 시도")

    monkeypatch.setattr("providers.llm.claude._urllib_post", boom)
    monkeypatch.setattr("providers.tts.elevenlabs._urllib_post", boom)
    monkeypatch.setattr("pipeline.scene.subprocess", _NoSubprocess())
    monkeypatch.setattr(socket.socket, "connect", boom)  # 소켓 차단: 어떤 연결도 열지 않는다
    monkeypatch.setattr(socket, "create_connection", boom)
    monkeypatch.setattr("providers.tts.elevenlabs.DEFAULT_CACHE_DIR", tmp_path / "tts_cache")
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setenv("ELEVENLABS_API_KEY", EL_KEY)
    monkeypatch.setenv("ELEVENLABS_DEFAULT_VOICE_ID", VOICE)


class Job:
    def __init__(self, c, manager, settings, job_id, render, out_sub=""):
        self.c, self.manager, self.settings, self.job_id, self.render = c, manager, settings, job_id, render
        self.dir = settings.resolved_jobs_dir() / job_id
        self.out = self.dir / out_sub if out_sub else self.dir

    def scenes(self):
        return self.c.get(f"/api/jobs/{self.job_id}/scenes").json()

    def url(self, n, action="edit"):
        return f"/api/jobs/{self.job_id}/scenes/{n}/{action}"

    def edit(self, n, body):
        return self.c.post(self.url(n), json=body)

    def first(self, template=None, not_template=None):
        """조건에 맞는 첫 씬 번호 (대본에 OLD 문장이 있는 씬을 먼저)."""
        found = [s for s in self.scenes()["scenes"] if (template is None or s["template"] == template)
                 and (not_template is None or s["template"] != not_template)]  # fmt: skip
        found.sort(key=lambda s: OLD not in s["script"])
        assert found
        return found[0]["n"]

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

    def audio(self) -> dict[str, bytes]:
        return {k: v for k, v in self.files().items() if "/scenes/" in k and "/scene." in k and not k.endswith(".mp4")}

    def history(self) -> list[dict]:
        return json.loads((self.out / "edits/history.json").read_text(encoding="utf-8"))["edits"]


def deck_job(tmp_path, c, manager, settings, render, subtitles="burn") -> Job:
    form = {"data": {"subtitles": subtitles}} if subtitles else {}
    job_id = c.post("/api/jobs", files={"file": ("deck.pptx", GOOD.read_bytes(), "application/octet-stream")}, **form).json()["job_id"]
    wait_state(c, job_id, ("done",))
    assert manager.wait_idle()
    return Job(c, manager, settings, job_id, render)


@pytest.fixture
def burn(tmp_path):
    app, manager, settings, render = build_mock(tmp_path)
    with TestClient(app) as c:
        yield deck_job(tmp_path, c, manager, settings, render)
        assert manager.wait_idle()


# ---------------------------------------------------------------- GET .../scenes


def test_view_adds_subtitle_size_only_for_burned_jobs(burn):
    body = burn.scenes()
    assert set(body) == {"job_id", "editable", "reason", "lectures", "scenes", "edits", "limits"}  # 응답 최상위 키는 그대로
    for s in body["scenes"]:
        assert set(s) - {"placeable_reason"} == VIEW_KEYS | {"subtitle"}  # placeable_reason: v4 설명형·표지만
        top = 100 if s["template"] == "image_focus" else 140
        lift_max = {str(k): 0 if s["template"] == "image_focus" else LIFT_MAX[k] for k in range(80, top + 1, 5)}
        assert s["subtitle"] == {"scale": 100, "min": 80, "max": top, "step": 5, "default": 100, "lift": 0, "lift_max": lift_max, "lift_step": 5}
    assert any(s["template"] == "image_focus" for s in body["scenes"])


@pytest.mark.parametrize("mode", [None, "file"])
def test_view_is_unchanged_without_burned_subtitles(tmp_path, mode):
    app, manager, settings, render = build_mock(tmp_path)
    with TestClient(app) as c:
        job = deck_job(tmp_path, c, manager, settings, render, subtitles=mode)
        assert all(set(s) - {"placeable_reason"} == VIEW_KEYS for s in job.scenes()["scenes"])  # placeable_reason: v4 설명형·표지만
        n = job.first(not_template="image_focus")
        before = job.files()
        r = job.edit(n, {"subtitle": {"scale": 120}})
        assert r.status_code == 400 and r.json()["error"] == "bad_subtitle"
        assert job.files() == before and render.scenes == []


# ---------------------------------------------------------------- POST .../edit


def test_size_only_rerenders_that_scene_without_new_audio(burn):
    n = burn.first(not_template="image_focus")
    script, audio = burn.scenes()["scenes"][n - 1]["script"], burn.audio()
    r = burn.edit(n, {"subtitle": {"scale": 120}})
    assert r.status_code == 202 and r.json()["state"] == "running"
    body = burn.wait_edit()
    assert body["edit"] == {"state": "done", "scene": n, "error": None}
    assert burn.render.scenes == [n] and burn.audio() == audio
    view = burn.scenes()["scenes"][n - 1]
    assert view["subtitle"]["scale"] == 120 and view["script"] == script
    entry = burn.history()[-1]
    assert entry["kind"] == "subtitle" and entry["subtitle"] == {"before": 100, "after": 120} and "tts_mode" not in entry
    props = json.loads((burn.out / f"4_lecture/scenes/{n:02d}/props.json").read_text(encoding="utf-8"))
    assert props["subtitleStyle"] == {"scale": 1.2}


def test_script_and_size_together(burn):
    n = burn.first(not_template="image_focus")
    script = burn.scenes()["scenes"][n - 1]["script"]
    assert OLD in script
    r = burn.edit(n, {"script": script.replace(OLD, NEW), "subtitle": {"scale": 130}})
    assert r.status_code == 202
    assert burn.wait_edit()["edit"]["state"] == "done" and burn.render.scenes == [n]
    view = burn.scenes()["scenes"][n - 1]
    assert view["script"] == script.replace(OLD, NEW) and view["subtitle"]["scale"] == 130 and view["edited"] is True
    entry = burn.history()[-1]
    assert entry["kind"] == "script" and entry["subtitle"] == {"before": 100, "after": 130}


def test_body_without_subtitle_is_the_same_script_edit(burn):
    n = burn.first(not_template="image_focus")
    script = burn.scenes()["scenes"][n - 1]["script"]
    assert burn.edit(n, {"script": script.replace(OLD, NEW)}).status_code == 202
    assert burn.wait_edit()["edit"]["state"] == "done"
    entry = burn.history()[-1]
    assert entry["kind"] == "script" and "subtitle" not in entry
    assert burn.scenes()["scenes"][n - 1]["subtitle"]["scale"] == 100


def test_same_size_is_not_a_change(burn):
    n = burn.first(not_template="image_focus")
    script = burn.scenes()["scenes"][n - 1]["script"]
    before = burn.files()
    for body in ({"subtitle": {"scale": 100}}, {"script": script, "subtitle": {"scale": 100}}):
        r = burn.edit(n, body)
        assert r.status_code == 200 and r.json() == {"job_id": burn.job_id, "state": "done", "changed": False}
    assert burn.files() == before and burn.render.scenes == []


def test_same_size_with_a_new_script_is_a_plain_script_edit(burn):
    n = burn.first(not_template="image_focus")
    script = burn.scenes()["scenes"][n - 1]["script"]
    assert burn.edit(n, {"script": script.replace(OLD, NEW), "subtitle": {"scale": 100}}).status_code == 202
    assert burn.wait_edit()["edit"]["state"] == "done"
    assert "subtitle" not in burn.history()[-1]


@pytest.mark.parametrize(("body", "status", "code"), [
    ({"subtitle": {"scale": 145}}, 400, "bad_subtitle"),
    ({"subtitle": {"scale": 75}}, 400, "bad_subtitle"),
    ({"subtitle": {"scale": 112}}, 400, "bad_subtitle"),
    ({"subtitle": {"scale": "120"}}, 400, "bad_subtitle"),
    ({"subtitle": {"scale": 1.2}}, 400, "bad_subtitle"),
    ({"subtitle": 120}, 400, "bad_subtitle"),
    ({"subtitle": None}, 400, "bad_subtitle"),
    ({"subtitle": {"scale": 120, "lift": 40}}, 400, "bad_subtitle"),  # 120% 위치 최대 35
    ({"subtitle": {"scale": 140, "lift": 25}}, 400, "bad_subtitle"),  # 140% 위치 최대 20
    ({"subtitle": {"scale": 100, "lift": 7}}, 400, "bad_subtitle"),
    ({"subtitle": {"scale": 100, "lift": "10"}}, 400, "bad_subtitle"),
    ({"subtitle": {"scale": 120}, "tts": "real"}, 400, "bad_request"),
    ({"subtitle": {"scale": 120}, "allow_real": True}, 400, "bad_request"),
    ({"subtitle": {"scale": 120}, "color": "red"}, 400, "bad_request"),  # 화면 글(title 등)은 받는다 (test_api_scene_text)
    ({"subtitle": {"scale": 120}, "script": 5}, 400, "bad_request"),
    ({"subtitle": {"scale": 120}, "script": ""}, 422, "script_invalid"),
    ({"script": "x", "tts": "real"}, 400, "bad_request"),
    ({"script": "x", "allow_real": True}, 400, "bad_request"),
    ({"script": "x", "color": "red"}, 400, "bad_request"),
    ({}, 400, "bad_request"),
])  # fmt: skip
def test_bad_bodies_are_refused_without_writing(burn, body, status, code):
    n = burn.first(not_template="image_focus")
    before = burn.files()
    r = burn.edit(n, body)
    assert r.status_code == status and r.json() == {"error": code, "message": ERROR_MESSAGES[code]}
    assert burn.files() == before and burn.render.scenes == []


def test_image_focus_is_100_or_less(burn):
    n = burn.first(template="image_focus")
    before = burn.files()
    r = burn.edit(n, {"subtitle": {"scale": 105}})
    assert r.status_code == 400 and r.json()["error"] == "bad_subtitle" and burn.files() == before
    assert burn.edit(n, {"subtitle": {"scale": 80}}).status_code == 202
    assert burn.wait_edit()["edit"]["state"] == "done" and burn.render.scenes == [n]
    sub = burn.scenes()["scenes"][n - 1]["subtitle"]
    assert {k: sub[k] for k in ("scale", "min", "max", "lift")} == {"scale": 80, "min": 80, "max": 100, "lift": 0}
    assert set(sub["lift_max"].values()) == {0}  # 그림 화면은 위치를 올리지 않는다


def test_check_still_takes_only_a_script(burn):
    n = burn.first(not_template="image_focus")
    r = burn.c.post(burn.url(n, "check"), json={"script": "x", "subtitle": {"scale": 120}})
    assert r.status_code == 400 and r.json()["error"] == "bad_request"


def test_error_code_is_registered():
    assert STATUS_CODES["bad_subtitle"] == 400 and ERROR_MESSAGES["bad_subtitle"]


def test_doc_flow_size_only(tmp_path):
    app, manager, settings, render = build_doc(tmp_path)
    with TestClient(app) as c:
        job_id, _ = make_review_job(c)
        assert c.post(f"/api/jobs/{job_id}/approve", json={"subtitles": "burn"}).status_code == 202
        wait_state(c, job_id, ("done",))
        assert manager.wait_idle()
        job = Job(c, manager, settings, job_id, render, out_sub="video")
        n = job.first(not_template="image_focus")
        assert job.scenes()["scenes"][n - 1]["subtitle"]["scale"] == 100
        audio = job.audio()
        assert job.edit(n, {"subtitle": {"scale": 120}}).status_code == 202
        assert job.wait_edit()["edit"]["state"] == "done" and render.scenes == [n] and job.audio() == audio
        assert job.scenes()["scenes"][n - 1]["subtitle"]["scale"] == 120
        assert manager.wait_idle()


# ---------------------------------------------------------------- 진짜 음성 영상 (WEB_REAL_AUTO 서버): 크기만이면 예약 0, 보낸 요청 0


@pytest.fixture
def real(tmp_path):
    """자막을 화면에 넣은 mock 작업을 진짜 음성 결과처럼 바꾸고(음성 캐시 채움) 자동 모드 서버로 다시 연다."""
    app, manager, settings, render = build_mock(tmp_path)
    with TestClient(app) as c:
        job_id = deck_job(tmp_path, c, manager, settings, render).job_id
    make_real(tmp_path / "jobs" / job_id, tmp_path, "deck")
    http = FakeHttp()
    app, manager, settings, render = build_real(tmp_path, http, edit_render=EditRender())
    with TestClient(app) as c:
        job = Job(c, manager, settings, job_id, render)
        job.http = http
        yield job
        assert manager.wait_idle()


def usage_file_bytes(settings) -> dict[str, bytes]:
    d = settings.resolved_real_dir()
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file()} if d.exists() else {}


def settle(real, n) -> None:
    """준비: 이 테스트의 진짜 영상은 mock 영상의 표시만 바꾼 것이라 씬 음성 파일이 아직 mock 음성이다. 다른 씬의 크기 수정 한 번으로
    모든 씬 음성을 캐시의 (가짜) 진짜 음성으로 맞춘다 (실제 진짜 영상은 처음부터 이 상태). 이때도 보낸 요청은 0 이어야 한다."""
    m = next(s["n"] for s in real.scenes()["scenes"] if s["n"] != n and s["template"] != "image_focus")
    assert real.edit(m, {"subtitle": {"scale": 90}}).status_code == 202
    assert real.wait_edit()["edit"]["state"] == "done" and real.http.texts == []
    real.render.scenes.clear()


def test_real_size_only_reserves_nothing_and_sends_nothing(real):
    assert real.scenes()["real"] is True
    n = real.first(not_template="image_focus")
    settle(real, n)
    used, counter, audio = usage_of(real.settings).used(), usage_file_bytes(real.settings), real.audio()
    r = real.edit(n, {"subtitle": {"scale": 120}})
    assert r.status_code == 202
    body = real.wait_edit()
    assert body["edit"] == {"state": "done", "scene": n, "error": None}
    assert real.http.texts == []  # 보낸 음성 요청 0
    assert usage_of(real.settings).used() == used == 0 and usage_file_bytes(real.settings) == counter  # 예약 0, 하루 카운터 그대로
    assert real.render.scenes == [n] and real.audio() == audio
    entry = real.history()[-1]
    assert entry["kind"] == "subtitle" and "tts_mode" not in entry and "speech_chars_new" not in entry


def test_real_size_only_fails_without_sending_when_audio_is_not_cached(real, tmp_path):
    import shutil

    shutil.rmtree(tmp_path / "tts_cache")  # 캐시가 사라졌다: 예산 0 이라 보내지 않고 실패해야 한다
    n = real.first(not_template="image_focus")
    before_scene = real.scenes()["scenes"][n - 1]
    r = real.edit(n, {"subtitle": {"scale": 120}})
    assert r.status_code == 202
    body = real.wait_edit()
    assert body["edit"] == {"state": "failed", "scene": n, "error": "tts_failed"} and body["state"] == "done"
    assert real.http.texts == [] and usage_of(real.settings).used() == 0
    assert real.scenes()["scenes"][n - 1] == before_scene  # 실패하면 장면(대본·크기)은 그대로


def test_real_script_and_size_reserve_like_a_script_edit(real):
    n = real.first(not_template="image_focus")
    script = real.scenes()["scenes"][n - 1]["script"].replace(OLD, NEW)
    r = real.edit(n, {"script": script, "subtitle": {"scale": 120}})
    assert r.status_code == 202
    assert real.wait_edit()["edit"]["state"] == "done"
    assert real.http.texts == [speech_of(script)]  # 고친 씬 하나만 보냈다 (대본 수정과 같다)
    assert usage_of(real.settings).used() == len(speech_of(script))
    entry = real.history()[-1]
    assert entry["tts_mode"] == "real" and entry["subtitle"] == {"before": 100, "after": 120}


# ---------------------------------------------------------------- 자막 위치 (lift)


def test_lift_only_rerenders_that_scene(burn):
    n = burn.first(not_template="image_focus")
    audio = burn.audio()
    r = burn.edit(n, {"subtitle": {"scale": 100, "lift": 50}})
    assert r.status_code == 202
    assert burn.wait_edit()["edit"]["state"] == "done" and burn.render.scenes == [n] and burn.audio() == audio
    sub = burn.scenes()["scenes"][n - 1]["subtitle"]
    assert sub["scale"] == 100 and sub["lift"] == 50 and sub["lift_max"]["100"] == 50
    entry = burn.history()[-1]
    assert entry["kind"] == "subtitle" and entry["subtitle"] == {"before": 100, "after": 100, "lift": {"before": 0, "after": 50}}


def test_same_size_and_lift_is_not_a_change(burn):
    n = burn.first(not_template="image_focus")
    assert burn.edit(n, {"subtitle": {"scale": 120, "lift": 35}}).status_code == 202
    assert burn.wait_edit()["edit"]["state"] == "done"
    before = burn.files()
    r = burn.edit(n, {"subtitle": {"scale": 120, "lift": 35}})
    assert r.status_code == 200 and r.json()["changed"] is False and burn.files() == before


def test_image_focus_lift_is_refused(burn):
    n = burn.first(template="image_focus")
    before = burn.files()
    r = burn.edit(n, {"subtitle": {"scale": 100, "lift": 5}})
    assert r.status_code == 400 and r.json()["error"] == "bad_subtitle" and burn.files() == before and burn.render.scenes == []


def test_real_lift_only_reserves_nothing_and_sends_nothing(real):
    n = real.first(not_template="image_focus")
    settle(real, n)
    counter, audio = usage_file_bytes(real.settings), real.audio()
    r = real.edit(n, {"subtitle": {"scale": 100, "lift": 50}})
    assert r.status_code == 202
    assert real.wait_edit()["edit"] == {"state": "done", "scene": n, "error": None}
    assert real.http.texts == [] and usage_of(real.settings).used() == 0 and usage_file_bytes(real.settings) == counter
    assert real.render.scenes == [n] and real.audio() == audio
    assert "tts_mode" not in real.history()[-1]

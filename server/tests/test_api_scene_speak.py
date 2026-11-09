"""대본 수정의 문장 미리듣기 (POST .../scenes/{n}/speak): mock 작업과 진짜 음성 작업(가짜 http 를 꽂은 ElevenLabsTTS). 실제 API 호출 없음."""

import json

import pytest
from fastapi.testclient import TestClient
from test_api import upload, wait_state
from test_api_scene_edit import SCENE, build, env, snapshot  # noqa: F401  (fixture)
# 자동 설정: 네트워크·렌더 차단, 가짜 키와 보이스, TTS 캐시는 tmp (진짜 음성 테스트와 같다)
from test_api_scene_edit_real import SECRETS, Real, flow, no_real_calls, real, usage_of  # noqa: F401  (fixture)
from test_edit_scene_real import make_tts, speech_of

from api.scene_speak import MAX_TEXT_CHARS, USAGE_NAME

SENTENCE = "잠시 쉬었다가 GET 요청으로 넘어갈게요."


def speak(c, job_id, text=SENTENCE, n=SCENE, **kw):
    return c.post(f"/api/jobs/{job_id}/scenes/{n}/speak", json={"text": text}, **kw)


# ---------------------------------------------------------------- mock 작업


def test_mock_job_returns_silent_wav_without_touching_the_job(env):
    before = snapshot(env.dir)
    r = speak(env.c, env.job_id)
    assert r.status_code == 200
    assert r.headers["content-type"] == "audio/wav" and r.content[:4] == b"RIFF"
    assert r.headers["x-speak-mode"] == "mock" and r.headers["x-speak-cached"] == "0"
    assert r.headers["cache-control"] == "no-store"
    assert snapshot(env.dir) == before  # 영상·대본·기록 파일을 바꾸지 않는다 (mock 은 사용량 기록도 없다)
    assert SENTENCE not in json.dumps(dict(r.headers), ensure_ascii=False)


@pytest.mark.parametrize("body, code, status", [
    ({"text": ""}, "bad_request", 400),
    ({"text": "   "}, "bad_request", 400),
    ({"text": 3}, "bad_request", 400),
    ({"text": "문장이에요.", "tts": "real"}, "bad_request", 400),  # 다른 필드는 거절 (진짜 음성을 요청으로 켤 수 없다)
    ({"text": "{{e1}}강조 문장이에요."}, "bad_request", 400),
    ({"text": "가" * (MAX_TEXT_CHARS + 1)}, "speak_too_long", 413),
])  # fmt: skip
def test_bad_bodies(env, body, code, status):
    r = env.c.post(env.url(SCENE, "speak"), json=body)
    assert (r.status_code, r.json()["error"]) == (status, code)


def test_query_content_type_and_scene_number(env):
    assert env.c.post(env.url(SCENE, "speak") + "?tts=real", json={"text": SENTENCE}).json()["error"] == "unsupported_param"
    assert env.c.post(env.url(SCENE, "speak"), content=json.dumps({"text": SENTENCE})).json()["error"] == "bad_request"
    for n in (0, 99, "x"):
        r = speak(env.c, env.job_id, n=n)
        assert (r.status_code, r.json()["error"]) == (404, "scene_out_of_range")


def test_rate_limit_per_minute(tmp_path):
    app, manager, settings, render = build(tmp_path, speak_rate_per_min=2)
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, ("done",))
        assert [speak(c, job_id).status_code for _ in range(3)] == [200, 200, 429]
        assert speak(c, job_id).json()["error"] == "rate_limited"
        assert manager.wait_idle()


def test_default_settings():
    from api.settings import ApiSettings

    s = ApiSettings(_env_file=None)
    assert s.speak_max_chars_per_job == 0  # 작업당 미리듣기 글자: 제한 없음
    assert s.speak_rate_per_min == 10


# ---------------------------------------------------------------- 진짜 음성 작업 (자동 모드 서버)


def test_real_job_calls_once_per_text_and_charges_the_daily_counter(real):
    r = speak(real.c, real.job_id, n=real.scene)
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg"
    assert (r.headers["x-speak-mode"], r.headers["x-speak-cached"]) == ("real", "0")
    spoken = speech_of(SENTENCE)
    assert real.http.texts == [spoken] and spoken != SENTENCE  # 영상과 같은 발음 사전을 거친 글 (GET → 겟)
    assert real.reserved() == len(spoken)
    assert json.loads((real.dir / USAGE_NAME).read_text()) == {"chars": len(spoken)}  # 글자 수만 남긴다

    again = speak(real.c, real.job_id, n=real.scene)  # 같은 글: 캐시, 호출·차감 없음
    assert again.status_code == 200 and again.headers["x-speak-cached"] == "1" and again.content == r.content
    assert real.http.texts == [spoken] and real.reserved() == len(spoken)


def test_preview_does_not_use_up_the_edit_count_or_daily_starts(real):
    starts = usage_of(real.settings).starts()
    for k in range(real.settings.real_edit_max_count + 1):
        assert speak(real.c, real.job_id, f"미리듣기 문장 {k}번이에요.", n=real.scene).status_code == 200
    assert usage_of(real.settings).starts() == starts
    check = real.post("check", real.new_script()).json()
    assert check["tts"]["exceeded"] == []  # 수정 횟수 5회는 그대로 남아 있다
    assert real.scenes()["edits"]["count"] == 0


def test_per_job_cap_refuses_without_calling(tmp_path, flow):
    r = Real(tmp_path, flow, speak_max_chars_per_job=10).open()
    try:
        res = speak(r.c, r.job_id, n=r.scene)
        assert (res.status_code, res.json()["error"]) == (400, "speak_limit_exceeded")
        assert r.http.texts == [] and r.reserved() == 0
        assert speak(r.c, r.job_id, "짧아요.", n=r.scene).status_code == 200  # 상한 안이면 된다
    finally:
        r.close()


def test_daily_cap_refuses_without_calling(tmp_path, flow):
    r = Real(tmp_path, flow, real_daily_chars=5).open()
    try:
        res = speak(r.c, r.job_id, n=r.scene)
        assert res.status_code == 400 and res.json()["error"] == "estimate_exceeded"
        assert res.json()["exceeded"] == ["daily_chars_exceeded"]
        assert r.http.texts == [] and r.reserved() == 0
    finally:
        r.close()


def test_failure_after_sending_keeps_the_reservation(real):
    def fail(url, headers, body):
        real.http.texts.append(json.loads(body)["text"])
        return 500, b'{"detail": "boom"}'

    real.manager.tts_fn = lambda deck: make_tts(real.tmp, fail)
    res = speak(real.c, real.job_id, n=real.scene)
    assert (res.status_code, res.json()["error"]) == (502, "speak_failed")
    assert real.reserved() == len(speech_of(SENTENCE))  # 보낸 뒤 실패는 환불하지 않는다 (대본 수정과 같다)


def test_missing_keys_refunds_nothing_and_calls_nothing(real, monkeypatch):
    monkeypatch.delenv("ELEVENLABS_DEFAULT_VOICE_ID")
    monkeypatch.setenv("ELEVENLABS_DEFAULT_VOICE_ID", "")
    res = speak(real.c, real.job_id, n=real.scene)
    assert (res.status_code, res.json()["error"]) == (503, "real_not_configured")
    assert real.http.texts == [] and real.reserved() == 0


def test_server_without_auto_mode_refuses_real_jobs(tmp_path, flow):
    r = Real(tmp_path, flow, web_real_auto=False).open()
    try:
        res = speak(r.c, r.job_id, n=r.scene)
        assert (res.status_code, res.json()["error"]) == (409, "real_edit_not_supported")
        assert r.http.texts == []
    finally:
        r.close()


def test_no_secrets_or_sentence_in_responses_or_records(real, caplog):
    res = speak(real.c, real.job_id, n=real.scene)
    out = json.dumps(dict(res.headers), ensure_ascii=False)
    # 미리듣기가 쓰는 기록: 작업 폴더의 글자 합계와 하루 카운터 (결과 파일의 보이스 ID 는 원래 작업이 쓴 것이라 보지 않는다)
    records = (real.dir / USAGE_NAME).read_text(encoding="utf-8")
    records += "".join(p.read_text(encoding="utf-8") for p in real.settings.resolved_real_dir().rglob("*.json"))
    for s in (*SECRETS, SENTENCE, speech_of(SENTENCE)):
        assert s not in out and s not in caplog.text
    for s in (*SECRETS, SENTENCE, speech_of(SENTENCE)):
        assert s not in records


# ---------------------------------------------------------------- 씬 음성 파일 (원래 음성 듣기)


def scene_audio_file(env_dir, n):
    """작업 폴더에서 씬 n 의 음성 파일 (lectures.json 의 dir + result.json 의 audio_file)."""
    lec_json = next(env_dir.rglob("lectures.json"))
    entry = next(e for lec in json.loads(lec_json.read_text())["lectures"] for e in lec["scenes"] if e["scene"] == n)
    scene_dir = lec_json.parent / entry["dir"]
    return scene_dir / "public" / json.loads((scene_dir / "result.json").read_text())["audio_file"]


def test_scene_audio_is_the_file_the_video_was_made_with(env):
    r = env.c.get(env.url(SCENE, "audio"))
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav" and r.headers["cache-control"] == "no-store"
    assert r.content == scene_audio_file(env.dir, SCENE).read_bytes()
    assert env.post(SCENE, "edit", env.new_script()).status_code == 202  # 다시 만들면 새 음성
    assert env.wait_edit()["edit"]["state"] == "done"
    after = env.c.get(env.url(SCENE, "audio")).content
    assert after != r.content and after == scene_audio_file(env.dir, SCENE).read_bytes()


def test_scene_audio_errors(env):
    for n in (0, 99, "x"):
        r = env.c.get(env.url(n, "audio"))
        assert (r.status_code, r.json()["error"]) == (404, "scene_out_of_range")
    assert env.c.get(env.url(SCENE, "audio") + "?v=1").json()["error"] == "unsupported_param"
    scene_audio_file(env.dir, SCENE).unlink()
    r = env.c.get(env.url(SCENE, "audio"))
    assert (r.status_code, r.json()["error"]) == (404, "scene_audio_not_found")


def test_scene_audio_follows_the_editable_rule(tmp_path, flow):
    r = Real(tmp_path, flow, web_real_auto=False).open()
    try:
        res = r.c.get(r.url("audio"))
        assert (res.status_code, res.json()["error"]) == (409, "real_edit_not_supported")
    finally:
        r.close()


# ---------------------------------------------------------------- 영상 음성과 미리듣기가 같은 설정으로 부르는지


class RecordingHttp:
    """가짜 ElevenLabs: FakeHttp 와 같은 응답을 주고 보낸 주소와 본문 전체를 기록한다."""

    def __init__(self, inner):
        self.inner, self.calls = inner, []

    def __call__(self, url, headers, body):
        self.calls.append((url, json.loads(body)))
        return self.inner(url, headers, body)


def test_preview_request_matches_the_video_request_except_the_text(tmp_path, flow, monkeypatch):
    """[이대로 만들기]의 씬 음성 요청과 미리듣기 요청: 목소리·형식(주소), 모델, 목소리 설정이 같고 글만 다르다.
    목소리 설정을 기본이 아닌 값으로 바꿔 두어 설정이 두 경로 모두에 실리는지도 본다 (pipeline.scene.speech_request 를 함께 쓴다)."""
    monkeypatch.setenv("ELEVENLABS_STABILITY", "0.7")
    monkeypatch.setenv("ELEVENLABS_SPEED", "1.05")
    r = Real(tmp_path, flow).open()  # 씬 음성 캐시도 이 설정으로 미리 만든다
    try:
        rec = RecordingHttp(r.http)
        r.manager.tts_fn = lambda deck: make_tts(r.tmp, rec)
        assert r.post("edit", r.new_script()).status_code == 202
        assert r.wait_edit()["edit"]["state"] == "done"
        assert len(rec.calls) == 1  # 고친 씬 하나만 새로
        assert speak(r.c, r.job_id, n=r.scene).status_code == 200
        (video_url, video_body), (speak_url, speak_body) = rec.calls
        assert speak_url == video_url  # /text-to-speech/<보이스>/with-timestamps?output_format=...
        assert speak_body["text"] == speech_of(SENTENCE) and video_body["text"] != speak_body["text"]
        strip = lambda b: {k: v for k, v in b.items() if k != "text"}  # noqa: E731
        assert strip(speak_body) == strip(video_body)
        assert video_body["voice_settings"]["stability"] == 0.7 and video_body["voice_settings"]["speed"] == 1.05
    finally:
        r.close()

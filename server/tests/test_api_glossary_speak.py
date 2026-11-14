"""나만의 용어 사전의 읽는 법 미리 듣기 (POST /api/glossary/speak): mock 서버와 자동 모드 서버(가짜 http 를 꽂은 ElevenLabsTTS). 실제 API 호출 없음."""

import json

import pytest
from fastapi.testclient import TestClient
# 자동 설정: 네트워크·렌더 차단, 가짜 키와 보이스, TTS 캐시는 tmp (진짜 음성 테스트와 같다)
from test_api_scene_edit_real import SECRETS, build_real, no_real_calls, usage_of  # noqa: F401  (fixture)
from test_edit_scene_real import FakeHttp, make_tts

from api.glossary_speak import MAX_TEXT_CHARS
from api.jobs import JobManager
from api.main import create_app
from api.settings import ApiSettings

SAY = "씨엔에스"
URL = "/api/glossary/speak"


def speak(c, text=SAY, **kw):
    return c.post(URL, json={"text": text}, **kw)


@pytest.fixture
def mock(tmp_path):
    settings = ApiSettings(_env_file=None, jobs_dir=tmp_path / "jobs", real_storage_dir=tmp_path / "real")
    with TestClient(create_app(settings, manager=JobManager(settings))) as c:
        c.settings = settings
        yield c


class Live:
    """자동 모드가 켜진 서버 (진짜 음성은 가짜 http)."""

    def __init__(self, tmp_path, **kw):
        self.http = FakeHttp()
        self.app, self.manager, self.settings, _ = build_real(tmp_path, self.http, **kw)
        self.tmp = tmp_path

    def __enter__(self):
        self.cm = TestClient(self.app)
        self.c = self.cm.__enter__()
        return self

    def __exit__(self, *a):
        self.cm.__exit__(*a)

    def reserved(self) -> int:
        return usage_of(self.settings).used()


# ---------------------------------------------------------------- mock 서버


def test_mock_server_returns_silent_wav_without_counting(mock):
    r = speak(mock)
    assert r.status_code == 200
    assert r.headers["content-type"] == "audio/wav" and r.content[:4] == b"RIFF"
    assert (r.headers["x-speak-mode"], r.headers["x-speak-cached"]) == ("mock", "0")
    assert r.headers["cache-control"] == "no-store"
    assert usage_of(mock.settings).used() == 0
    assert mock.get("/api/glossary").json()["glossary"] == {}  # 용어 사전을 바꾸지 않는다


@pytest.mark.parametrize("body, code, status", [
    ({"text": ""}, "bad_request", 400),
    ({"text": "   "}, "bad_request", 400),
    ({"text": 3}, "bad_request", 400),
    ({"text": "씨엔에스", "tts": "real"}, "bad_request", 400),  # 다른 필드는 거절 (진짜 음성을 요청으로 켤 수 없다)
    ({"text": "{씨엔에스}"}, "bad_request", 400),
    ({"text": "가" * (MAX_TEXT_CHARS + 1)}, "speak_too_long", 413),
])  # fmt: skip
def test_bad_bodies(mock, body, code, status):
    r = mock.post(URL, json=body)
    assert (r.status_code, r.json()["error"]) == (status, code)


def test_query_and_content_type(mock):
    assert mock.post(URL + "?tts=real", json={"text": SAY}).json()["error"] == "unsupported_param"
    assert mock.post(URL, content=json.dumps({"text": SAY})).json()["error"] == "bad_request"


def test_rate_limit_is_shared_with_sentence_preview(tmp_path):
    settings = ApiSettings(_env_file=None, jobs_dir=tmp_path / "jobs", speak_rate_per_min=2)
    with TestClient(create_app(settings, manager=JobManager(settings))) as c:
        assert [speak(c).status_code for _ in range(3)] == [200, 200, 429]
        assert speak(c).json()["error"] == "rate_limited"


# ---------------------------------------------------------------- 자동 모드 서버 (진짜 음성)


def test_real_voice_calls_once_per_text_and_charges_the_daily_counter(tmp_path):
    with Live(tmp_path) as s:
        r = speak(s.c)
        assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg"
        assert (r.headers["x-speak-mode"], r.headers["x-speak-cached"]) == ("real", "0")
        assert s.http.texts == [SAY] and s.reserved() == len(SAY)
        assert usage_of(s.settings).starts() == 0  # 하루 시작 횟수에는 세지 않는다

        again = speak(s.c)  # 같은 글: 캐시, 호출·차감 없음
        assert again.status_code == 200 and again.headers["x-speak-cached"] == "1" and again.content == r.content
        assert s.http.texts == [SAY] and s.reserved() == len(SAY)


def test_daily_cap_refuses_without_calling(tmp_path):
    with Live(tmp_path, real_daily_chars=3) as s:
        r = speak(s.c)
        assert (r.status_code, r.json()["error"]) == (400, "estimate_exceeded")
        assert r.json()["exceeded"] == ["daily_chars_exceeded"]
        assert s.http.texts == [] and s.reserved() == 0


def test_failure_after_sending_keeps_the_reservation(tmp_path):
    with Live(tmp_path) as s:
        def fail(url, headers, body):
            s.http.texts.append(json.loads(body)["text"])
            return 500, b'{"detail": "boom"}'

        s.manager.tts_fn = lambda deck: make_tts(s.tmp, fail)
        r = speak(s.c)
        assert (r.status_code, r.json()["error"]) == (502, "speak_failed")
        assert s.reserved() == len(SAY)  # 보낸 뒤 실패는 환불하지 않는다 (문장 미리듣기와 같다)


def test_missing_voice_calls_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("ELEVENLABS_DEFAULT_VOICE_ID", "")
    with Live(tmp_path) as s:
        r = speak(s.c)
        assert (r.status_code, r.json()["error"]) == (503, "real_not_configured")
        assert s.http.texts == [] and s.reserved() == 0


def test_no_secrets_or_text_in_responses_or_records(tmp_path, caplog):
    with Live(tmp_path) as s:
        r = speak(s.c)
        out = json.dumps(dict(r.headers), ensure_ascii=False)
        records = "".join(p.read_text(encoding="utf-8") for p in s.settings.resolved_real_dir().rglob("*.json"))
        for x in (*SECRETS, SAY):
            assert x not in out and x not in caplog.text and x not in records

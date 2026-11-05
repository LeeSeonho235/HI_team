"""웹 읽는 법 수정, 진짜 음성 영상 (WEB_REAL_AUTO 가 켜진 서버): 가짜 http 를 꽂은 ElevenLabsTTS 와 가짜 렌더러만. 실제 API 호출 없음.
'십일랩스'처럼 잘못 읽힌 진짜 영상을 고치는 경우: 그 낱말이 든 씬만 ElevenLabs 로 다시 보내고, 그 글자만큼만 하루 카운터에 예약한다.
"""

import json
import time
from functools import partial

import pytest
from fastapi.testclient import TestClient
from test_api_scene_edit import EditRender
from test_api_scene_edit_real import (  # noqa: F401  (no_real_calls 는 autouse 픽스처)
    GOOD,
    TOKEN,
    VOICE,
    make_real,
    mock_deck_job,
    no_real_calls,
    usage_of,
)
from test_edit_scene_real import FakeHttp, make_tts

from api.jobs import JobManager
from api.main import create_app
from api.settings import ApiSettings
from media.cues import parse_markers
from media.speech import GLOSSARY_FILE, build_lexicon, check_glossary, to_speech
from pipeline.edit_scene import apply_glossary_edit, apply_scene_edit

pytestmark = pytest.mark.skipif(not GOOD.exists(), reason="samples/ missing")
READING = "새로등록한읽는법"


class RealEnv:
    def __init__(self, tmp_path, **kw):
        job_id = mock_deck_job(tmp_path)
        make_real(tmp_path / "jobs" / job_id, tmp_path, "deck")
        self.http = FakeHttp()
        settings = ApiSettings(_env_file=None, jobs_dir=tmp_path / "jobs", upload_rate_per_min=0, real_storage_dir=tmp_path / "real",
                               web_allow_real=True, web_admin_token=TOKEN, web_real_auto=True, **kw)  # fmt: skip
        self.render = EditRender()
        r = {"render": self.render, "probe": self.render.probe, "concat": self.render.concat}
        self.manager = JobManager(settings, edit_fn=partial(apply_scene_edit, **r), glossary_fn=partial(apply_glossary_edit, **r),
                                  tts_fn=lambda deck: make_tts(tmp_path, self.http))  # fmt: skip
        self.settings, self.job_id = settings, job_id
        self.dir = settings.resolved_jobs_dir() / job_id
        self.url = f"/api/jobs/{job_id}/pronunciation"
        self.c = TestClient(create_app(settings, manager=self.manager))
        self.c.__enter__()

    def close(self):
        assert self.manager.wait_idle()
        self.c.__exit__(None, None, None)

    def word(self) -> str:
        unsure = self.c.get(self.url).json()["unsure"]
        assert unsure
        return unsure[0]["word"]

    def expected_speech(self, word: str, scenes: list[int]) -> list[str]:
        lex = build_lexicon(check_glossary({"words": {word: READING}}))
        cur = json.loads((self.dir / "3_script" / "scenes.json").read_text(encoding="utf-8"))["scenes"]
        return [to_speech(parse_markers(cur[n - 1]["script"]), lexicon=lex).text for n in scenes]

    def wait_edit(self, timeout=30):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            body = self.c.get(f"/api/jobs/{self.job_id}").json()
            if (body.get("edit") or {}).get("state") in ("done", "failed") and body["state"] in ("done", "failed"):
                return body
            time.sleep(0.02)
        raise AssertionError(f"timeout: {body}")


@pytest.fixture
def real(tmp_path):
    env = RealEnv(tmp_path)
    yield env
    env.close()


def test_check_counts_new_chars_without_calling(real):
    word = real.word()
    body = real.c.post(real.url + "/check", json={"entries": {word: READING}}).json()
    speech = real.expected_speech(word, body["scenes"])
    assert body["tts"] == {"mode": "real", "new_chars": sum(map(len, speech)), "exceeded": []}
    assert real.http.texts == [] and usage_of(real.settings).used() == 0 and not (real.dir / GLOSSARY_FILE).exists()


def test_real_reading_fix_sends_only_scenes_with_the_word_and_reserves_their_chars(real):
    word = real.word()
    res = real.c.post(real.url, json={"entries": {word: READING}})
    assert res.status_code == 202
    scenes = res.json()["scenes"]
    body = real.wait_edit()
    assert body["edit"] == {"state": "done", "scene": None, "error": None}
    speech = real.expected_speech(word, scenes)
    assert real.http.texts == speech  # 그 낱말이 든 씬만 ElevenLabs 로 (나머지는 캐시)
    assert all(READING in t and word not in t for t in real.http.texts)
    assert usage_of(real.settings).used() == sum(map(len, speech))
    entry = json.loads((real.dir / "edits" / "history.json").read_text(encoding="utf-8"))["edits"][-1]
    assert entry["kind"] == "glossary" and entry["tts_mode"] == "real" and entry["speech_chars_new"] == sum(map(len, speech))
    assert VOICE not in json.dumps(real.c.get(real.url).json())  # 보이스 ID 는 나가지 않는다


def test_over_the_edit_limit_is_refused_without_calling_or_saving(tmp_path):
    env = RealEnv(tmp_path, real_edit_max_chars=1)
    try:
        res = env.c.post(env.url, json={"entries": {env.word(): READING}})
        assert res.status_code == 400 and res.json()["error"] == "edit_chars_exceeded"
        assert env.http.texts == [] and usage_of(env.settings).used() == 0 and not (env.dir / GLOSSARY_FILE).exists()
    finally:
        env.close()

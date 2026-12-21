"""영어 자막 (api/translate.py). 가짜 렌더러와 가짜 번역기만 쓴다 (실제 Claude 호출 없음)."""

import pytest
from fastapi.testclient import TestClient
from test_api import GOOD
from test_api_scene_edit import no_real_calls  # noqa: F401
from test_api_scene_edit_doc import build_doc
from test_api_subtitles_files import deck_job, doc_job

from api import translate
from api.uploads import ApiError

pytestmark = pytest.mark.skipif(not GOOD.exists(), reason="samples/ missing")


def test_parse_vtt():
    text = "WEBVTT\n\n00:00:01.000 --> 00:00:02.500\n안녕하세요\n두 줄\n\nbad block\n\n00:01:00.000 --> 00:01:00.000\n길이 0\n"
    assert translate.parse_vtt(text) == [{"start_ms": 1000, "end_ms": 2500, "text": "안녕하세요 두 줄"}]


@pytest.mark.parametrize("flow", ["deck", "doc"])
def test_translate_writes_en_files_and_reuses_them(tmp_path, flow):
    app, manager, _, _ = build_doc(tmp_path)
    with TestClient(app) as c:
        job_id, _ = (deck_job if flow == "deck" else doc_job)(c, manager, "burn")
        assert c.get(f"/api/jobs/{job_id}/lectures/1/translation/en").json()["error"] == "translation_not_found"
        r = c.post(f"/api/jobs/{job_id}/lectures/1/translate", json={"lang": "en"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["lang"] == "en" and body["cues"] and all(x["text"].startswith("[EN] ") for x in body["cues"])  # mock 번역
        assert all(x["end"] > x["start"] for x in body["cues"])
        ko = c.get(f"/api/jobs/{job_id}/lectures/1/subtitles.vtt").text
        assert len(translate.parse_vtt(ko)) == len(body["cues"])  # 줄 수·시각은 한국어 자막 그대로
        vtt = c.get(body["vtt_url"])
        assert vtt.status_code == 200 and vtt.text.startswith("WEBVTT") and "[EN]" in vtt.text
        srt = c.get(body["srt_url"])
        assert srt.status_code == 200 and "attachment" in srt.headers["content-disposition"] and "lecture_1.en.srt" in srt.headers["content-disposition"]
        assert c.get(f"/api/jobs/{job_id}/lectures/1/translation/en").json()["cues"] == body["cues"]


def test_bad_bodies_and_missing_subtitles(tmp_path):
    app, manager, _, _ = build_doc(tmp_path)
    with TestClient(app) as c:
        job_id, _ = deck_job(c, manager)  # 자막 끔: 번역할 한국어 자막이 없다
        assert c.post(f"/api/jobs/{job_id}/lectures/1/translate", json={"lang": "en"}).json()["error"] == "subtitles_not_found"
        for bad in ({"lang": "ja"}, {}, {"lang": "en", "x": 1}, ["en"]):
            assert c.post(f"/api/jobs/{job_id}/lectures/1/translate", json=bad).json()["error"] == "bad_lang"
        assert c.get(f"/api/jobs/{job_id}/lectures/1/subtitles.en.vtt").json()["error"] == "subtitles_not_found"
        assert c.get(f"/api/jobs/{job_id}/lectures/1/subtitles.fr.vtt").json()["error"] == "subtitles_not_found"


class FakeLLM:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), 0

    def generate_json(self, system, prompt, schema):
        self.calls += 1
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return schema.model_validate(r)


def test_llm_translator_checks_line_numbers_and_retries_once():
    ok = {"items": [{"i": 0, "text": "Hello"}, {"i": 1, "text": "World"}]}
    llm = FakeLLM([{"items": [{"i": 0, "text": "Hello"}]}, ok])  # 첫 답은 줄이 빠졌다
    assert translate.llm_translator(llm)(["안녕", "세상"]) == ["Hello", "World"] and llm.calls == 2
    llm = FakeLLM([ValueError("x"), ValueError("y")])
    with pytest.raises(ApiError) as e:
        translate.llm_translator(llm)(["안녕"])
    assert e.value.code == "translate_failed" and llm.calls == 2


def test_long_english_line_is_split_for_files():
    assert translate._lines("short") == ["short"]
    parts = translate._lines("This is a fairly long English subtitle line that should wrap nicely")
    assert len(parts) == 2 and " ".join(parts) == "This is a fairly long English subtitle line that should wrap nicely"

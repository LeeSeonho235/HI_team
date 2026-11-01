"""웹의 자막 선택 (흐름 A 업로드 form 의 subtitles). FastAPI TestClient + 가짜 렌더러만 쓴다. 실제 API·실제 렌더 호출 없음.
고르지 않으면(또는 off) 실행 인자와 job.json, 결과가 자막 전과 같아야 한다."""

import json
from functools import partial

import pytest
from fastapi.testclient import TestClient
from test_api import GOOD, FakeRender, make, no_network, wait_state  # noqa: F401

from api import subtitles
from api.uploads import ERROR_MESSAGES, STATUS_CODES
from pipeline.deck_to_video import run_deck_to_video

pytestmark = pytest.mark.skipif(not GOOD.exists(), reason="samples/ missing")


class Spy:
    """run_fn 자리: 받은 인자를 적고 가짜 렌더러로 진짜 파이프라인(mock)을 끝까지 돌린다."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        render = FakeRender()
        self.run = partial(run_deck_to_video, render=render, probe=render.probe, concat=render.concat)

    def __call__(self, pptx, out, **kw):
        self.calls.append(kw)
        return self.run(pptx, out, **kw)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def job_dirs(tmp_path):
    root = tmp_path / "jobs"
    return sorted(p.name for p in root.iterdir()) if root.is_dir() else []


def post(c, form=None, **kw):
    """PPT 업로드 + form 필드 (test_api.upload 의 data 는 파일 바이트라 form 은 따로 보낸다)."""
    return c.post("/api/jobs", files={"file": ("deck.pptx", GOOD.read_bytes(), "application/octet-stream")}, data=form, **kw)


def run_upload(tmp_path, data=None):
    spy = Spy()
    app, manager, _ = make(tmp_path, spy)
    with TestClient(app) as c:
        r = post(c, data)
        assert r.status_code == 202, r.text
        assert set(r.json()) == {"job_id", "state"}
        job_id = r.json()["job_id"]
        done = wait_state(c, job_id, ("done", "failed"))
        assert manager.wait_idle()
    assert done["state"] == "done"
    return spy, tmp_path / "jobs" / job_id, done


# ---------------------------------------------------------------- 고르지 않으면 자막 전과 같다


@pytest.mark.parametrize("data", [None, {"subtitles": "off"}])
def test_no_choice_or_off_keeps_args_meta_and_result_as_before(tmp_path, data):
    spy, d, done = run_upload(tmp_path, data)
    [kw] = spy.calls
    assert "subtitles" not in kw  # 인자를 넘기지 않는다 (파이프라인 기본 off, 재사용 키도 그대로)
    assert set(read(d / "job.json")) == {"display_name", "created_at"}
    res = read(d / "deck_result.json")
    assert all("subtitles" not in lec for lec in res["lectures"])
    assert not list((d / "4_lecture").glob("*.srt")) and not list((d / "4_lecture").glob("*.vtt"))
    assert "subtitles" not in json.dumps(done)


# ---------------------------------------------------------------- 고르면 mock 실행에 넘기고 job.json 에 남긴다


@pytest.mark.parametrize("mode", ["file", "burn"])
def test_choice_is_saved_and_passed_to_the_mock_run(tmp_path, mode):
    spy, d, _ = run_upload(tmp_path, {"subtitles": mode})
    [kw] = spy.calls
    assert kw["subtitles"] == mode
    assert kw["llm_mode"] == "mock" and kw["tts_mode"] == "mock" and kw["voice"] is None  # 나머지는 그대로 고정
    assert kw["settings"].anthropic_api_key is None and kw["settings"].elevenlabs_api_key is None
    meta = read(d / "job.json")
    assert set(meta) == {"display_name", "created_at", "subtitles"} and meta["subtitles"] == mode
    lectures = read(d / "deck_result.json")["lectures"]
    assert lectures and all(set(lec["subtitles"]) == {"srt", "vtt"} for lec in lectures)
    for i in range(1, len(lectures) + 1):
        assert (d / "4_lecture" / f"lecture_{i}.srt").is_file()
        assert (d / "4_lecture" / f"lecture_{i}.vtt").read_text(encoding="utf-8").startswith("WEBVTT")


# ---------------------------------------------------------------- 잘못된 값은 작업을 만들지 않고 거절


@pytest.mark.parametrize("value", ["", "on", "FILE", "burn ", "real", "srt"])
def test_bad_value_is_rejected(tmp_path, value):
    spy = Spy()
    app, manager, _ = make(tmp_path, spy)
    with TestClient(app) as c:
        r = post(c, {"subtitles": value})
        assert r.status_code == 400 and r.json() == {"error": "bad_subtitles", "message": ERROR_MESSAGES["bad_subtitles"]}
    assert job_dirs(tmp_path) == [] and spy.calls == [] and manager.running_count() == 0


def test_twice_file_part_and_other_fields_are_rejected(tmp_path):
    spy = Spy()
    app, manager, _ = make(tmp_path, spy)
    pptx = ("deck.pptx", GOOD.read_bytes(), "application/octet-stream")
    with TestClient(app) as c:
        r = c.post("/api/jobs", files=[("file", pptx), ("subtitles", (None, "file")), ("subtitles", (None, "burn"))])
        assert r.status_code == 400 and r.json()["error"] == "unsupported_param"
        r = c.post("/api/jobs", files=[("file", pptx), ("subtitles", ("s.txt", b"file", "text/plain"))])
        assert r.status_code == 400 and r.json()["error"] == "bad_form"
        for extra in ({"llm": "real"}, {"tts": "real"}, {"voice": "v"}, {"style": "explainer"}):  # 자막과 같이 와도 다른 필드는 그대로 거절
            r = post(c, {"subtitles": "file", **extra})
            assert r.status_code == 400 and r.json()["error"] == "unsupported_param"
        r = post(c, params={"subtitles": "file"})  # 쿼리는 자막이라도 받지 않는다
        assert r.status_code == 400 and r.json()["error"] == "unsupported_param"
    assert job_dirs(tmp_path) == [] and spy.calls == [] and manager.running_count() == 0


def test_doc_upload_does_not_take_subtitles(tmp_path):  # 흐름 B 는 목차 확인에서 고른다 (다음 단계). 문서 업로드 form 은 그대로
    app, _, _ = make(tmp_path)
    with TestClient(app) as c:
        r = c.post("/api/doc-jobs", data={"topic": "x", "subtitles": "file"})
        assert r.status_code == 400 and r.json()["error"] == "unsupported_param"
    assert job_dirs(tmp_path) == []


# ---------------------------------------------------------------- 모듈과 오류 코드


def test_error_code_is_registered():
    assert STATUS_CODES["bad_subtitles"] == 400 and ERROR_MESSAGES["bad_subtitles"]


@pytest.mark.parametrize(
    ("meta", "expected"),
    [
        ({}, {}),
        ({"subtitles": "off"}, {}),
        ({"subtitles": "file"}, {"subtitles": "file"}),
        ({"subtitles": "burn"}, {"subtitles": "burn"}),
        ({"subtitles": "real"}, {}),  # job.json 은 서버만 쓰지만 목록 밖 값이면 넘기지 않는다
        ({"subtitles": None}, {}),
        ({"subtitles": ["file"]}, {}),
        ({"mode": "real", "real": {"source": "x"}}, {}),  # 흐름 A 진짜 작업의 job.json 모양: 자막 기록이 없다
    ],
)
def test_run_kwargs(meta, expected):
    assert subtitles.run_kwargs(meta) == expected


def test_meta_is_empty_for_off():
    assert subtitles.meta("off") == {} and subtitles.meta("file") == {"subtitles": "file"}

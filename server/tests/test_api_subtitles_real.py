"""웹의 자막 선택: 흐름 B 승인의 선택 본문, 그리고 진짜 실행의 자막은 서버가 burn 으로 고정하는 것 (흐름 A·B).
test_api_real.py 의 가짜 실행기(진짜 dry-run + mock 으로 끝까지)와 가짜 렌더러만 쓴다. 네트워크 함수는 부르면 실패하게 막혀 있어 진짜 Claude·ElevenLabs 호출은 없다."""

import json

import pytest
from fastapi.testclient import TestClient
from test_api import GOOD
from test_api_doc import MD, review_job
from test_api_real import HDR, build, estimate, no_network, read, real_approve, wait_done  # noqa: F401

from api import subtitles
from api.uploads import ApiError, ERROR_MESSAGES

pytestmark = pytest.mark.skipif(not MD.exists() or not GOOD.exists(), reason="samples/ missing")


def approve(c, job_id, body=None, **kw):
    if body is None:
        return c.post(f"/api/jobs/{job_id}/approve", **kw)
    return c.post(f"/api/jobs/{job_id}/approve", json=body, **kw)


def subtitle_files(lecture_dir):
    return sorted(p.name for p in lecture_dir.glob("*") if p.suffix in (".srt", ".vtt"))


def video_kw(e):
    [kw] = [k for k in e.video.calls if not k.get("dry_run")]
    return kw


# ---------------------------------------------------------------- 흐름 B: 본문 없음, {}, off 는 자막 전과 같다


@pytest.mark.parametrize("body", [None, {}, {"subtitles": "off"}])
def test_approve_without_choice_is_unchanged(tmp_path, body):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        meta_before = (e.root / job_id / "job.json").read_bytes()
        r = approve(c, job_id, body)
        assert r.status_code == 202 and r.json() == {"job_id": job_id, "state": "running"}
        done = wait_done(c, job_id)
        assert e.manager.wait_idle()
    assert done["state"] == "done" and done["mode"] == "mock"
    kw = video_kw(e)
    assert "subtitles" not in kw  # 인자를 넘기지 않는다 (재사용 키도 그대로)
    assert (e.root / job_id / "job.json").read_bytes() == meta_before
    res = read(e.root / job_id / "video" / "video_result.json")
    assert all("subtitles" not in lec for lec in res["lectures"]) and res["pptx"]["slides"] > 0
    assert subtitle_files(e.root / job_id / "video" / "3_lecture") == []
    assert "subtitles" not in json.dumps(done)


# ---------------------------------------------------------------- 흐름 B: 고르면 mock 실행에 넘기고 job.json 에 남긴다


@pytest.mark.parametrize("mode", ["file", "burn"])
def test_approve_with_choice_passes_it_to_the_mock_run(tmp_path, mode):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        meta_before = read(e.root / job_id / "job.json")
        r = approve(c, job_id, {"subtitles": mode}, headers=HDR)  # 관리자 토큰이 있어도 승인은 mock
        assert r.status_code == 202 and r.json() == {"job_id": job_id, "state": "running"}
        done = wait_done(c, job_id)
        assert e.manager.wait_idle()
    assert done["state"] == "done" and done["mode"] == "mock" and done["result"]["mode"] == {"llm": "mock", "tts": "mock"}
    kw = video_kw(e)
    assert kw["subtitles"] == mode
    assert kw["llm_mode"] == "mock" and kw["tts_mode"] == "mock" and kw["voice"] is None and kw["yes"] is False
    assert "confirm" not in kw and "max_scenes" not in kw and not kw.get("allow_length_warning", False)
    assert kw["settings"].anthropic_api_key is None and kw["settings"].elevenlabs_api_key is None
    assert read(e.root / job_id / "job.json") == {**meta_before, "subtitles": mode}
    lectures = read(e.root / job_id / "video" / "video_result.json")["lectures"]
    assert lectures and all(set(lec["subtitles"]) == {"srt", "vtt"} for lec in lectures)
    names = subtitle_files(e.root / job_id / "video" / "3_lecture")
    assert names == sorted(f"lecture_{i}.{ext}" for i in range(1, len(lectures) + 1) for ext in ("srt", "vtt"))
    assert e.video.real_runs == [] and not (tmp_path / "real").exists()


# ---------------------------------------------------------------- 흐름 B: 잘못된 본문은 승인하지 않는다 (review 그대로)


@pytest.mark.parametrize(
    ("kw", "code"),
    [
        ({"json": {"subtitles": "on"}}, "bad_subtitles"),
        ({"json": {"subtitles": "FILE"}}, "bad_subtitles"),
        ({"json": {"subtitles": 1}}, "bad_subtitles"),
        ({"json": {"subtitles": None}}, "bad_subtitles"),
        ({"json": {"subtitles": ["file"]}}, "bad_subtitles"),
        ({"json": {"llm": "real"}}, "unsupported_param"),
        ({"json": {"subtitles": "file", "tts": "real"}}, "unsupported_param"),
        ({"json": {"subtitles": "file", "voice": "v"}}, "unsupported_param"),
        ({"json": []}, "bad_request"),
        ({"json": "file"}, "bad_request"),
        ({"content": b"not json", "headers": {"Content-Type": "application/json"}}, "bad_request"),
        ({"content": b'{"subtitles": "file"}', "headers": {"Content-Type": "text/plain"}}, "bad_request"),
        ({"content": b"\xff\xfe", "headers": {"Content-Type": "application/json"}}, "bad_request"),
        ({"json": {"subtitles": "file"}, "params": {"subtitles": "file"}}, "unsupported_param"),  # 쿼리는 계속 거절
    ],
)
def test_bad_approve_body_keeps_review(tmp_path, kw, code):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        meta_before = (e.root / job_id / "job.json").read_bytes()
        r = c.post(f"/api/jobs/{job_id}/approve", **kw)
        assert r.status_code == 400 and r.json() == {"error": code, "message": ERROR_MESSAGES[code]}
        assert c.get(f"/api/jobs/{job_id}").json()["state"] == "review"
        assert (e.root / job_id / "job.json").read_bytes() == meta_before
        assert e.video.calls == []
        assert approve(c, job_id).status_code == 202  # 그대로 다시 승인할 수 있다
        assert wait_done(c, job_id)["state"] == "done" and e.manager.wait_idle()


# ---------------------------------------------------------------- 흐름 B: 1KB 를 넘는 본문은 approve_body_too_large (413)

PAD = b'{"subtitles": "burn"}'
JSON_HDR = {"Content-Type": "application/json"}


def padded(size, head=PAD):
    return head + b" " * (size - len(head))  # 뒤 공백은 JSON 으로 그대로 읽힌다


@pytest.mark.parametrize(
    "kw",
    [
        {"content": padded(subtitles.APPROVE_MAX_BYTES + 1), "headers": JSON_HDR},  # 형식은 맞지만 1바이트 넘음
        {"content": b'{"subtitles": "' + b"x" * 2000 + b'"}', "headers": JSON_HDR},
        {"content": b"x" * 5000, "headers": {"Content-Type": "text/plain"}},  # 크면 형식은 보지 않는다
        {"content": (b"x" * 600 for _ in range(4)), "headers": JSON_HDR},  # Content-Length 없이 나눠 보내도 같다
    ],
)
def test_too_large_approve_body_keeps_review(tmp_path, kw):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        meta_before = (e.root / job_id / "job.json").read_bytes()
        r = c.post(f"/api/jobs/{job_id}/approve", **kw)
        assert r.status_code == 413
        assert r.json() == {"error": "approve_body_too_large", "message": "요청 내용이 너무 커요."}
        assert c.get(f"/api/jobs/{job_id}").json()["state"] == "review"
        assert (e.root / job_id / "job.json").read_bytes() == meta_before
        assert e.video.calls == []
        assert approve(c, job_id).status_code == 202  # 그대로 다시 승인할 수 있다
        assert wait_done(c, job_id)["state"] == "done" and e.manager.wait_idle()


def test_approve_body_at_the_limit_uses_the_usual_checks(tmp_path):
    """1KB 이하는 지금처럼: 형식이 맞으면 승인, 틀리면 기존 코드 (400)."""
    limit = subtitles.APPROVE_MAX_BYTES
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        for body, code in [
            (padded(limit, b"not json"), "bad_request"),
            (padded(limit, b'{"llm": "real"}'), "unsupported_param"),
            (padded(limit, b'{"subtitles": "on"}'), "bad_subtitles"),
        ]:
            r = c.post(f"/api/jobs/{job_id}/approve", content=body, headers=JSON_HDR)
            assert len(body) == limit and r.status_code == 400 and r.json()["error"] == code
        r = c.post(f"/api/jobs/{job_id}/approve", content=padded(limit), headers=JSON_HDR)
        assert r.status_code == 202
        assert wait_done(c, job_id)["state"] == "done" and e.manager.wait_idle()
    assert video_kw(e)["subtitles"] == "burn"


def test_too_large_body_is_checked_after_query_and_flow(tmp_path):
    big = {"content": b"x" * 5000, "headers": JSON_HDR}
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        r = c.post(f"/api/jobs/{job_id}/approve", params={"subtitles": "burn"}, **big)  # 쿼리 거절이 먼저
        assert r.status_code == 400 and r.json()["error"] == "unsupported_param"
        deck = post_deck(c).json()["job_id"]
        assert wait_done(c, deck)["state"] == "done" and e.manager.wait_idle()
        r = c.post(f"/api/jobs/{deck}/approve", **big)  # 흐름 확인이 먼저
        assert r.status_code == 409 and r.json()["error"] == "not_in_review"
        r = c.post(f"/api/jobs/{'0' * 32}/approve", **big)
        assert r.status_code == 404 and r.json()["error"] == "job_not_found"


def test_too_large_body_is_checked_after_rate_limit(tmp_path, monkeypatch):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        monkeypatch.setattr("api.main.RateLimiter.allow", lambda *_a, **_k: False)
        r = c.post(f"/api/jobs/{job_id}/approve", content=b"x" * 5000, headers=JSON_HDR)
        assert r.status_code == 429 and r.json()["error"] == "rate_limited"


def test_busy_rolls_back_the_choice(tmp_path, monkeypatch):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        meta_before = (e.root / job_id / "job.json").read_bytes()

        def busy(*_a, **_k):
            raise ApiError("busy")

        monkeypatch.setattr(e.manager, "start", busy)
        r = approve(c, job_id, {"subtitles": "file"})
        assert r.status_code == 429 and r.json()["error"] == "busy"
        assert c.get(f"/api/jobs/{job_id}").json()["state"] == "review"
        assert (e.root / job_id / "job.json").read_bytes() == meta_before  # 자막 기록도 되돌렸다
    assert e.video.calls == []


def test_deck_job_approve_with_body_is_still_not_in_review(tmp_path):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id = post_deck(c).json()["job_id"]
        assert wait_done(c, job_id)["state"] == "done" and e.manager.wait_idle()
        for body in ({"subtitles": "file"}, {"subtitles": "nope"}):  # 흐름 확인이 본문 검사보다 먼저
            r = approve(c, job_id, body)
            assert r.status_code == 409 and r.json()["error"] == "not_in_review"


# ---------------------------------------------------------------- 진짜 실행은 서버가 burn 으로 고정한다


def test_doc_real_ignores_a_recorded_choice(tmp_path):
    """real-approve 본문은 estimate_hash 하나만 받고, job.json 에 자막 기록이 있어도(정상 경로로는 생기지 않는다) 진짜 실행은 서버가 burn 으로 고정한다."""
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        h = estimate(c, job_id).json()["estimate_hash"]
        r = real_approve(c, job_id, h, subtitles="file")
        assert r.status_code == 400 and r.json()["error"] == "unsupported_param"
        path = e.root / job_id / "job.json"
        path.write_text(json.dumps({**read(path), "subtitles": "file"}, ensure_ascii=False), encoding="utf-8")
        h = estimate(c, job_id).json()["estimate_hash"]
        assert real_approve(c, job_id, h).status_code == 202
        done = wait_done(c, job_id)
        assert e.manager.wait_idle()
    assert done["state"] == "done" and done["mode"] == "real"
    [kw] = e.video.real_runs
    assert kw["subtitles"] == "burn"  # job.json 의 "file" 이 아니라 서버 고정값
    assert all(k["subtitles"] == "burn" for k in e.video.calls)  # 예상(dry-run)도 같은 값


def test_doc_mock_with_choice_cannot_continue_as_real(tmp_path):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        assert approve(c, job_id, {"subtitles": "file"}).status_code == 202
        assert wait_done(c, job_id)["state"] == "done" and e.manager.wait_idle()
        r = estimate(c, job_id)  # 승인한 문서 작업은 review 가 아니라 진짜 실행으로 이어 갈 수 없다
        assert r.status_code == 409 and r.json()["error"] == "not_in_review"
    assert e.video.real_runs == []


def post_deck(c, form=None):
    return c.post("/api/jobs", files={"file": ("deck.pptx", GOOD.read_bytes(), "application/octet-stream")}, data=form)


@pytest.mark.parametrize("mode", ["file", "burn"])
def test_deck_real_from_a_mock_job_with_subtitles_is_burn(tmp_path, mode):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        src = post_deck(c, {"subtitles": mode}).json()["job_id"]
        assert wait_done(c, src)["state"] == "done" and e.manager.wait_idle()
        src_before = read(e.root / src / "job.json")
        assert src_before["subtitles"] == mode and subtitle_files(e.root / src / "4_lecture")  # 원본(mock)은 자막이 있다
        q = estimate(c, src)
        assert q.status_code == 200, q.text
        r = real_approve(c, src, q.json()["estimate_hash"])
        assert r.status_code == 202, r.text
        new = r.json()["job_id"]
        done = wait_done(c, new)
        assert e.manager.wait_idle()
    assert done["state"] == "done" and done["mode"] == "real"
    [kw] = e.deck.real_runs
    assert kw["subtitles"] == "burn"  # 원본 mock 작업이 고른 값(file|burn)과 상관없이 서버 고정값
    dry = [k for k in e.deck.calls if k.get("dry_run")]
    assert dry and all(k["subtitles"] == "burn" for k in dry)  # 예상도 같은 값
    assert "subtitles" not in read(e.root / new / "job.json")
    assert read(e.root / src / "job.json") == {**src_before, "real_job": new}  # 원본의 자막 기록은 그대로


# ---------------------------------------------------------------- 모듈


def test_run_kwargs_is_burn_for_real():
    assert subtitles.run_kwargs({"subtitles": "file"}, real=True) == {"subtitles": "burn"}
    assert subtitles.run_kwargs({"subtitles": "off"}, real=True) == {"subtitles": "burn"}
    assert subtitles.run_kwargs({}, real=True) == {"subtitles": "burn"}
    assert subtitles.run_kwargs({"subtitles": "file"}) == {"subtitles": "file"}


@pytest.mark.parametrize(
    ("raw", "ctype", "expected"),
    [
        (b"", None, "off"),
        (b"", "text/plain", "off"),  # 본문이 없으면 Content-Type 은 보지 않는다
        (b"{}", "application/json", "off"),
        (b'{"subtitles": "off"}', "application/json", "off"),
        (b'{"subtitles": "file"}', "application/json; charset=utf-8", "file"),
        (b'{"subtitles": "burn"}', "Application/JSON", "burn"),
    ],
)
def test_approve_value(raw, ctype, expected):
    assert subtitles.approve_value(raw, ctype) == expected


@pytest.mark.parametrize(
    ("raw", "ctype", "code"),
    [
        (b'{"subtitles": "burn"}' + b" " * 1004, "application/json", "approve_body_too_large"),  # 1025 바이트
        (b"x" * 1025, "text/plain", "approve_body_too_large"),
        (b"x" * 1024, "application/json", "bad_request"),
        (b'{"subtitles": "burn"}' + b" " * 1003, "text/plain", "bad_request"),  # 1024 바이트: 지금처럼 형식 검사
    ],
)
def test_approve_value_size_limit(raw, ctype, code):
    with pytest.raises(ApiError) as err:
        subtitles.approve_value(raw, ctype)
    assert err.value.code == code
    assert err.value.status == (413 if code == "approve_body_too_large" else 400)
    assert ERROR_MESSAGES["approve_body_too_large"] == "요청 내용이 너무 커요."

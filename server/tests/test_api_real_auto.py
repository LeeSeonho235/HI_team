"""웹 자동 진짜 실행(WEB_REAL_AUTO): 업로드(흐름 A)와 목차 승인(흐름 B)이 사용자 확인 단계 없이 진짜 실행으로 이어진다.
가짜 run_fn·video_fn(진짜 dry-run + mock 으로 끝까지)과 가짜 렌더러만 쓴다. 진짜 Claude·ElevenLabs 호출 없음 (네트워크 함수는 부르면 실패)."""

import json
import logging
import threading

import pytest
from fastapi.testclient import TestClient
from test_api import GOOD, FakeRender, strings, upload, wait_state
from test_api_doc import MD, review_job
from test_api_real import EL_KEY, HDR, SECRETS, TOKEN, VOICE, build, estimate, no_network, read, tree, wait_done  # noqa: F401

from api import real_run

pytestmark = pytest.mark.skipif(not MD.exists() or not GOOD.exists(), reason="samples/ missing")

AUTO = {"web_real_auto": True}


def approve(c, job_id, **kw):
    return c.post(f"/api/jobs/{job_id}/approve", **kw)


def usage_file(e):
    return e.settings.resolved_real_dir() / f"usage-{e.usage.day()}.json"


# ---------------------------------------------------------------- 꺼짐: 지금 동작과 같다

def test_off_is_always_mock_and_leaves_no_trace_even_with_real_enabled(tmp_path, monkeypatch):
    e = build(tmp_path)  # WEB_ALLOW_REAL=1 과 토큰이 있어도 WEB_REAL_AUTO 가 없으면 꺼짐
    with TestClient(e.app) as c:
        assert "real_auto" not in c.get("/api/config").json()
        deck = upload(c).json()["job_id"]
        assert wait_done(c, deck)["result"]["mode"] == {"llm": "mock", "tts": "mock"}
        doc, _ = review_job(c)
        assert approve(c, doc).status_code == 202
        done = wait_done(c, doc)
        assert done["mode"] == "mock" and "exceeded" not in done and done["result"]["mode"] == {"llm": "mock", "tts": "mock"}
        assert e.manager.wait_idle()
    for kw in e.deck.calls + e.video.calls:
        assert kw["llm_mode"] == "mock" and kw["tts_mode"] == "mock" and not kw.get("dry_run")
    assert e.deck.real_runs == [] and e.video.real_runs == [] and not (tmp_path / "real").exists()
    for job_id in (deck, doc):
        meta = read(e.root / job_id / "job.json")
        assert "mode" not in meta and "real" not in meta and "real_exceeded" not in meta


def test_switch_without_allow_real_or_token_stays_off(tmp_path, monkeypatch):
    for env in ({"WEB_ALLOW_REAL": "0"}, {"WEB_ADMIN_TOKEN": ""}):
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        e = build(tmp_path / next(iter(env)), **AUTO)
        assert e.settings.web_real_auto is True and e.settings.real_auto_enabled() is False
        with TestClient(e.app) as c:
            assert "real_auto" not in c.get("/api/config").json()
            job_id = upload(c).json()["job_id"]
            assert wait_done(c, job_id)["result"]["mode"] == {"llm": "mock", "tts": "mock"}
            assert e.manager.wait_idle() and e.deck.real_runs == []
        monkeypatch.undo()


@pytest.mark.parametrize("query", ["real_auto=1", "auto=1", "real=1", "llm=real"])
def test_request_cannot_turn_it_on(tmp_path, query):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        doc, _ = review_job(c)
        assert e.manager.wait_idle()
        key = query.split("=")[0]
        for r in (upload(c, params={key: "1"}), approve(c, doc, params={key: "1"})):
            assert r.status_code == 400 and r.json()["error"] == "unsupported_param"
        r = c.post("/api/jobs", files=[("file", ("deck.pptx", GOOD.read_bytes())), (key, (None, "1"))], headers={**HDR, "X-Real-Auto": "1"})
        assert r.status_code == 400 and r.json()["error"] == "unsupported_param"
        r = approve(c, doc, json={"real_auto": True}, headers={"X-Real-Auto": "1"})
        assert r.status_code >= 400
        assert c.get(f"/api/jobs/{doc}").json()["state"] == "review"
        assert e.deck.calls == [] and e.video.real_runs == [] and not (tmp_path / "real").exists()
        assert e.manager.wait_idle()


# ---------------------------------------------------------------- 켜짐: 문서 흐름 (목차 승인 = 진짜 실행)

def test_doc_approve_runs_real_with_the_confirm_path_and_no_admin_code(tmp_path):
    e = build(tmp_path, **AUTO)
    with TestClient(e.app) as c:
        cfg = c.get("/api/config").json()
        assert cfg["real_auto"] == {"max_chars": 2500, "max_scenes": 12} and cfg["mode"] == "mock"
        assert not any(s in json.dumps(cfg) for s in SECRETS)
        job_id, _ = review_job(c)
        r = approve(c, job_id)  # 관리자 헤더도 해시도 없다
        assert r.status_code == 202 and r.json() == {"job_id": job_id, "state": "running", "mode": "real"}
        done = wait_done(c, job_id)
        assert done["state"] == "done" and done["mode"] == "real"
        assert e.manager.wait_idle()
    [kw] = e.video.real_runs
    assert kw["llm_mode"] == "real" and kw["tts_mode"] == "real" and kw["voice"] == VOICE and kw["yes"] is False and callable(kw["confirm"])
    assert kw["max_scenes"] == 12 and kw["max_chars"] == 2500 and kw["allow_length_warning"] is True and kw["dry_run"] is False
    assert len(e.video.confirmed) == 1  # 파이프라인의 확인 단계가 불렸다
    reserve = read(e.root / job_id / "job.json")["real"]["reserved_chars"]
    data = read(usage_file(e))
    assert data["jobs"] == {job_id: reserve} and data["starts"] == 1


def test_doc_approve_busy_rolls_back_without_using_a_start(tmp_path):
    gate = threading.Event()
    e = build(tmp_path, render=FakeRender(gate=gate), **AUTO)
    with TestClient(e.app) as c:
        a, _ = review_job(c)
        b, _ = review_job(c)
        assert approve(c, a).status_code == 202  # 슬롯 하나를 쓰고 있다
        r = approve(c, b)
        assert r.status_code == 429 and r.json()["error"] == "busy"
        assert c.get(f"/api/jobs/{b}").json()["state"] == "review" and read(usage_file(e))["starts"] == 1 and len(e.video.real_runs) == 1
        gate.set()
        assert wait_state(c, a, {"done", "failed"})["state"] == "done"
        assert approve(c, b).status_code == 202 and wait_state(c, b, {"done", "failed"})["state"] == "done"
        assert read(usage_file(e))["starts"] == 2
        assert approve(c, b).status_code == 409  # 같은 작업은 두 번 시작하지 않는다
        assert e.manager.wait_idle()


@pytest.mark.parametrize(
    ("kw", "code"),
    [({"real_max_scenes": 1}, "max_scenes_exceeded"), ({"real_max_chars": 10}, "max_chars_exceeded"),
     ({"real_daily_chars": 10}, "daily_chars_exceeded")],
)  # fmt: skip
def test_doc_limits_stop_before_any_call_and_hide_the_daily_numbers(tmp_path, kw, code):
    e = build(tmp_path, **AUTO, **kw)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        before = tree(e.root / job_id)
        r = approve(c, job_id)
        body = r.json()
        assert r.status_code == 400 and body["error"] == "estimate_exceeded" and code in body["exceeded"]
        assert "daily" not in body["estimate"] and body["estimate"]["scenes"] >= 1  # 하루 사용량과 상한은 공개 응답에 없다
        assert "daily" not in r.text.replace("daily_chars_exceeded", "").replace("daily_jobs_exceeded", "")
        assert c.get(f"/api/jobs/{job_id}").json()["state"] == "review" and tree(e.root / job_id) == before
        assert e.video.real_runs == [] and not usage_file(e).exists()  # 호출 0회, 예약 0
        assert e.manager.wait_idle()


def test_daily_job_count_is_counted_per_start_and_failures_do_not_refund_it(tmp_path):
    e = build(tmp_path, fail="before", real_daily_jobs=2, **AUTO)
    with TestClient(e.app) as c:
        for _ in range(2):
            job_id, _ = review_job(c)
            assert approve(c, job_id).status_code == 202
            assert wait_state(c, job_id, {"failed"})["state"] == "failed"
            assert e.manager.wait_idle()
        data = read(usage_file(e))
        assert data["starts"] == 2 and data["jobs"] == {} and e.usage.used() == 0  # 글자는 환불, 횟수는 그대로
        third, _ = review_job(c)
        r = approve(c, third)
        assert r.status_code == 400 and r.json()["exceeded"] == ["daily_jobs_exceeded"] and "estimate" not in r.json()
        assert c.get(f"/api/jobs/{third}").json()["state"] == "review" and len(e.video.real_runs) == 2
        assert e.manager.wait_idle()


# ---------------------------------------------------------------- 켜짐: PPT 흐름 (업로드에서 바로 진짜)

def test_upload_goes_straight_to_real_without_a_mock_run(tmp_path):
    e = build(tmp_path, **AUTO)
    with TestClient(e.app) as c:
        r = upload(c)
        assert r.status_code == 202 and r.json()["state"] == "pending"
        job_id = r.json()["job_id"]
        done = wait_done(c, job_id)
        assert done["state"] == "done" and done["mode"] == "real" and done["flow"] == "deck"
        assert e.manager.wait_idle()
        assert [j["mode"] for j in c.get("/api/jobs").json()["jobs"]] == ["real"]  # mock 작업이 따로 생기지 않는다
    [kw] = e.deck.real_runs
    assert kw["llm_mode"] == "real" and kw["tts_mode"] == "real" and kw["voice"] == VOICE and kw["yes"] is False and callable(kw["confirm"])
    assert kw["max_scenes"] == 12 and kw["max_chars"] == 2500 and kw["style"] == "explainer" and kw["subtitles"] == "burn"
    assert "llm" not in kw and "tts" not in kw
    assert [k["llm_mode"] for k in e.deck.calls if not k.get("dry_run")] == ["real"]  # mock 실행은 없다
    assert len(e.deck.confirmed) == 1
    meta = read(e.root / job_id / "job.json")
    assert meta["mode"] == "real" and set(meta["real"]) == {"reserved_chars", "hash8"}
    data = read(usage_file(e))
    assert data["jobs"] == {job_id: meta["real"]["reserved_chars"]} and data["starts"] == 1


@pytest.mark.parametrize(
    ("kw", "code"),
    [({"real_max_scenes": 1}, "max_scenes_exceeded"), ({"real_max_chars": 1}, "max_chars_exceeded"),
     ({"real_daily_chars": 1}, "daily_chars_exceeded")],
)  # fmt: skip
def test_upload_over_the_limits_fails_the_job_with_estimate_exceeded_and_zero_calls(tmp_path, kw, code):
    e = build(tmp_path, **AUTO, **kw)
    with TestClient(e.app) as c:
        job_id = upload(c).json()["job_id"]
        body = wait_state(c, job_id, {"failed"})
        assert body["state"] == "failed" and body["stages"]["import"]["error"] == "estimate_exceeded" and code in body["exceeded"]
        assert body["mode"] == "mock" and "result" not in body  # 진짜 실행은 시작하지 않았다
        assert e.manager.wait_idle()
    assert e.deck.real_runs == [] and [k for k in e.deck.calls if not k.get("dry_run")] == []
    assert not usage_file(e).exists()  # 예약도 시작 횟수도 없다 (사용량 0 이라 사전 확인은 통과하고 예상 단계에서 막힌다)


def test_upload_is_refused_before_saving_when_todays_limit_is_already_used(tmp_path):
    e = build(tmp_path, real_daily_jobs=1, **AUTO)
    with TestClient(e.app) as c:
        job_id = upload(c).json()["job_id"]
        assert wait_done(c, job_id)["state"] == "done" and e.manager.wait_idle()
        ids, calls = sorted(e.manager.store.all_ids()), len(e.deck.calls)
        r = upload(c)
        assert r.status_code == 400 and r.json()["error"] == "estimate_exceeded" and r.json()["exceeded"] == ["daily_jobs_exceeded"]
        assert sorted(e.manager.store.all_ids()) == ids and len(e.deck.calls) == calls  # 파일도 작업 폴더도 호출도 없다
        e.settings.real_daily_jobs = 15
        e.usage.reserve("filled", e.settings.real_daily_chars - e.usage.used(), e.settings.real_daily_chars, e.usage.day())
        r = upload(c)
        assert r.status_code == 400 and r.json()["exceeded"] == ["daily_chars_exceeded"] and sorted(e.manager.store.all_ids()) == ids


def test_upload_failure_before_tts_refunds_chars_but_keeps_the_start(tmp_path):
    e = build(tmp_path, fail="before", **AUTO)
    with TestClient(e.app) as c:
        job_id = upload(c).json()["job_id"]
        assert wait_state(c, job_id, {"failed"})["mode"] == "real" and e.manager.wait_idle()
        assert e.usage.used() == 0 and read(usage_file(e))["starts"] == 1
    e2 = build(tmp_path / "b", fail="after_tts", **AUTO)
    with TestClient(e2.app) as c:
        job_id = upload(c).json()["job_id"]
        assert wait_state(c, job_id, {"failed"})["state"] == "failed" and e2.manager.wait_idle()
        assert e2.usage.used() == read(e2.root / job_id / "job.json")["real"]["reserved_chars"] > 0  # 음성 단계 뒤 실패: 환불 없음


def test_confirm_drift_stops_an_auto_upload_before_the_script_stage(tmp_path):
    e = build(tmp_path, drift=True, **AUTO)
    with TestClient(e.app) as c:
        job_id = upload(c).json()["job_id"]
        body = wait_state(c, job_id, {"failed", "done"})
        assert body["state"] == "failed" and body["stages"]["script"]["error"] == "user_aborted"
        assert e.manager.wait_idle() and e.usage.used() == 0


# ---------------------------------------------------------------- 키와 보이스가 없으면 503 (mock 으로 대체하지 않는다)

@pytest.mark.parametrize("missing", ["ANTHROPIC_API_KEY", "ELEVENLABS_API_KEY", "ELEVENLABS_DEFAULT_VOICE_ID"])
def test_missing_keys_or_voice_stops_with_503_and_zero_calls(tmp_path, monkeypatch, missing):
    e = build(tmp_path, **AUTO)
    with TestClient(e.app) as c:
        doc, _ = review_job(c)
        assert e.manager.wait_idle()
        monkeypatch.delenv(missing)
        ids = sorted(e.manager.store.all_ids())
        for r in (upload(c), approve(c, doc)):
            assert r.status_code == 503 and r.json()["error"] == "real_not_configured"
        assert sorted(e.manager.store.all_ids()) == ids and c.get(f"/api/jobs/{doc}").json()["state"] == "review"
        assert e.deck.calls == [] and e.video.real_runs == [] and e.video.dry_calls() == 0 and not usage_file(e).exists()
        assert e.manager.wait_idle()


# ---------------------------------------------------------------- 관리자 경로는 그대로, 키·토큰은 어디에도 없다

def test_admin_routes_still_work_and_count_the_start_on_an_auto_server(tmp_path):
    e = build(tmp_path, **AUTO)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        assert estimate(c, job_id, {}).status_code == 401  # 관리자 코드가 없으면 예전처럼 거절
        q = estimate(c, job_id).json()
        r = c.post(f"/api/jobs/{job_id}/real-approve", headers=HDR, json={"estimate_hash": q["estimate_hash"]})
        assert r.status_code == 202 and wait_done(c, job_id)["mode"] == "real"
        assert read(usage_file(e))["starts"] == 1 and e.manager.wait_idle()


def test_secrets_never_reach_responses_logs_or_files_in_auto_mode(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    e = build(tmp_path, real_max_scenes=1, **AUTO)
    seen = []
    with TestClient(e.app) as c:
        doc, _ = review_job(c)
        low = approve(c, doc)  # 상한 초과 응답
        seen += [low.text, json.dumps(dict(low.headers))]
        bad = upload(c).json()["job_id"]
        seen += [json.dumps(wait_state(c, bad, {"failed"}))]
        e.settings.real_max_scenes = 12
        ok = approve(c, doc)
        seen += [ok.text, json.dumps(wait_state(c, doc, {"done", "failed"}))]
        good = upload(c).json()["job_id"]
        seen += [json.dumps(wait_state(c, good, {"done", "failed"})), c.get(f"/api/jobs/{good}/scenes").text]
        seen += strings(c.get("/api/jobs").json()) + strings(c.get("/api/config").json())
        assert e.manager.wait_idle()
    seen += [caplog.text, *[r.getMessage() for r in caplog.records]]
    for path in tmp_path.rglob("*"):
        if path.is_file() and path.suffix in (".json", ".md", ".txt", ".srt", ".vtt") and "assets" not in path.parts:
            seen.append(path.read_text(encoding="utf-8", errors="ignore"))
    blob = "\n".join(seen)
    for secret in (*SECRETS, EL_KEY, TOKEN):
        assert secret not in blob, secret[:6]
    assert "sk-ant" not in blob and str(tmp_path) not in "\n".join(strings(low.json()))


def test_show_prints_the_start_count_only_when_auto_is_on(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("REAL_STORAGE_DIR", str(tmp_path / "real"))
    assert real_run.main(["--show"]) == 0
    assert "자동" not in capsys.readouterr().out
    monkeypatch.setenv("WEB_REAL_AUTO", "1")
    u = real_run.Usage(tmp_path / "real")
    u.reserve("j1", 100, 6000, u.day(), max_starts=15)
    assert real_run.main(["--show"]) == 0
    out = capsys.readouterr().out
    assert "오늘 시작 1회 / 상한 15회" in out and not any(s in out for s in SECRETS)

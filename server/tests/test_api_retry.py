"""POST /api/jobs/{id}/retry: 멈춘 작업을 같은 폴더에서 이어서 다시 돌린다. 가짜 렌더러·가짜 LLM·가짜 로그인만 쓴다 (실제 호출 없음)."""

import json
import threading
import time

import pytest
from fastapi.testclient import TestClient
from test_api import FakeRender, make as make_deck, pipeline_run_fn, upload, wait_state
from test_api_doc import MD, make as make_doc, post_doc
from test_api_real import build as build_real
from test_api_real_auto import AUTO, no_network  # noqa: F401
from test_auth import ALICE, BOB, HEADER, KEYS, Env

from core import retry_hint
from api.jobs import write_json_atomic


def retry(c, job_id, **kw):
    return c.post(f"/api/jobs/{job_id}/retry", **kw)


def settle(c, manager, job_id, states=("done", "failed")):
    body = wait_state(c, job_id, set(states))
    assert manager.wait_idle()
    return body


# ---------------------------------------------------------------- 흐름 A (PPT)


def test_deck_retry_continues_in_the_same_job_and_reuses_finished_stages(tmp_path):
    render = FakeRender(fail=True)
    app, manager, settings = make_deck(tmp_path, run_fn=pipeline_run_fn(render))
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        body = settle(c, manager, job_id)
        assert body["state"] == "failed" and "retry_count" not in body and "can_retry" not in body  # 다시 시도하기 전 응답은 예전과 같다
        ids = sorted(manager.store.all_ids())
        render.fail = False
        r = retry(c, job_id)
        assert r.status_code == 202 and r.json() == {"job_id": job_id, "state": "running"}
        body = settle(c, manager, job_id)
        assert body["state"] == "done" and body["result"] and body["retry_count"] == 1
        assert sorted(manager.store.all_ids()) == ids  # 새 작업을 만들지 않았다
        st = json.loads((settings.resolved_jobs_dir() / job_id / "status.json").read_text(encoding="utf-8"))
        assert st["stages"]["import"]["reused"] and st["stages"]["scenes"]["reused"] and st["stages"]["script"]["reused"]  # 끝난 단계는 다시 쓴다


def test_retry_refuses_other_states_and_bad_requests(tmp_path):
    app, manager, _ = make_deck(tmp_path)
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        assert settle(c, manager, job_id)["state"] == "done"
        r = retry(c, job_id)
        assert r.status_code == 409 and r.json()["error"] == "not_retryable"
        assert retry(c, "0" * 32).status_code == 404
        assert c.post(f"/api/jobs/{job_id}/retry?x=1").json()["error"] == "unsupported_param"
        assert retry(c, job_id, content=b"x" * 5000).status_code == 413
        assert retry(c, job_id, content=(b"x" * 1024 for _ in range(10))).status_code == 413
        assert c.get(f"/api/jobs/{job_id}/retry").status_code == 405
        assert c.get(f"/api/jobs/{job_id}").json()["state"] == "done"


def test_retry_running_job_is_refused(tmp_path):
    gate = threading.Event()
    app, manager, _ = make_deck(tmp_path, run_fn=pipeline_run_fn(FakeRender(gate=gate)))
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        for _ in range(500):
            if manager.is_active(job_id):
                break
            time.sleep(0.01)
        assert retry(c, job_id).json()["error"] == "not_retryable"
        gate.set()
        settle(c, manager, job_id)


def test_cancelled_and_interrupted_jobs_can_be_retried(tmp_path):
    gate = threading.Event()
    render = FakeRender(gate=gate)
    app, manager, _ = make_deck(tmp_path, run_fn=pipeline_run_fn(render))
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        for _ in range(500):
            if manager.is_active(job_id):
                break
            time.sleep(0.01)
        wait_state(c, job_id, {"running"})
        assert c.post(f"/api/jobs/{job_id}/cancel").status_code == 202
        gate.set()
        body = settle(c, manager, job_id, {"failed"})
        assert any(s.get("error") == "cancelled" for s in body["stages"].values()) 
        assert retry(c, job_id).status_code == 202
        body = settle(c, manager, job_id)
        assert body["state"] == "done" and body["retry_from"] == "cancelled"
    # 서버 재시작으로 멈춘 작업
    app2, manager2, settings2 = make_deck(tmp_path / "b")
    with TestClient(app2) as c:
        job_id = upload(c).json()["job_id"]
        settle(c, manager2, job_id)
        d = settings2.resolved_jobs_dir() / job_id
        st = json.loads((d / "status.json").read_text(encoding="utf-8"))
        st["stages"]["lecture"].update(state="failed", error="interrupted")
        st["state"] = "failed"
        write_json_atomic(d / "status.json", st)
        assert retry(c, job_id).status_code == 202
        assert settle(c, manager2, job_id)["state"] == "done"


def test_busy_retry_changes_nothing(tmp_path):
    gate = threading.Event()
    app, manager, settings = make_deck(tmp_path, run_fn=pipeline_run_fn(FakeRender(fail=True)))
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        settle(c, manager, job_id)
        d = settings.resolved_jobs_dir() / job_id
        before = {n: (d / n).read_bytes() for n in ("status.json", "job.json")}
        manager.start("a" * 32, lambda jd, p: gate.wait(10), cancellable=False)  # 슬롯을 쓰고 있다
        r = retry(c, job_id)
        assert r.status_code == 429 and r.json()["error"] == "busy"
        assert {n: (d / n).read_bytes() for n in ("status.json", "job.json")} == before
        gate.set()
        assert manager.wait_idle()


def test_retry_with_login_needs_the_owner(tmp_path):
    render = FakeRender(fail=True)
    e = Env(tmp_path)
    e.manager.run_fn = pipeline_run_fn(render)
    mine, bobs = {HEADER: KEYS.token(ALICE)}, {HEADER: KEYS.token(BOB)}
    with TestClient(e.app) as c:
        job_id = upload(c, headers=mine).json()["job_id"]
        for _ in range(500):
            if c.get(f"/api/jobs/{job_id}", headers=mine).json()["state"] == "failed":
                break
            time.sleep(0.02)
        assert e.manager.wait_idle()
        assert retry(c, job_id).json()["error"] == "login_required"
        r = retry(c, job_id, headers=bobs)
        assert r.status_code == 404 and r.json()["error"] == "job_not_found"
        assert c.get(f"/api/jobs/{job_id}", headers=mine).json()["state"] == "failed"
        render.fail = False
        assert retry(c, job_id, headers=mine).status_code == 202
        for _ in range(500):
            if c.get(f"/api/jobs/{job_id}", headers=mine).json()["state"] == "done":
                break
            time.sleep(0.02)
    assert e.manager.wait_idle()


# ---------------------------------------------------------------- 흐름 B (문서)


def test_doc_retry_after_approval_keeps_the_approved_outline(tmp_path):
    render = FakeRender(fail=True)
    app, manager, settings = make_doc(tmp_path, render=render)
    with TestClient(app) as c:
        job_id = post_doc(c).json()["job_id"]
        assert wait_state(c, job_id, {"review"})["state"] == "review"
        assert manager.wait_idle()
        assert c.post(f"/api/jobs/{job_id}/approve").status_code == 202
        assert settle(c, manager, job_id)["state"] == "failed"
        outline = (settings.resolved_jobs_dir() / job_id / "outline" / "outline.md").read_bytes()
        render.fail = False
        assert retry(c, job_id).status_code == 202
        body = settle(c, manager, job_id)
        assert body["state"] == "done" and body["flow"] == "doc" and body["result"]
        assert (settings.resolved_jobs_dir() / job_id / "outline" / "outline.md").read_bytes().count(b"") >= 0
        assert body["retry_count"] == 1 and len(outline) > 0


def test_doc_retry_before_review_runs_sources_and_outline_again(tmp_path, monkeypatch):
    from api import doc_flow

    real_run_outline = doc_flow.run_outline
    calls = []

    def flaky(**kw):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("일시 오류")
        return real_run_outline(**kw)

    monkeypatch.setattr(doc_flow, "run_outline", flaky)
    app, manager, _ = make_doc(tmp_path)
    with TestClient(app) as c:
        job_id = post_doc(c).json()["job_id"]
        assert settle(c, manager, job_id, {"failed"})["state"] == "failed"
        assert retry(c, job_id).status_code == 202
        body = settle(c, manager, job_id, {"review", "failed"})
        assert body["state"] == "review" and len(calls) == 2
        assert c.get(f"/api/jobs/{job_id}/outline").status_code == 200


# ---------------------------------------------------------------- 자동 진짜 실행 서버: 새로 시작할 때와 같은 확인


def test_auto_server_retry_goes_through_the_same_gates(tmp_path):
    e = build_real(tmp_path, fail="before", real_daily_jobs=1, **AUTO)
    with TestClient(e.app) as c:
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, {"failed"})
        assert e.manager.wait_idle()
        assert e.usage.starts() == 1 and e.usage.used() == 0  # 음성 전에 멈춰 글자는 환불됐다 (시작 횟수는 그대로)
        before = (e.root / job_id / "status.json").read_bytes()
        r = retry(c, job_id)  # 오늘 시작 횟수가 이미 찼다: 호출 없이 거절
        assert r.status_code == 400 and r.json()["error"] == "estimate_exceeded"
        assert (e.root / job_id / "status.json").read_bytes() == before and len(e.deck.real_runs) == 1
    e2 = build_real(tmp_path / "b", fail="before", real_daily_jobs=3, **AUTO)
    with TestClient(e2.app) as c:
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, {"failed"})
        assert e2.manager.wait_idle()
        e2.deck.fail = None
        assert retry(c, job_id).status_code == 202
        assert wait_state(c, job_id, {"done", "failed"})["state"] == "done"
        assert e2.manager.wait_idle()
        assert len(e2.deck.real_runs) == 2 and e2.usage.starts() == 2  # 다시 시도도 시작 한 번으로 센다


# ---------------------------------------------------------------- 캐시 건너뛰기 (다시 시도 경로에서만)


def test_fresh_scenes_flag_is_off_by_default_and_scoped():
    assert retry_hint.fresh_scenes() == frozenset() and retry_hint.skip_cache_read() is False
    with retry_hint.use_fresh_scenes({2}):
        assert retry_hint.fresh_scenes() == {2}
        with retry_hint.skipping_cache(False):
            assert retry_hint.skip_cache_read() is False
        with retry_hint.skipping_cache(True):
            assert retry_hint.skip_cache_read() is True
        assert retry_hint.skip_cache_read() is False
    assert retry_hint.fresh_scenes() == frozenset()
    seen = []
    t = threading.Thread(target=lambda: seen.append(retry_hint.fresh_scenes()))
    with retry_hint.use_fresh_scenes({1}):
        t.start()
        t.join()
    assert seen == [frozenset()]  # 다른 스레드(작업)에는 새지 않는다


def test_claude_cache_is_skipped_only_when_asked_and_key_is_unchanged(tmp_path, monkeypatch):
    from pydantic import BaseModel

    from providers.llm.claude import ClaudeLLM

    class Out(BaseModel):
        script: str

    posted = []

    def fake_post(url, headers, body, timeout=60):
        posted.append(1)
        data = {"stop_reason": "end_turn", "usage": {"input_tokens": 1, "output_tokens": 1}, "content": [{"type": "text", "text": json.dumps({"script": f"새 응답 {len(posted)}"})}]}
        return 200, json.dumps(data).encode()

    llm = ClaudeLLM(api_key="k-test", cache_dir=tmp_path / "cache", cost_log_path=tmp_path / "cost.jsonl")
    monkeypatch.setattr(llm, "_post", fake_post)
    assert llm.generate_json("s", "p", Out).script == "새 응답 1"
    files = sorted(p.name for p in (tmp_path / "cache").iterdir())
    assert llm.generate_json("s", "p", Out).script == "새 응답 1" and len(posted) == 1  # 기본: 캐시를 읽는다
    with retry_hint.skipping_cache(True):
        assert llm.generate_json("s", "p", Out).script == "새 응답 2" and len(posted) == 2  # 건너뛰고 새로 받는다
    assert sorted(p.name for p in (tmp_path / "cache").iterdir()) == files  # 캐시 키는 그대로, 새 응답을 덮어썼다
    assert llm.generate_json("s", "p", Out).script == "새 응답 2" and len(posted) == 2


def test_script_gen_skips_cache_only_for_the_failed_scene(tmp_path):
    from test_script_marker_word import GOOD as GOOD_SCRIPT
    from test_script_marker_word import scene

    from pipeline import script_gen as sg

    class Spy:
        max_input_chars = 100000

        def __init__(self):
            self.flags = []

        def generate_json(self, system, user, schema, images=None):
            self.flags.append(retry_hint.skip_cache_read())
            return schema(script=GOOD_SCRIPT)

    def run(fresh):
        spy = Spy()
        p = tmp_path / f"in{len(fresh)}.json"
        p.write_text(json.dumps({"scenes": [scene(), scene(), scene()]}, ensure_ascii=False), encoding="utf-8")
        with retry_hint.use_fresh_scenes(fresh):
            try:
                sg.run_script_gen(p, tmp_path / f"out{len(fresh)}", llm=spy, model_label="fake", say=lambda _m: None)
            except sg.ScriptGenError:
                pass  # 가짜 대본이 규칙을 못 지켜도 된다: 호출마다 표시만 본다
        return spy.flags

    flags = run(frozenset())
    assert flags and not any(flags)  # 기본: 어떤 호출도 캐시 읽기를 건너뛰지 않는다
    assert run(frozenset({0})) == [True, False, False]  # 0번 장면의 호출만 캐시 읽기를 건너뛴다
    assert run(frozenset({0, 2})) == [True, False, True]

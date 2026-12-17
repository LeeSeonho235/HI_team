"""POST /api/jobs/{id}/cancel: 만드는 중인 내 작업을 멈춘다. 가짜 렌더러와 가짜 로그인만 쓴다 (실제 호출 없음)."""

import subprocess
import tempfile
import threading
import time

import pytest
from fastapi.testclient import TestClient
from test_api import FakeRender, make, pipeline_run_fn, upload, wait_state
from test_auth import ALICE, BOB, HEADER, KEYS, Env

from core import proc


def running_job(c, manager, gate):
    job_id = upload(c).json()["job_id"]
    wait_state(c, job_id, {"running"})
    for _ in range(500):  # 첫 장면 렌더가 gate 에서 기다리고 있다
        if manager.is_active(job_id):
            break
        time.sleep(0.01)
    return job_id


def test_cancel_running_job_marks_failed_cancelled_and_frees_the_slot(tmp_path):
    gate = threading.Event()
    app, manager, _ = make(tmp_path, run_fn=pipeline_run_fn(FakeRender(gate=gate)))
    with TestClient(app) as c:
        job_id = running_job(c, manager, gate)
        r = c.post(f"/api/jobs/{job_id}/cancel")
        assert r.status_code == 202 and r.json() == {"job_id": job_id, "state": "running", "cancelling": True}
        gate.set()  # 기다리던 렌더가 끝나면 다음 단계 사이에서 취소가 보인다
        body = wait_state(c, job_id, {"failed"})
        assert manager.wait_idle() and manager.running_count() == 0
        assert any(s.get("error") == "cancelled" for s in body["stages"].values())
        assert "result" not in body
        # 슬롯이 풀렸으니 새 작업을 시작할 수 있다
        assert upload(c).status_code == 202
        assert manager.wait_idle()


def test_cancel_refuses_done_unknown_query_and_big_body(tmp_path):
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, {"done"})
        assert manager.wait_idle()
        r = c.post(f"/api/jobs/{job_id}/cancel")
        assert r.status_code == 409 and r.json()["error"] == "not_cancellable"
        assert c.get(f"/api/jobs/{job_id}").json()["state"] == "done"  # 끝난 작업은 그대로
        r = c.post("/api/jobs/" + "0" * 32 + "/cancel")
        assert r.status_code == 404 and r.json()["error"] == "job_not_found"
        r = c.post(f"/api/jobs/{job_id}/cancel?x=1")
        assert r.status_code == 400 and r.json()["error"] == "unsupported_param"
        r = c.post(f"/api/jobs/{job_id}/cancel", content=b"x" * 5000)
        assert r.status_code == 413
        r = c.post(f"/api/jobs/{job_id}/cancel", content=(b"x" * 1024 for _ in range(10)))  # Content-Length 없이
        assert r.status_code == 413
        assert c.get(f"/api/jobs/{job_id}/cancel").status_code == 405


def test_cancel_response_has_no_script_path_or_key(tmp_path):
    gate = threading.Event()
    app, manager, _ = make(tmp_path, run_fn=pipeline_run_fn(FakeRender(gate=gate)))
    with TestClient(app) as c:
        job_id = running_job(c, manager, gate)
        text = c.post(f"/api/jobs/{job_id}/cancel").text
        gate.set()
        wait_state(c, job_id, {"failed"})
        assert manager.wait_idle()
        for bad in ("sk-ant", "el-SECRET", str(tmp_path), "script", ".json"):
            assert bad not in text


def test_cancel_with_login_needs_the_owner(tmp_path):
    gate = threading.Event()
    e = Env(tmp_path)
    e.manager.run_fn = pipeline_run_fn(FakeRender(gate=gate))
    mine, bobs = ({HEADER: KEYS.token(ALICE)}, {HEADER: KEYS.token(BOB)})
    with TestClient(e.app) as c:  # 한 번 열어 둔다 (다시 열면 시작 정리가 돌고 있던 작업을 interrupted 로 바꾼다)
        job_id = upload(c, headers=mine).json()["job_id"]
        # running_job 처럼 상태가 running 이 될 때까지 기다린다. 슬롯(is_active)만 보면 작업 스레드가 status.json 을
        # 아직 쓰지 않아 취소가 not_cancellable(409)이 될 수 있다 (CI 병렬 실행에서 가끔 실패했다)
        for _ in range(500):
            if e.manager.is_active(job_id) and c.get(f"/api/jobs/{job_id}", headers=mine).json()["state"] == "running":
                break
            time.sleep(0.01)
        r = c.post(f"/api/jobs/{job_id}/cancel")
        assert r.status_code == 401 and r.json()["error"] == "login_required"
        r = c.post(f"/api/jobs/{job_id}/cancel", headers=bobs)
        assert r.status_code == 404 and r.json()["error"] == "job_not_found"  # 남의 작업은 있는지도 알려 주지 않는다
        assert e.manager.is_active(job_id)  # 거절된 요청은 아무것도 멈추지 않았다
        assert c.post(f"/api/jobs/{job_id}/cancel", headers=mine).status_code == 202
        gate.set()
        for _ in range(500):
            if c.get(f"/api/jobs/{job_id}", headers=mine).json()["state"] == "failed":
                break
            time.sleep(0.02)
        assert c.get(f"/api/jobs/{job_id}", headers=mine).json()["state"] == "failed"
    assert e.manager.wait_idle()


def test_edit_runs_are_not_cancellable(tmp_path):
    app, manager, _ = make(tmp_path)
    release = threading.Event()
    manager.start("a" * 32, lambda d, p: release.wait(10), cancellable=False)
    assert manager.cancel("a" * 32) is False and manager.is_active("a" * 32)
    release.set()
    assert manager.wait_idle()
    assert manager.cancel("a" * 32) is False  # 돌고 있지 않다


# ---------------------------------------------------------------- 자식 프로세스


def test_run_limited_is_unchanged_without_a_bound_job():
    r = proc.run_limited(["echo", "hi"], cwd=None, timeout=5)
    assert (r.returncode, r.stdout, r.stderr) == (0, "hi\n", "")
    with pytest.raises(subprocess.TimeoutExpired):
        proc.run_limited(["sleep", "5"], cwd=None, timeout=0.3)


def test_cancel_kills_the_child_and_its_descendants():
    token = "t" * 32
    proc.open_group(token)
    out, started = {}, threading.Event()
    marker = tempfile.mktemp(prefix="cancel-test-")  # noqa: S306

    def work():
        proc.bind(token)
        started.set()
        try:
            proc.run_limited(["sh", "-c", f"sleep 30 & echo $! > {marker}; wait"], cwd=None, timeout=60)
        except proc.JobCancelled:
            out["cancelled"] = True
        finally:
            proc.bind(None)

    t = threading.Thread(target=work)
    t.start()
    started.wait(5)
    for _ in range(200):
        try:
            pid = int(open(marker).read())  # noqa: SIM115
            break
        except (OSError, ValueError):
            time.sleep(0.02)
    t0 = time.monotonic()
    assert proc.cancel_group(token)
    t.join(10)
    assert out == {"cancelled": True} and time.monotonic() - t0 < 5
    time.sleep(0.2)
    assert not _alive(pid)  # 손자 프로세스(sleep)도 죽었다
    proc.close_group(token)


def _alive(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().split(")")[-1].split()[0] != "Z"  # Z = 죽었지만 아직 거두지 않음
    except OSError:
        return False


def test_cancel_flag_stops_the_next_run_limited_call():
    token = "u" * 32
    proc.open_group(token)
    proc.bind(token)
    try:
        proc.cancel_group(token)
        with pytest.raises(proc.JobCancelled):
            proc.run_limited(["echo", "x"], cwd=None, timeout=5)
    finally:
        proc.bind(None)
        proc.close_group(token)

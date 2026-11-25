"""DELETE /api/jobs/{id}: 만들다 만 내 작업 지우기. 가짜 렌더러와 가짜 로그인만 쓴다 (실제 호출 없음)."""

import json
import threading
import time

from fastapi.testclient import TestClient
from test_api import FakeRender, make, pipeline_run_fn, upload, wait_state
from test_auth import ADMIN, ALICE, BOB, Env, made_by

from api import main


def set_state(root, job_id, state, edit=None):
    """status.json 의 state(와 edit)만 바꾼다: 실패·대기·목차 확인 대기·대본 수정 중인 작업을 흉내 낸다."""
    p = root / job_id / "status.json"
    st = json.loads(p.read_text(encoding="utf-8"))
    st["state"] = state
    if edit is not None:
        st["edit"] = edit
    p.write_text(json.dumps(st), encoding="utf-8")


def set_meta(root, job_id, **kw):
    p = root / job_id / "job.json"
    p.write_text(json.dumps(json.loads(p.read_text(encoding="utf-8")) | kw), encoding="utf-8")


def done_job(c, manager):
    job_id = upload(c).json()["job_id"]
    wait_state(c, job_id, {"done"})
    assert manager.wait_idle()
    return job_id


def wait_active(manager, job_id):
    for _ in range(500):
        if manager.is_active(job_id):
            return
        time.sleep(0.01)
    raise AssertionError("작업이 시작되지 않았다")


# ---------------------------------------------------------------- 로그인 (만든 사람, 관리자, 남)


def test_owner_deletes_own_failed_job(tmp_path, caplog):
    e = Env(tmp_path)
    job_id = made_by(e, ALICE)
    set_state(e.root, job_id, "failed")
    with e.client(ALICE) as c, caplog.at_level("INFO", logger="api"):
        r = c.delete(f"/api/jobs/{job_id}")
        assert r.status_code == 200 and r.json() == {"job_id": job_id, "deleted": True}
        assert c.get(f"/api/jobs/{job_id}").status_code == 404
        assert job_id not in [j["job_id"] for j in c.get("/api/jobs").json()["jobs"]]
    assert not (e.root / job_id).exists() and not (e.root / f".deleting-{job_id}").exists()
    lines = [r.getMessage() for r in caplog.records if "deleted" in r.getMessage()]
    assert lines == [f"job {job_id} deleted by {ALICE}"]  # job_id 와 이메일만


def test_admin_deletes_someone_elses_job(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e, ALICE)
    set_state(e.root, job_id, "failed")
    with e.client(ADMIN) as c:
        assert c.delete(f"/api/jobs/{job_id}").status_code == 200
    assert not (e.root / job_id).exists()


def test_admin_deletes_someone_elses_public_done_video_and_owner_deletes_own(tmp_path):
    """다 만든 영상: 관리자는 남의 전체 공개 영상도, 만든 사람은 자기 영상을 지운다. 남은 전체 공개여도 못 지운다 (404)."""
    e = Env(tmp_path)
    public_id, own_id = made_by(e, ALICE), made_by(e, ALICE)
    for job_id in (public_id, own_id):
        set_state(e.root, job_id, "done")
    set_meta(e.root, public_id, visibility="public")
    with e.client(BOB) as c:
        r = c.delete(f"/api/jobs/{public_id}")
        assert r.status_code == 404 and r.json()["error"] == "job_not_found"
    assert (e.root / public_id).is_dir()
    with e.client(ADMIN) as c:
        assert c.delete(f"/api/jobs/{public_id}").status_code == 200
    with e.client(ALICE) as c:
        assert c.delete(f"/api/jobs/{own_id}").status_code == 200
    assert not (e.root / public_id).exists() and not (e.root / own_id).exists()


def test_other_users_job_is_404_and_untouched(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e, ALICE)
    set_state(e.root, job_id, "failed")
    set_meta(e.root, job_id, visibility="public")  # 전체 공개한 작업이어도 지우는 것은 만든 사람과 관리자만
    with e.client(BOB) as c:
        r = c.delete(f"/api/jobs/{job_id}")
        assert r.status_code == 404 and r.json()["error"] == "job_not_found"
    with e.client() as anon:
        assert anon.delete(f"/api/jobs/{job_id}").status_code == 401
    assert (e.root / job_id / "status.json").is_file()


def test_example_is_not_deletable_even_for_admin(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e, ALICE)
    meta = e.meta(job_id)
    (e.root / job_id / "job.json").write_text(json.dumps({k: v for k, v in meta.items() if k != "owner"} | {"kind": "example"}), encoding="utf-8")
    set_state(e.root, job_id, "failed")
    with e.client(ADMIN) as c:
        r = c.delete(f"/api/jobs/{job_id}")
        assert r.status_code == 409 and r.json()["error"] == "not_deletable"
    with e.client(ALICE) as c:  # 예시는 만든 사람이 없어 관리자 말고는 있는지도 모른다
        assert c.delete(f"/api/jobs/{job_id}").status_code == 404
    assert (e.root / job_id).is_dir()


def test_signed_urls_of_a_deleted_job_are_404(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e, ALICE)
    with e.client(ALICE) as c:
        body = c.get(f"/api/jobs/{job_id}").json()
        video = body["result"]["lectures"][0]["video_url"]
        set_state(e.root, job_id, "failed")
        assert c.delete(f"/api/jobs/{job_id}").status_code == 200
    with e.client() as anon:  # 서명은 아직 유효하지만 작업이 없다
        assert video.partition("?")[2].startswith("exp=")
        r = anon.get(video)
        assert r.status_code == 404 and r.json()["error"] == "job_not_found"


# ---------------------------------------------------------------- 상태


def test_done_job_is_deletable(tmp_path):
    """다 만든 영상도 지운다 (2026-11-25, 마이페이지 영상 휴지통). 영상 파일까지 폴더째 사라지고 목록에서도 빠진다."""
    app, manager, settings = make(tmp_path)
    root = settings.resolved_jobs_dir()
    with TestClient(app) as c:
        job_id = done_job(c, manager)
        assert c.delete(f"/api/jobs/{job_id}").status_code == 200
        assert not (root / job_id).exists()
        assert c.get(f"/api/jobs/{job_id}").status_code == 404
        assert job_id not in [j["job_id"] for j in c.get("/api/jobs").json()["jobs"]]


def test_done_job_being_edited_is_not_deletable(tmp_path):
    app, manager, settings = make(tmp_path)
    root = settings.resolved_jobs_dir()
    with TestClient(app) as c:
        job_id = done_job(c, manager)
        set_state(root, job_id, "done", edit={"state": "running", "scene": 1})
        r = c.delete(f"/api/jobs/{job_id}")
        assert r.status_code == 409 and r.json()["error"] == "not_deletable"
    assert (root / job_id).is_dir()


def test_pending_review_and_failed_jobs_are_deletable(tmp_path):
    app, manager, settings = make(tmp_path)
    root = settings.resolved_jobs_dir()
    with TestClient(app) as c:
        for state in ("pending", "review", "failed"):
            job_id = done_job(c, manager)
            set_state(root, job_id, state)
            assert c.delete(f"/api/jobs/{job_id}").status_code == 200, state
            assert not (root / job_id).exists()


def test_job_being_edited_is_not_deletable(tmp_path):
    app, manager, settings = make(tmp_path)
    root = settings.resolved_jobs_dir()
    with TestClient(app) as c:
        job_id = done_job(c, manager)
        set_state(root, job_id, "failed", edit={"state": "running", "scene": 1})
        r = c.delete(f"/api/jobs/{job_id}")
        assert r.status_code == 409 and r.json()["error"] == "not_deletable"
        # 수정 실행처럼 취소할 수 없는 실행이 돌고 있어도 거절한다
        set_state(root, job_id, "failed", edit={})
        release = threading.Event()
        manager.start(job_id, lambda d, p: release.wait(10), cancellable=False)
        assert c.delete(f"/api/jobs/{job_id}").status_code == 409
        release.set()
        assert manager.wait_idle()
    assert (root / job_id).is_dir()


def test_running_job_is_cancelled_then_deleted(tmp_path):
    gate = threading.Event()
    app, manager, settings = make(tmp_path, run_fn=pipeline_run_fn(FakeRender(gate=gate)))
    root = settings.resolved_jobs_dir()
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        wait_active(manager, job_id)
        threading.Timer(0.3, gate.set).start()  # 렌더가 조금 뒤 풀리면 단계 사이에서 취소를 보고 멈춘다
        r = c.delete(f"/api/jobs/{job_id}")
        assert r.status_code == 200 and r.json()["deleted"] is True
        assert not manager.is_active(job_id) and manager.running_count() == 0
        assert not (root / job_id).exists()
        time.sleep(0.2)  # 멈춘 러너가 지운 폴더를 다시 만들지 않는다
        assert not (root / job_id).exists()
        assert upload(c).status_code == 202  # 슬롯도 풀렸다
        assert manager.wait_idle()


def test_job_that_does_not_stop_in_time_is_kept_and_can_be_deleted_later(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DELETE_STOP_WAIT_SEC", 0.2)
    app, manager, settings = make(tmp_path)
    root = settings.resolved_jobs_dir()
    with TestClient(app) as c:
        job_id = done_job(c, manager)
        set_state(root, job_id, "running")
        release = threading.Event()
        manager.start(job_id, lambda d, p: release.wait(10))  # 취소 표시를 보지 않는 단계 (예: 긴 LLM 호출 중)
        r = c.delete(f"/api/jobs/{job_id}")
        assert r.status_code == 409 and r.json()["error"] == "not_deletable"
        assert (root / job_id / "status.json").is_file() and manager.is_active(job_id)
        release.set()  # 취소는 걸려 있어서 단계가 끝나면 멈춘다
        assert manager.wait_idle()
        assert c.get(f"/api/jobs/{job_id}").json()["state"] == "failed"
        assert c.delete(f"/api/jobs/{job_id}").status_code == 200  # 다시 누르면 지워진다
        assert not (root / job_id).exists()


def test_job_restarted_while_waiting_is_not_deleted(tmp_path, monkeypatch):
    """기다리는 사이 다시 시작된 경우: 잠금 안에서 다시 보면 아직 돌고 있어 지우지 않는다."""
    app, manager, settings = make(tmp_path)
    root = settings.resolved_jobs_dir()
    with TestClient(app) as c:
        job_id = done_job(c, manager)
        set_state(root, job_id, "failed")
        release = threading.Event()
        manager.start(job_id, lambda d, p: release.wait(10))
        monkeypatch.setattr(manager, "wait_stopped", lambda _id, _t: True)  # 멈췄다고 잘못 알아도
        assert c.delete(f"/api/jobs/{job_id}").status_code == 409
        release.set()
        assert manager.wait_idle()
    assert (root / job_id).is_dir()


# ---------------------------------------------------------------- 형식, 경로 탈출


def test_unknown_and_malformed_ids_are_404(tmp_path):
    app, manager, settings = make(tmp_path)
    root = settings.resolved_jobs_dir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("x")
    with TestClient(app) as c:
        job_id = done_job(c, manager)
        set_state(root, job_id, "failed")
        link = "b" * 32
        (root / link).symlink_to(outside, target_is_directory=True)
        for bad in ("0" * 32, job_id.upper(), job_id[:31], job_id + "0", "..", "..%2F..%2Foutside", "%2E%2E", link):
            r = c.delete(f"/api/jobs/{bad}")
            assert r.status_code in (404, 405), bad
            if r.status_code == 404:
                assert r.json()["error"] == "job_not_found", bad
        assert (outside / "keep.txt").is_file() and (root / link).is_symlink()
        assert (root / job_id).is_dir()  # 다른 작업도 그대로


def test_query_and_body_are_refused(tmp_path):
    app, manager, settings = make(tmp_path)
    root = settings.resolved_jobs_dir()
    with TestClient(app) as c:
        job_id = done_job(c, manager)
        set_state(root, job_id, "failed")
        r = c.delete(f"/api/jobs/{job_id}?x=1")
        assert r.status_code == 400 and r.json()["error"] == "unsupported_param"
        r = c.request("DELETE", f"/api/jobs/{job_id}", content=b"x" * 5000)
        assert r.status_code == 413
        assert (root / job_id).is_dir()


def test_leftover_trash_folder_does_not_block_delete(tmp_path):
    app, manager, settings = make(tmp_path)
    root = settings.resolved_jobs_dir()
    with TestClient(app) as c:
        job_id = done_job(c, manager)
        set_state(root, job_id, "failed")
        (root / f".deleting-{job_id}").mkdir()
        (root / f".deleting-{job_id}" / "old").write_text("x")
        assert c.delete(f"/api/jobs/{job_id}").status_code == 200
        assert not (root / job_id).exists() and not (root / f".deleting-{job_id}").exists()


def test_shared_caches_outside_the_job_folder_are_kept(tmp_path):
    app, manager, settings = make(tmp_path)
    root = settings.resolved_jobs_dir()
    cache = tmp_path / "tts_cache"
    cache.mkdir()
    (cache / "a.mp3").write_text("x")
    with TestClient(app) as c:
        a, b = done_job(c, manager), done_job(c, manager)
        set_state(root, a, "failed")
        assert c.delete(f"/api/jobs/{a}").status_code == 200
        assert (root / b).is_dir() and (cache / "a.mp3").is_file()


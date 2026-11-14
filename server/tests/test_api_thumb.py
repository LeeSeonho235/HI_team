"""둘러보기 썸네일: 영상이 완성되면 thumb.jpg, GET /api/jobs/{id}/thumb, 목록의 thumb_url, 로그인 서버의 서명 주소. 가짜 ffmpeg 실행기만 쓴다."""

import subprocess
import time
from pathlib import Path

from fastapi.testclient import TestClient
from test_api import FakeRender, make, pipeline_run_fn, upload, wait_state
from test_auth import ALICE, BOB, HEADER, KEYS, Env

from api import thumbnail
from api.main import create_app
from api.settings import ApiSettings

JPG = b"\xff\xd8\xff\xe0fake-jpeg\xff\xd9"


def fake_runner(calls, *, fail_first=False, boom=None):
    def run(cmd, *, cwd, timeout):
        calls.append(cmd)
        if boom:
            raise boom
        if fail_first and len(calls) == 1:
            return subprocess.CompletedProcess(cmd, 1, "", "")  # 2초 지점에 프레임이 없다
        Path(cmd[-1]).write_bytes(JPG)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    return run


def manager_with_thumb(tmp_path, thumb_fn, **kw):
    app, manager, settings = make(tmp_path, **kw)
    manager.thumb_fn = thumb_fn
    return app, manager, settings


# ---------------------------------------------------------------- 뽑기


def test_extract_uses_two_seconds_width_640_and_writes_only_on_success(tmp_path):
    calls = []
    out = tmp_path / "thumb.jpg"
    assert thumbnail.extract(tmp_path / "v.mp4", out, runner=fake_runner(calls)) is True
    cmd = calls[0]
    assert cmd[:3] == ["npx", "remotion", "ffmpeg"] and cmd[cmd.index("-ss") + 1] == "2.0" and "scale=640:-2" in cmd
    assert out.read_bytes() == JPG and not (tmp_path / "thumb.tmp.jpg").exists()


def test_extract_falls_back_to_the_first_frame_for_short_videos(tmp_path):
    calls = []
    assert thumbnail.extract(tmp_path / "v.mp4", tmp_path / "thumb.jpg", runner=fake_runner(calls, fail_first=True)) is True
    assert [c[c.index("-ss") + 1] for c in calls] == ["2.0", "0.0"]


def test_extract_failure_leaves_nothing_and_keeps_the_old_thumbnail(tmp_path):
    out = tmp_path / "thumb.jpg"
    out.write_bytes(b"old")
    for boom in (subprocess.TimeoutExpired("x", 1), OSError("no npx")):
        assert thumbnail.extract(tmp_path / "v.mp4", out, runner=fake_runner([], boom=boom)) is False
    assert out.read_bytes() == b"old" and not (tmp_path / "thumb.tmp.jpg").exists()


# ---------------------------------------------------------------- 서버


def test_finished_job_gets_a_thumbnail_and_the_list_shows_it_only_then(tmp_path):
    seen = []

    def thumb_fn(d):
        seen.append(d.name)
        (d / "thumb.jpg").write_bytes(JPG)

    app, manager, _ = manager_with_thumb(tmp_path, thumb_fn)
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, {"done"})
        assert manager.wait_idle() and seen == [job_id]
        row = next(j for j in c.get("/api/jobs").json()["jobs"] if j["job_id"] == job_id)
        assert row["thumb_url"] == f"/api/jobs/{job_id}/thumb"
        r = c.get(row["thumb_url"])
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and r.content == JPG
        assert c.get(f"/api/jobs/{job_id}/thumb?x=1").status_code == 200  # 영상 주소처럼 쿼리는 무시한다


def test_without_thumbnail_list_and_get_are_as_before(tmp_path):
    app, manager, _ = make(tmp_path)  # 테스트의 manager 는 썸네일을 만들지 않는다
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, {"done"})
        assert manager.wait_idle()
        row = next(j for j in c.get("/api/jobs").json()["jobs"] if j["job_id"] == job_id)
        assert "thumb_url" not in row
        r = c.get(f"/api/jobs/{job_id}/thumb")
        assert r.status_code == 404 and r.json()["error"] == "thumb_not_found"
        assert c.get("/api/jobs/" + "0" * 32 + "/thumb").status_code == 404


def test_thumbnail_failure_never_fails_the_job(tmp_path):
    def boom(d):
        raise RuntimeError("ffmpeg 가 없다")

    app, manager, _ = manager_with_thumb(tmp_path, boom)
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        body = wait_state(c, job_id, {"done", "failed"})
        assert manager.wait_idle() and body["state"] == "done" and body["result"]


def test_failed_job_makes_no_thumbnail(tmp_path):
    seen = []
    app, manager, _ = manager_with_thumb(tmp_path, seen.append, run_fn=pipeline_run_fn(FakeRender(fail=True)))
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, {"failed"})
        assert manager.wait_idle() and seen == []


def test_thumb_file_ignores_links_and_empty_files(tmp_path):
    assert thumbnail.thumb_file(tmp_path) is None
    (tmp_path / "thumb.jpg").write_bytes(b"")
    assert thumbnail.thumb_file(tmp_path) is None
    (tmp_path / "thumb.jpg").unlink()
    (tmp_path / "other.jpg").write_bytes(JPG)
    (tmp_path / "thumb.jpg").symlink_to(tmp_path / "other.jpg")
    assert thumbnail.thumb_file(tmp_path) is None


# ---------------------------------------------------------------- 로그인이 켜진 서버: 서명 주소


def test_login_server_signs_thumb_urls_and_checks_view_rights(tmp_path):
    e = Env(tmp_path)
    e.manager.thumb_fn = lambda d: (d / "thumb.jpg").write_bytes(JPG)
    mine, bobs = {HEADER: KEYS.token(ALICE)}, {HEADER: KEYS.token(BOB)}
    with TestClient(e.app) as c:
        job_id = upload(c, headers=mine).json()["job_id"]
        for _ in range(500):
            if c.get(f"/api/jobs/{job_id}", headers=mine).json()["state"] == "done":
                break
            time.sleep(0.02)
        assert e.manager.wait_idle()
        row = next(j for j in c.get("/api/jobs", headers=mine).json()["jobs"] if j["job_id"] == job_id)
        url = row["thumb_url"]
        assert url.startswith(f"/api/jobs/{job_id}/thumb?exp=") and "&sig=" in url  # <img> 가 쓸 서명 주소
        assert c.get(url).status_code == 200 and c.get(url).content == JPG  # 헤더 없이
        assert c.get(url.replace("sig=", "sig=0")).status_code == 401  # 서명이 틀리면
        assert c.get(url.split("?")[0]).status_code == 401  # 서명 없이 주소만이면 로그인이 필요하다
        assert c.get(url.split("?")[0], headers=mine).status_code == 200
        r = c.get(f"/api/jobs/{job_id}/thumb", headers=bobs)  # 남의 작업은 있는지도 알려 주지 않는다
        assert r.status_code == 404 and r.json()["error"] == "job_not_found"
        assert [j for j in c.get("/api/jobs", headers=bobs).json()["jobs"] if j["job_id"] == job_id] == []
        other = c.get(url.replace(job_id, "f" * 32))  # 다른 작업 id 에는 이 서명을 쓸 수 없다
        assert other.status_code == 401


def test_server_built_manager_makes_thumbnails_but_injected_ones_do_not(tmp_path):
    app = create_app(ApiSettings(_env_file=None, jobs_dir=tmp_path / "jobs", upload_rate_per_min=0))
    assert app.state.manager.thumb_fn is not None
    assert make(tmp_path / "b")[1].thumb_fn is None

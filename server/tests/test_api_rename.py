"""POST /api/jobs/{id}/name: 영상 제목 저장. 가짜 렌더러와 가짜 로그인만 쓴다."""

import json

from fastapi.testclient import TestClient
from test_api import make, upload, wait_state
from test_auth import ALICE, BOB, HEADER, KEYS, Env


def done_job(c, manager, **kw):
    job_id = upload(c, **kw).json()["job_id"]
    wait_state(c, job_id, {"done"})
    assert manager.wait_idle()
    return job_id


def rename(c, job_id, name, **kw):
    return c.post(f"/api/jobs/{job_id}/name", json={"name": name}, **kw)


def test_rename_changes_the_name_everywhere(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        job_id = done_job(c, manager)
        r = rename(c, job_id, "  안전 교육\x00 영상  ")
        assert r.status_code == 200 and r.json() == {"job_id": job_id, "name": "안전 교육 영상"}
        assert c.get(f"/api/jobs/{job_id}").json()["name"] == "안전 교육 영상"
        assert [j["name"] for j in c.get("/api/jobs").json()["jobs"] if j["job_id"] == job_id] == ["안전 교육 영상"]
        meta = json.loads((settings.resolved_jobs_dir() / job_id / "job.json").read_text(encoding="utf-8"))
        assert meta["display_name"] == "안전 교육 영상" and meta["created_at"]  # 다른 값은 그대로



def test_video_download_name_follows_the_title(tmp_path):
    """영상 받기·다른 이름으로 저장의 파일 이름은 서버가 보내는 이름이 이긴다: lecture_1.mp4 가 아니라 고친 제목으로."""
    from urllib.parse import unquote

    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        job_id = done_job(c, manager)

        def saved_name():
            cd = c.get(f"/api/jobs/{job_id}/lectures/1/video", headers={"Range": "bytes=0-1"}).headers["content-disposition"]
            assert cd.startswith("inline;")  # 페이지 안 재생은 그대로
            return unquote(cd.split("filename*=utf-8''")[1]) if "filename*=" in cd else cd.split('filename="')[1].rstrip('"')

        assert saved_name() == "deck.pptx_1강.mp4"  # 고치기 전: 올린 파일 이름
        assert rename(c, job_id, "안전 교육 영상").status_code == 200
        assert saved_name() == "안전 교육 영상_1강.mp4"
        assert rename(c, job_id, 'A/B:"C"?').status_code == 200  # 경로 앞부분은 제목 저장 때 빠지고, 못 쓰는 글자는 _
        assert saved_name() == "B__C___1강.mp4"

def test_rename_length_empty_and_bad_bodies(tmp_path):
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        job_id = done_job(c, manager)
        assert rename(c, job_id, "가" * 200).json()["name"] == "가" * 80
        before = c.get(f"/api/jobs/{job_id}").json()["name"]
        for body in ({"name": ""}, {"name": "  \x01 "}, {"name": 5}, {"x": 1}, [1], "str"):
            r = c.post(f"/api/jobs/{job_id}/name", json=body)
            assert r.status_code == 400 and r.json()["error"] == "bad_name"
        r = c.post(f"/api/jobs/{job_id}/name", content=b"{not json", headers={"Content-Type": "application/json"})
        assert r.status_code == 400
        r = c.post(f"/api/jobs/{job_id}/name", content=b" " * 10000, headers={"Content-Type": "application/json"})
        assert r.status_code == 413
        assert c.post(f"/api/jobs/{job_id}/name?x=1", json={"name": "a"}).json()["error"] == "unsupported_param"
        assert c.post("/api/jobs/" + "0" * 32 + "/name", json={"name": "a"}).status_code == 404
        assert c.get(f"/api/jobs/{job_id}").json()["name"] == before  # 거절된 요청은 바꾸지 않았다


def test_rename_refuses_examples(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        job_id = done_job(c, manager)
        p = settings.resolved_jobs_dir() / job_id / "job.json"
        meta = json.loads(p.read_text(encoding="utf-8"))
        p.write_text(json.dumps({**meta, "kind": "example"}), encoding="utf-8")
        r = rename(c, job_id, "새 이름")
        assert r.status_code == 409 and r.json()["error"] == "not_renamable"


def test_rename_with_login_needs_the_owner(tmp_path):
    e = Env(tmp_path)
    mine, bobs = {HEADER: KEYS.token(ALICE)}, {HEADER: KEYS.token(BOB)}
    with TestClient(e.app) as c:
        job_id = upload(c, headers=mine).json()["job_id"]
        assert e.manager.wait_idle()
        r = rename(c, job_id, "x")
        assert r.status_code == 401 and r.json()["error"] == "login_required"
        r = rename(c, job_id, "x", headers=bobs)
        assert r.status_code == 404 and r.json()["error"] == "job_not_found"
        assert e.meta(job_id)["display_name"] == "deck.pptx"
        assert rename(c, job_id, "내 영상", headers=mine).status_code == 200
        assert e.meta(job_id)["display_name"] == "내 영상"

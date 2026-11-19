"""영상 공개 범위 (docs/visibility/README.md): 나만 보기 / 전체 공개. 전체 공개는 GET 전부를 보고, 고치기는 소유자와 관리자만.
진짜 Supabase 호출 없음 (test_auth 의 가짜 JWKS). 이메일은 모두 example.com 가짜 값이다."""

import json

from test_api import make, upload, wait_state
from test_api_doc import review_job
from test_auth import ADMIN, ALICE, BOB, Env, made_by

from fastapi.testclient import TestClient


def set_vis(c, job_id, value):
    return c.post(f"/api/jobs/{job_id}/visibility", json={"visibility": value})


def test_new_jobs_are_private_and_the_owner_sees_sharing_fields(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e)
    assert "visibility" not in e.meta(job_id)  # 기본값은 쓰지 않는다 (없으면 나만 보기)
    with e.client(ALICE) as c:
        body = c.get(f"/api/jobs/{job_id}").json()
        assert (body["visibility"], body["owner"], body["can_edit"]) == ("private", ALICE, True)
        row = c.get("/api/jobs").json()["jobs"][0]
        assert (row["scope"], row["visibility"], row["owner"]) == ("mine", "private", ALICE)
    with e.client(BOB) as c:
        assert c.get(f"/api/jobs/{job_id}").status_code == 404
        assert c.get("/api/jobs").json()["jobs"] == []


def test_public_job_shows_everything_to_other_users_but_only_the_owner_can_edit(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e)
    with e.client(ALICE) as c:
        assert set_vis(c, job_id, "public").json() == {"visibility": "public"}
    meta = e.meta(job_id)
    assert (meta["visibility"], meta["owner"]) == ("public", ALICE)  # 만든 사람은 그대로 남는다
    with e.client(BOB) as c:
        body = c.get(f"/api/jobs/{job_id}").json()
        assert (body["visibility"], body["owner"], body["can_edit"]) == ("public", ALICE, False)
        row = c.get("/api/jobs").json()["jobs"][0]
        assert (row["scope"], row["visibility"], row["owner"]) == ("public", "public", ALICE)
        assert c.get(body["result"]["lectures"][0]["video_url"]).status_code == 200
        scenes = c.get(f"/api/jobs/{job_id}/scenes")
        assert scenes.status_code == 200 and scenes.json()["scenes"][0]["script"]  # 대본도 본다
        assert c.get(f"/api/jobs/{job_id}/pronunciation").status_code == 200
        # 고치기, 미리듣기, 공개 범위 바꾸기는 안 된다 (있는지도 알려 주지 않는 404)
        for r in (c.post(f"/api/jobs/{job_id}/scenes/1/check", json={"script": "x"}), c.post(f"/api/jobs/{job_id}/scenes/1/edit", json={"script": "x"}),
                  c.post(f"/api/jobs/{job_id}/scenes/1/speak", json={"text": "x"}), set_vis(c, job_id, "private")):
            assert r.status_code == 404 and r.json()["error"] == "job_not_found"
    assert e.meta(job_id)["visibility"] == "public"


def test_back_to_private_hides_it_again_and_admin_can_change_it(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e)
    with e.client(ADMIN) as c:
        assert set_vis(c, job_id, "public").status_code == 200
        assert c.get(f"/api/jobs/{job_id}").json()["can_edit"] is True
    with e.client(ALICE) as c:
        assert set_vis(c, job_id, "private").json() == {"visibility": "private"}
    with e.client(BOB) as c:
        assert c.get(f"/api/jobs/{job_id}").status_code == 404
        assert c.get(f"/api/jobs/{job_id}/scenes").status_code == 404


def test_doc_flow_public_shows_outline_pptx_and_source_files(tmp_path):
    e = Env(tmp_path)
    with e.client(ALICE) as c:
        job_id, _ = review_job(c)
        assert set_vis(c, job_id, "public").status_code == 200
    with e.client(BOB) as c:
        assert c.get(f"/api/jobs/{job_id}/outline").status_code == 200  # 목차 확인 중에도 본다
        assert c.get(f"/api/jobs/{job_id}/inputs").status_code == 200  # 원본 자료 목록
        assert c.get(f"/api/jobs/{job_id}/inputs/1").status_code == 200  # 원본 자료 파일
        assert c.put(f"/api/jobs/{job_id}/outline", json={}).status_code == 404
        assert c.post(f"/api/jobs/{job_id}/approve").status_code == 404
        assert "can_continue" not in c.get(f"/api/jobs/{job_id}").json()  # 이어서 만들기는 소유자만
    with e.client(ALICE) as c:
        assert c.post(f"/api/jobs/{job_id}/approve").status_code == 202
        assert wait_state(c, job_id, {"done", "failed"})["state"] == "done"
    assert e.manager.wait_idle()
    with e.client(BOB) as c:
        url = c.get(f"/api/jobs/{job_id}").json()["result"]["pptx"]["url"]
        assert "?exp=" in url  # 공개 작업은 다른 사람에게도 PPT 서명 주소
    with e.client() as anon:
        assert anon.get(url).status_code == 200


def test_bad_bodies_are_rejected_and_nothing_is_written(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e)
    before = e.meta(job_id)
    with e.client(ALICE) as c:
        for r in (set_vis(c, job_id, "everyone"), set_vis(c, job_id, None), c.post(f"/api/jobs/{job_id}/visibility", json={"visibility": "public", "owner": BOB}),
                  c.post(f"/api/jobs/{job_id}/visibility", content=b"public"), c.post(f"/api/jobs/{job_id}/visibility?x=1", json={"visibility": "public"}),
                  c.post(f"/api/jobs/{job_id}/visibility", content=b"{" * 300, headers={"content-type": "application/json"})):
            assert r.status_code == 400 and r.json()["error"] == "bad_request"
        assert set_vis(c, "a" * 32, "public").status_code == 404
    assert e.meta(job_id) == before


def test_examples_cannot_change_visibility(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e)
    meta = {k: v for k, v in e.meta(job_id).items() if k != "owner"} | {"kind": "example"}
    (e.root / job_id / "job.json").write_text(json.dumps(meta), encoding="utf-8")
    with e.client(ADMIN) as c:
        assert set_vis(c, job_id, "private").json()["error"] == "bad_request"


def test_legacy_owner_public_becomes_admin_only_when_made_private(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e)
    e.set_owner(job_id, "public")
    with e.client(BOB) as c:
        assert c.get(f"/api/jobs/{job_id}").json()["visibility"] == "public"
    with e.client(ADMIN) as c:
        assert set_vis(c, job_id, "private").status_code == 200
    assert "owner" not in e.meta(job_id) and e.meta(job_id)["visibility"] == "private"
    with e.client(BOB) as c:
        assert c.get(f"/api/jobs/{job_id}").status_code == 404


def test_job_list_tells_whether_the_viewer_is_admin(tmp_path):
    """마이페이지: 관리자는 남의 공개 영상(scope public)까지 모두 보여 주려고 목록에 admin 을 싣는다."""
    e = Env(tmp_path)
    job_id = made_by(e)
    with e.client(ALICE) as c:
        assert set_vis(c, job_id, "public").status_code == 200
        assert c.get("/api/jobs").json()["admin"] is False
    with e.client(ADMIN) as c:
        body = c.get("/api/jobs").json()
        assert body["admin"] is True and body["jobs"][0]["scope"] == "public"


def test_without_login_responses_have_no_sharing_fields(tmp_path):
    app, manager, _ = make(tmp_path, real_storage_dir=tmp_path / "real")
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        body = wait_state(c, job_id, {"done", "failed"})
        assert body["state"] == "done" and not {"visibility", "owner", "can_edit"} & set(body)
        assert not {"visibility", "owner"} & set(c.get("/api/jobs").json()["jobs"][0])
        assert "admin" not in c.get("/api/jobs").json()  # 로그인이 꺼진 서버의 목록은 예전과 같다
        assert manager.wait_idle()

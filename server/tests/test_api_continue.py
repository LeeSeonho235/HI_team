"""이어서 만들기(GET /api/jobs/{id}/inputs, /inputs/{n}, get_job 의 can_continue). 가짜 렌더러, 외부 호출 없음, 이메일은 example.com 가짜 값.
서버에는 새 작업·폴더·사용량을 만들지 않고 읽기만 한다."""

import json

import pytest
from fastapi.testclient import TestClient
from test_api import upload, wait_state
from test_api_doc import MD, make, post_doc, review_job
from test_auth import ADMIN, ALICE, BOB, Env, made_by

from api import doc_flow

pytestmark = pytest.mark.skipif(not MD.exists(), reason="samples/ missing")


def doc_job(client, **kw):
    job_id, body = review_job(client, **kw)
    assert body["state"] == "review"
    return job_id


def rewrite_meta(root, job_id, **changes):
    path = root / job_id / "job.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**meta, **changes}), encoding="utf-8")


# ---------------------------------------------------------------- 로그인 꺼짐 (예전 서버)


def test_inputs_lists_names_topic_minutes_and_returns_original_bytes(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        job_id = doc_job(c, minutes="3")
        body = c.get(f"/api/jobs/{job_id}/inputs").json()
        assert body["topic"] == "사내 보안 수칙" and body["minutes"] == 3
        assert body["files"] == [{"n": 1, "name": MD.name, "size": MD.stat().st_size}]
        r = c.get(f"/api/jobs/{job_id}/inputs/1")
        assert r.status_code == 200 and r.content == MD.read_bytes()  # 올린 바이트 그대로
        assert MD.name in r.headers["content-disposition"]
        assert manager.wait_idle()


def test_inputs_is_read_only_and_creates_nothing(tmp_path):
    app, manager, settings = make(tmp_path)
    root = settings.resolved_jobs_dir()
    with TestClient(app) as c:
        job_id = doc_job(c)
        before = sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))
        c.get(f"/api/jobs/{job_id}/inputs")
        c.get(f"/api/jobs/{job_id}/inputs/1")
        c.get(f"/api/jobs/{job_id}")
        assert sorted(p.relative_to(root).as_posix() for p in root.rglob("*")) == before
        assert len(list(root.iterdir())) == 1
        assert manager.wait_idle()


def test_auto_topic_is_not_carried_over(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        job_id = doc_job(c, topic="")
        meta = json.loads((settings.resolved_jobs_dir() / job_id / "job.json").read_text(encoding="utf-8"))
        assert meta["topic_auto"] is True and meta["topic"]
        assert c.get(f"/api/jobs/{job_id}/inputs").json()["topic"] == ""  # 새로 문서에서 정하게 둔다
        assert manager.wait_idle()


def test_no_video_outline_or_credit_fields_in_the_answer(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        job_id = doc_job(c)
        assert set(c.get(f"/api/jobs/{job_id}/inputs").json()) == {"topic", "minutes", "files"}
        assert manager.wait_idle()


def test_can_continue_conditions(tmp_path):
    app, manager, settings = make(tmp_path)
    root = settings.resolved_jobs_dir()
    with TestClient(app) as c:
        doc = doc_job(c)
        assert c.get(f"/api/jobs/{doc}").json()["can_continue"] is True
        deck = upload(c).json()["job_id"]
        assert wait_state(c, deck, {"done", "failed"})["state"] == "done"
        body = c.get(f"/api/jobs/{deck}").json()
        assert "can_continue" not in body  # PPT 작업은 거짓: 필드 자체가 없다
        for path in (f"/api/jobs/{deck}/inputs", f"/api/jobs/{deck}/inputs/1"):
            r = c.get(path)
            assert r.status_code == 404 and r.json()["error"] == "job_not_found"
        rewrite_meta(root, doc, kind="example")  # 공개 예시
        assert "can_continue" not in c.get(f"/api/jobs/{doc}").json()
        assert c.get(f"/api/jobs/{doc}/inputs").status_code == 404
        rewrite_meta(root, doc, kind="upload")
        assert c.get(f"/api/jobs/{doc}").json()["can_continue"] is True
        for f in (root / doc / "inputs").iterdir():  # 원본 자료가 없으면 거짓
            f.unlink()
        assert "can_continue" not in c.get(f"/api/jobs/{doc}").json()
        assert c.get(f"/api/jobs/{doc}/inputs").status_code == 404
        assert manager.wait_idle()


def test_get_job_is_unchanged_when_false(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        deck = upload(c).json()["job_id"]
        wait_state(c, deck, {"done", "failed"})
        assert set(c.get(f"/api/jobs/{deck}").json()) == {"job_id", "name", "created_at", "kind", "flow", "state", "stage", "updated_at", "stages", "mode", "result"}
        assert manager.wait_idle()


def test_bad_file_numbers_and_job_ids(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        job_id = doc_job(c)
        for n in ("0", "2", "999", "1a", "01x", "-1", "%2e%2e", "1.md", "0001"):
            r = c.get(f"/api/jobs/{job_id}/inputs/{n}")
            assert r.status_code in (404, 422) and r.content != MD.read_bytes(), n
        for bad in ("../x", "a" * 32, "ZZ"):
            assert c.get(f"/api/jobs/{bad}/inputs").status_code == 404
        assert manager.wait_idle()


def test_symlinks_are_not_followed(tmp_path):
    app, manager, settings = make(tmp_path)
    root = settings.resolved_jobs_dir()
    secret = tmp_path / "secret.md"
    secret.write_text("비밀 내용", encoding="utf-8")
    with TestClient(app) as c:
        job_id = doc_job(c)
        inputs = root / job_id / "inputs"
        (inputs / "02.md").symlink_to(secret)  # 밖을 가리키는 링크
        assert [f["n"] for f in doc_flow.continue_inputs(root / job_id)] == [1]
        assert c.get(f"/api/jobs/{job_id}/inputs/2").status_code == 404
        assert [f["n"] for f in c.get(f"/api/jobs/{job_id}/inputs").json()["files"]] == [1]
        # inputs 폴더 자체를 링크로 바꾸면 아무것도 내주지 않는다
        real = root / job_id / "inputs_real"
        inputs_path = root / job_id / "inputs"
        for f in inputs_path.iterdir():
            f.unlink() if f.is_symlink() else None
        inputs_path.rename(real)
        inputs_path.symlink_to(tmp_path)
        assert c.get(f"/api/jobs/{job_id}/inputs").status_code == 404
        assert c.get(f"/api/jobs/{job_id}/inputs/1").status_code == 404
        assert "can_continue" not in c.get(f"/api/jobs/{job_id}").json()
        assert manager.wait_idle()


def test_stored_name_is_used_when_job_json_has_no_names(tmp_path):
    app, manager, settings = make(tmp_path)
    root = settings.resolved_jobs_dir()
    with TestClient(app) as c:
        job_id = doc_job(c)
        rewrite_meta(root, job_id, files=[])
        assert c.get(f"/api/jobs/{job_id}/inputs").json()["files"][0]["name"] == "01.md"
        assert manager.wait_idle()


# ---------------------------------------------------------------- 로그인 켜짐: 소유자와 관리자만


def test_owner_and_admin_get_inputs_others_get_job_not_found(tmp_path):
    e = Env(tmp_path)
    with e.client(ALICE) as c:
        job_id = doc_job(c)
        assert c.get(f"/api/jobs/{job_id}").json()["can_continue"] is True
        assert c.get(f"/api/jobs/{job_id}/inputs").status_code == 200
        assert c.get(f"/api/jobs/{job_id}/inputs/1").content == MD.read_bytes()
    assert e.manager.wait_idle()
    with e.client(ADMIN) as c:  # 관리자는 남의 작업도 받는다
        assert c.get(f"/api/jobs/{job_id}/inputs").status_code == 200
        assert c.get(f"/api/jobs/{job_id}/inputs/1").content == MD.read_bytes()
        assert c.get(f"/api/jobs/{job_id}").json()["can_continue"] is True
    with e.client(BOB) as c:
        for path in (f"/api/jobs/{job_id}/inputs", f"/api/jobs/{job_id}/inputs/1"):
            r = c.get(path)
            assert r.status_code == 404 and r.json()["error"] == "job_not_found"
    with e.client() as anon:
        for path in (f"/api/jobs/{job_id}/inputs", f"/api/jobs/{job_id}/inputs/1"):
            r = anon.get(path)
            assert r.status_code == 401 and r.json()["error"] == "login_required"


def test_public_and_example_jobs_hide_inputs_and_button_from_other_users(tmp_path):
    e = Env(tmp_path)
    with e.client(ALICE) as c:
        job_id = doc_job(c)
    assert e.manager.wait_idle()
    e.set_owner(job_id, "PUBLIC")
    with e.client(BOB) as c:
        body = c.get(f"/api/jobs/{job_id}").json()  # 공개 작업은 볼 수 있지만 버튼은 없다
        assert "can_continue" not in body
        r = c.get(f"/api/jobs/{job_id}/inputs")
        assert r.status_code == 404 and r.json()["error"] == "job_not_found"
        assert c.get(f"/api/jobs/{job_id}/inputs/1").status_code == 404
    with e.client(ADMIN) as c:  # 관리자는 공개 작업도 이어서 만들 수 있다
        assert c.get(f"/api/jobs/{job_id}").json()["can_continue"] is True
    rewrite_meta(e.root, job_id, kind="example", owner="alice@example.com")
    with e.client(BOB) as c:
        assert "can_continue" not in c.get(f"/api/jobs/{job_id}").json()
        assert c.get(f"/api/jobs/{job_id}/inputs").status_code == 404
    with e.client(ALICE) as c:  # 예시로 등록된 작업은 주인에게도 버튼이 없다
        assert "can_continue" not in c.get(f"/api/jobs/{job_id}").json()
        assert c.get(f"/api/jobs/{job_id}/inputs").status_code == 404


def test_ppt_job_never_has_the_button_even_for_the_owner(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e, ALICE)
    with e.client(ALICE) as c:
        assert "can_continue" not in c.get(f"/api/jobs/{job_id}").json()
        assert c.get(f"/api/jobs/{job_id}/inputs").status_code == 404
    with e.client(ADMIN) as c:
        assert "can_continue" not in c.get(f"/api/jobs/{job_id}").json()

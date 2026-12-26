"""시청자 명단 (api/learning.py, docs/visibility/README.md "시청자 명단"): 만든 사람·관리자만 보고 고친다. 확인용이라 볼 수 있는지와 상관없다.
명단은 <작업>/learning/viewers.json 에만 두고 수강 현황 응답으로만 나간다. 가짜 로그인(test_auth 의 가짜 JWKS)과 가짜 렌더러만 쓴다.
이메일은 모두 example.com 가짜 값이다."""

import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_api import make, upload, wait_state
from test_api_continue import doc_job
from test_api_doc import MD, post_doc
from test_auth import ADMIN, ALICE, BOB, OUTSIDER, Env, made_by

from api import learning

CASES = json.loads((Path(__file__).resolve().parents[2] / "shared" / "viewer_email_cases.json").read_text(encoding="utf-8"))
CAROL, DAVE = "carol@example.com", "dave@example.com"
MISSING = "f" * 32


def viewers(c, job_id, **body):
    return c.post(f"/api/jobs/{job_id}/learning/viewers", json=body)


def report(c, job_id):
    return c.get(f"/api/jobs/{job_id}/learning/report")


def saved(e, job_id):
    p = e.root / job_id / "learning" / "viewers.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def set_vis(c, job_id, value):
    return c.post(f"/api/jobs/{job_id}/visibility", json={"visibility": value})


def test_owner_and_admin_add_and_remove_viewers(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e)
    meta = e.meta(job_id)
    with e.client(ALICE) as c:
        assert report(c, job_id).json()["viewers"] == []
        r = viewers(c, job_id, add=[" Carol@Example.com ", BOB, "bob@EXAMPLE.com"])  # 대소문자·공백·중복 정리
        assert r.status_code == 200 and r.json() == {"viewers": [BOB, CAROL], "added": 2, "existing": 0}
        assert viewers(c, job_id, add=[BOB, DAVE]).json() == {"viewers": [BOB, CAROL, DAVE], "added": 1, "existing": 1}
        assert report(c, job_id).json()["viewers"] == [BOB, CAROL, DAVE]
    file = saved(e, job_id)
    assert file["emails"] == [BOB, CAROL, DAVE] and file["updated_at"]
    assert e.meta(job_id) == meta  # job.json 에는 쓰지 않는다
    with e.client(ADMIN) as c:
        assert report(c, job_id).json()["viewers"] == [BOB, CAROL, DAVE]
        assert viewers(c, job_id, remove="CAROL@example.com").json() == {"viewers": [BOB, DAVE], "removed": True}
        assert viewers(c, job_id, remove=CAROL).json() == {"viewers": [BOB, DAVE], "removed": False}
    assert saved(e, job_id)["emails"] == [BOB, DAVE]


@pytest.mark.parametrize("vis", ["link", "public"])
def test_others_cannot_see_or_change_the_list_or_tell_that_it_exists(tmp_path, vis):
    e = Env(tmp_path)  # 서명 주소의 시각(e.now)이 고정이라 같은 요청은 같은 응답이다
    job_id = made_by(e)
    with e.client(ALICE) as c:
        assert set_vis(c, job_id, vis).status_code == 200
        assert c.post(f"/api/jobs/{job_id}/learning", json={"quiz": True}).status_code == 200

    def bob_sees():
        with e.client(BOB) as c:
            return [(r.status_code, r.text) for r in (
                c.get(f"/api/jobs/{job_id}"), c.get(f"/api/jobs/{job_id}/lectures/1/learn"), c.get("/api/jobs"),
                report(c, job_id), c.get(f"/api/jobs/{job_id}/learning/viewers"))]  # fmt: skip

    before = bob_sees()
    with e.client(ALICE) as c:
        assert viewers(c, job_id, add=[CAROL, DAVE]).status_code == 200
    after = bob_sees()
    assert after == before  # 명단이 생겨도 받는 응답이 같다 (있는지 알 수 없다)
    assert after[0][0] == 200 and not any(CAROL in text or DAVE in text for _, text in after)
    with e.client(BOB) as c:
        r = report(c, job_id)
        assert r.status_code == 404 and r.json() == report(c, MISSING).json()  # 없는 작업과 같은 404
        for body in ({"add": [BOB]}, {"remove": CAROL}, {"add": ["not-an-email"]}):
            r, gone = viewers(c, job_id, **body), viewers(c, MISSING, **body)
            assert r.status_code == 404 and r.json()["error"] == "job_not_found" and r.json() == gone.json(), body
    with e.client() as anon:
        assert viewers(anon, job_id, add=[BOB]).json()["error"] == "login_required"
        assert report(anon, job_id).json()["error"] == "login_required"
    with e.client(OUTSIDER) as c:
        assert viewers(c, job_id, add=[BOB]).json()["error"] == "forbidden"
    assert saved(e, job_id)["emails"] == [CAROL, DAVE]


def test_status_job_list_and_learn_never_carry_the_list_even_for_the_owner(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e)
    with e.client(ALICE) as c:
        assert viewers(c, job_id, add=[CAROL]).status_code == 200
        for r in (c.get(f"/api/jobs/{job_id}"), c.get("/api/jobs"), c.get(f"/api/jobs/{job_id}/lectures/1/learn")):
            assert r.status_code == 200 and CAROL not in r.text and "viewers" not in r.text
    with e.client(BOB) as c:  # 나만 보기: 남의 명단은 404
        assert report(c, job_id).json()["error"] == "job_not_found"
        assert viewers(c, job_id, add=[BOB]).json()["error"] == "job_not_found"


def test_removing_someone_keeps_their_watch_record(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e)
    with e.client(ALICE) as c:
        assert set_vis(c, job_id, "link").status_code == 200
        assert viewers(c, job_id, add=[BOB, CAROL]).status_code == 200
    with e.client(BOB) as c:  # 명단과 상관없이 링크로 본다
        assert c.post(f"/api/jobs/{job_id}/lectures/1/watch", json={"position": 2}).status_code == 200
    watch = e.root / job_id / "learning" / "watch_1.json"
    before = watch.read_bytes()
    with e.client(ALICE) as c:
        assert viewers(c, job_id, remove=BOB).json()["viewers"] == [CAROL]
        rep = report(c, job_id).json()
        assert rep["viewers"] == [CAROL] and [u["user"] for u in rep["lectures"][0]["users"]] == [BOB]
    assert watch.read_bytes() == before


def test_being_on_the_list_does_not_open_a_private_video(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e)
    with e.client(ALICE) as c:
        assert viewers(c, job_id, add=[BOB]).status_code == 200
    with e.client(BOB) as c:
        for r in (c.get(f"/api/jobs/{job_id}"), c.get(f"/api/jobs/{job_id}/lectures/1/learn"),
                  c.post(f"/api/jobs/{job_id}/lectures/1/watch", json={"position": 1})):  # fmt: skip
            assert r.status_code == 404 and r.json()["error"] == "job_not_found"


def test_bad_bodies_change_nothing(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e)
    url = f"/api/jobs/{job_id}/learning/viewers"
    with e.client(ALICE) as c:
        assert viewers(c, job_id, add=[CAROL]).status_code == 200
        before = saved(e, job_id)
        for body in ({}, {"add": [CAROL], "remove": CAROL}, {"add": []}, {"add": CAROL}, {"add": [1]}, {"add": [None]},
                     {"remove": ["x"]}, {"remove": ""}, {"set": [CAROL]}, [CAROL], "x"):  # fmt: skip
            r = c.post(url, json=body)
            assert r.status_code == 400 and r.json()["error"] == "bad_viewers", body
        assert c.post(url, content=b"{not json", headers={"content-type": "application/json"}).json()["error"] == "bad_viewers"
        r = viewers(c, job_id, add=[DAVE, "a@b", "홍길동", "가@나.com"])  # 틀린 것은 보낸 글 그대로 알려 준다
        assert r.status_code == 400 and r.json()["error"] == "bad_viewers" and r.json()["invalid"] == ["a@b", "홍길동", "가@나.com"]
        r = viewers(c, job_id, add=[f"x{i}@example.com" for i in range(30)] + [f"bad{i}" for i in range(30)])
        assert r.json()["invalid"] == [f"bad{i}" for i in range(learning.INVALID_SHOWN)]
        assert c.post(url, content=b"x", headers={"content-type": "text/plain"}).json()["error"] == "bad_form"
        assert c.post(url + "?x=1", json={"add": [DAVE]}).json()["error"] == "unsupported_param"
        big = {"add": ["a" * 60 + f"{i:04d}@example.com" for i in range(1100)]}  # 64 KiB 를 넘는다
        r = c.post(url, json=big)
        assert r.status_code == 413 and r.json()["error"] == "approve_body_too_large"
    assert saved(e, job_id) == before


def test_list_holds_up_to_200_and_refuses_more_without_cutting(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e)
    emails = [f"user{i:03d}@example.com" for i in range(learning.VIEWERS_MAX)]
    with e.client(ALICE) as c:
        assert viewers(c, job_id, add=emails[:190]).json()["added"] == 190
        r = viewers(c, job_id, add=emails[190:] + [f"more{i}@example.com" for i in range(10)])
        assert r.status_code == 400 and r.json()["error"] == "viewers_too_many" and (r.json()["max"], r.json()["current"]) == (200, 190)
        assert len(saved(e, job_id)["emails"]) == 190  # 잘라서 넣지 않는다
        r = viewers(c, job_id, add=emails[185:])  # 5명은 이미 있고 10명이 새로: 딱 200명
        assert (r.json()["added"], r.json()["existing"], len(r.json()["viewers"])) == (10, 5, 200)
        assert viewers(c, job_id, add=[emails[0]]).json()["added"] == 0  # 꽉 찼어도 이미 있는 사람은 된다
        assert viewers(c, job_id, add=["one-more@example.com"]).json()["error"] == "viewers_too_many"
    assert len(saved(e, job_id)["emails"]) == 200


def test_examples_refuse_a_list(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e)
    meta = {k: v for k, v in e.meta(job_id).items() if k != "owner"} | {"kind": "example"}
    (e.root / job_id / "job.json").write_text(json.dumps(meta), encoding="utf-8")
    with e.client(ADMIN) as c:
        assert viewers(c, job_id, add=[CAROL]).json()["error"] == "bad_viewers"
    assert saved(e, job_id) is None


def test_broken_file_reads_as_empty_and_bad_values_are_dropped(tmp_path):
    job = tmp_path / "job"
    (job / "learning").mkdir(parents=True)
    path = learning.viewers_path(job)
    assert learning.load_viewers(job) == []
    for raw in ("{", "[]", '{"emails": "x"}'):
        path.write_text(raw, encoding="utf-8")
        assert learning.load_viewers(job) == []
    path.write_text(json.dumps({"emails": [CAROL, "BOB@example.com", "bad", 3, CAROL]}), encoding="utf-8")
    assert learning.load_viewers(job) == [BOB, CAROL]


@pytest.mark.parametrize(("raw", "want"), CASES["normalize"], ids=[str(i) for i in range(len(CASES["normalize"]))])
def test_email_rules_match_the_shared_cases(raw, want):
    """화면(src/lib/learning.test.js)도 같은 파일을 읽는다: 화면이 맞다고 한 이메일을 서버가 거절하지 않게."""
    assert learning.normalize_email(raw) == want


def test_deleting_the_job_removes_the_list(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e)
    with e.client(ALICE) as c:
        assert viewers(c, job_id, add=[CAROL]).status_code == 200
        assert c.delete(f"/api/jobs/{job_id}").json()["deleted"] is True
    assert not (e.root / job_id).exists() and not list(e.root.glob(".deleting-*"))


@pytest.mark.skipif(not MD.exists(), reason="samples/ missing")
def test_continue_does_not_copy_the_list(tmp_path):
    e = Env(tmp_path)
    with e.client(ALICE) as c:
        prev = doc_job(c)
        assert viewers(c, prev, add=[CAROL]).status_code == 200
        r = post_doc(c, files=(MD,), from_job=prev)
        assert r.status_code == 202, r.text
        cur = r.json()["job_id"]
        assert wait_state(c, cur, {"review", "failed"})["state"] == "review"
        assert e.meta(cur)["continued_from"] == prev
        assert not (e.root / cur / "learning" / "viewers.json").exists()
        assert report(c, cur).json()["viewers"] == []
        assert report(c, prev).json()["viewers"] == [CAROL]
    assert e.manager.wait_idle()


def test_without_login_report_and_routes_are_unchanged(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        assert wait_state(c, job_id, {"done", "failed"})["state"] == "done"
        assert manager.wait_idle()
        assert set(report(c, job_id).json()) == {"learning", "lectures"}  # viewers 가 없다 (예전과 같다)
        r, unknown = viewers(c, job_id, add=[CAROL]), c.post(f"/api/jobs/{job_id}/learning/nothing", json={"add": [CAROL]})
        assert r.status_code == unknown.status_code == 404 and r.json() == unknown.json()  # 명단 주소가 없다
    assert not (settings.resolved_jobs_dir() / job_id / "learning" / "viewers.json").exists()


def test_list_emails_never_reach_the_server_log(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    e = Env(tmp_path)
    job_id = made_by(e)
    with e.client(ALICE) as c:
        assert viewers(c, job_id, add=[CAROL, "Dave@Example.com"]).status_code == 200
        assert viewers(c, job_id, add=["secret-typo@example"]).status_code == 400
        assert viewers(c, job_id, remove=CAROL).status_code == 200
        assert report(c, job_id).status_code == 200
    text = caplog.text.lower()
    assert "viewers added (2)" in text and "viewers removed (1)" in text  # 바꾼 사실은 숫자로만 남는다
    for s in (CAROL, DAVE, "secret-typo"):
        assert s not in text


def test_done_still_needs_the_whole_video_and_every_answer(tmp_path):
    """명단에 있어도 '완료' 기준은 그대로: 끝까지 보고 문제에 모두 답해야 completed_at 이 생긴다."""
    e = Env(tmp_path)
    job_id = made_by(e)
    with e.client(ALICE) as c:
        assert set_vis(c, job_id, "link").status_code == 200
        assert c.post(f"/api/jobs/{job_id}/learning", json={"quiz": True}).status_code == 200
        assert viewers(c, job_id, add=[BOB]).status_code == 200
    with e.client(BOB) as c:
        learn = c.get(f"/api/jobs/{job_id}/lectures/1/learn").json()
        duration, questions = learn["record"]["duration"], learn["questions"]
        assert questions
        rec = {"max_sec": duration, "updated_at": "2026-12-24T00:00:00+00:00"}  # 끝까지 본 기록 (재생 시간을 기다리지 않으려고 직접 쓴다)
        (e.root / job_id / "learning" / "watch_1.json").write_text(json.dumps({"users": {BOB: rec}}), encoding="utf-8")
        got = c.post(f"/api/jobs/{job_id}/lectures/1/watch", json={"position": duration}).json()["record"]
        assert got["max_sec"] == duration and got["completed_at"] is None  # 문제가 남았다
        for q in questions:
            got = c.post(f"/api/jobs/{job_id}/lectures/1/quiz/answer", json={"id": q["id"], "choice": 0}).json()["record"]
        assert got["completed_at"]  # 틀린 답이어도 모두 답하면 완료
    with e.client(ALICE) as c:
        users = report(c, job_id).json()["lectures"][0]["users"]
        assert [u["user"] for u in users] == [BOB] and users[0]["completed_at"]

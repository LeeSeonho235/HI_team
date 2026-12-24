"""영상 공개 범위 (docs/visibility/README.md): 나만 보기 / 링크 공개 / 전체 공개. 전체 공개는 GET 전부를, 링크 공개는 영상·자막·문제·자기 기록만 보고, 고치기는 소유자와 관리자만.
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


# ---------------------------------------------------------------- 링크 공개 (visibility: link)
# 주소(#job=…)를 받은 로그인한 허용 사용자는 영상·자막·확인 문제·자기 수강 기록만. 목록에는 안 나오고, 대본·목차·원본·읽는 법·PPT·수정·수강 현황은 404.


def link_job(e, email=ALICE):
    job_id = made_by(e, email)
    with e.client(email) as c:
        assert set_vis(c, job_id, "link").json() == {"visibility": "link"}
    return job_id


def test_link_job_shows_link_to_the_owner_and_admin_but_stays_out_of_other_lists(tmp_path):
    e = Env(tmp_path)
    job_id = link_job(e)
    assert (e.meta(job_id)["visibility"], e.meta(job_id)["owner"]) == ("link", ALICE)  # 만든 사람은 그대로
    with e.client(ALICE) as c:
        body = c.get(f"/api/jobs/{job_id}").json()
        assert (body["visibility"], body["owner"], body["can_edit"]) == ("link", ALICE, True)
        row = c.get("/api/jobs").json()["jobs"][0]
        assert (row["scope"], row["visibility"], row["owner"]) == ("mine", "link", ALICE)
    with e.client(BOB) as c:
        assert c.get("/api/jobs").json()["jobs"] == []  # 둘러보기·다른 사람 목록에는 없다
    with e.client(ADMIN) as c:
        row = c.get("/api/jobs").json()["jobs"][0]
        assert (row["scope"], row["visibility"], row["owner"]) == ("other", "link", ALICE)  # 관리자 마이페이지의 남의 영상
        assert c.get(f"/api/jobs/{job_id}").json()["can_edit"] is True


def test_link_receiver_sees_video_subtitles_quiz_and_records_only_their_own_progress(tmp_path):
    e = Env(tmp_path)
    job_id = link_job(e)
    with e.client(ALICE) as c:
        assert c.post(f"/api/jobs/{job_id}/learning", json={"required": True, "quiz": True}).status_code == 200
    with e.client(BOB) as c:
        body = c.get(f"/api/jobs/{job_id}").json()
        assert (body["visibility"], body["owner"], body["can_edit"]) == ("link", ALICE, False)
        video = body["result"]["lectures"][0]["video_url"]
        assert "?exp=" in video and c.get(f"/api/jobs/{job_id}/lectures/1/video").status_code == 200
        with e.client() as anon:
            assert anon.get(video).status_code == 200  # <video> 는 헤더 없이 서명 주소로 연다
        # 썸네일·자막은 이 가짜 작업에 파일이 없을 수 있다: 문지기는 통과한다 (job_not_found 가 아니다)
        for sub in ("thumb", "lectures/1/subtitles.vtt", "lectures/1/subtitles.en.srt", "lectures/1/preview.jpg"):
            r = c.get(f"/api/jobs/{job_id}/{sub}")
            assert r.status_code == 200 or r.json()["error"] != "job_not_found", sub
        learn = c.get(f"/api/jobs/{job_id}/lectures/1/learn").json()
        assert learn["can_edit"] is False and learn["learning"]["required"] is True and learn["questions"]
        assert "answer" not in learn["questions"][0]  # 정답은 보내지 않는다
        assert c.post(f"/api/jobs/{job_id}/lectures/1/watch", json={"position": 2}).status_code == 200
        q = learn["questions"][0]
        assert c.post(f"/api/jobs/{job_id}/lectures/1/quiz/answer", json={"id": q["id"], "choice": 1}).status_code == 200
        assert c.get(f"/api/jobs/{job_id}/learning/report").json()["error"] == "job_not_found"  # 수강 현황은 만든 사람·관리자만
    with e.client(ALICE) as c:
        users = c.get(f"/api/jobs/{job_id}/learning/report").json()["lectures"][0]["users"]
        assert [u["user"] for u in users] == [BOB] and users[0]["answered"] == 1


LINK_BLOCKED_GET = ("scenes", "scenes/1/stage", "scenes/1/image", "pronunciation", "pronunciation/stale", "deck.pptx", "inputs", "inputs/1",
                    "outline", "outline/edit", "learning/report", "lectures/1/translation/en")  # fmt: skip
LINK_BLOCKED_POST = (("scenes/1/check", {"script": "x"}), ("scenes/1/edit", {"script": "x"}), ("scenes/1/speak", {"text": "x"}),
                     ("scenes/1/assist", {"text": "x"}), ("visibility", {"visibility": "private"}), ("name", {"name": "x"}),
                     ("learning", {"quiz": False}), ("lectures/1/translate", {"lang": "en"}), ("retry", {}), ("cancel", {}), ("approve", {}),
                     ("pronunciation", {}), ("pronunciation/check", {}), ("real-estimate", {}),
                     ("learning/viewers", {"add": ["carol@example.com"]}), ("learning/viewers", {"remove": "carol@example.com"}))  # fmt: skip


def test_link_receiver_gets_the_same_404_as_a_missing_job_for_everything_else(tmp_path):
    e = Env(tmp_path)
    job_id = link_job(e)
    before = e.meta(job_id)
    missing = "f" * 32
    with e.client(BOB) as c:
        for sub in LINK_BLOCKED_GET:
            r, gone = c.get(f"/api/jobs/{job_id}/{sub}"), c.get(f"/api/jobs/{missing}/{sub}")
            assert r.status_code == 404 and r.json()["error"] == "job_not_found", sub
            if gone.json().get("error") == "job_not_found":  # 없는 작업과 같은 응답 (영상이 있는지 알 수 없다)
                assert r.json() == gone.json(), sub
        for sub, body in LINK_BLOCKED_POST:
            r = c.post(f"/api/jobs/{job_id}/{sub}", json=body)
            assert r.status_code in (403, 404) and r.json()["error"] in ("job_not_found", "forbidden"), sub
        assert c.put(f"/api/jobs/{job_id}/outline", json={}).json()["error"] == "job_not_found"
        assert c.delete(f"/api/jobs/{job_id}").json()["error"] == "job_not_found"
        assert c.get(f"/api/jobs/{job_id}").status_code == 200
        assert c.get(f"/api/jobs/{missing}").json() == c.get(f"/api/jobs/{'e' * 32}").json()
    assert e.meta(job_id) == before  # 아무것도 바뀌지 않았다


def test_link_receiver_status_has_no_script_source_names_or_signed_pptx(tmp_path):
    e = Env(tmp_path)
    with e.client(ALICE) as c:
        job_id, _ = review_job(c)  # 원본 파일 security_rules.md
        assert c.post(f"/api/jobs/{job_id}/approve").status_code == 202
        assert wait_state(c, job_id, {"done", "failed"})["state"] == "done"
    assert e.manager.wait_idle()
    with e.client(ALICE) as c:
        assert set_vis(c, job_id, "link").status_code == 200
        scripts = [s["script"] for s in c.get(f"/api/jobs/{job_id}/scenes").json()["scenes"]]
        assert scripts and all(scripts)
        assert "?exp=" in c.get(f"/api/jobs/{job_id}").json()["result"]["pptx"]["url"]  # 만든 사람은 PPT 서명 주소
        assert c.get(f"/api/jobs/{job_id}/inputs").status_code == 200
    with e.client(BOB) as c:
        r = c.get(f"/api/jobs/{job_id}")
        body, text = r.json(), r.text
        assert body["visibility"] == "link" and body["can_edit"] is False and "can_continue" not in body
        assert not any(s in text for s in scripts)  # 대본 없음
        assert "security_rules" not in text  # 원본 파일 이름 없음
        pptx = body["result"]["pptx"]["url"]
        assert pptx == f"/api/jobs/{job_id}/deck.pptx"  # 서명 없는 PPT 주소 (서명은 ?exp=…&sig=… 로 붙는다)
        assert c.get(pptx).json()["error"] == "job_not_found"
        for sub in ("outline", "inputs", "inputs/1", "scenes"):
            assert c.get(f"/api/jobs/{job_id}/{sub}").json()["error"] == "job_not_found", sub
    with e.client() as anon:
        assert anon.get(pptx).status_code == 401


def test_link_back_to_private_blocks_new_visits_but_issued_media_urls_last_until_expiry(tmp_path):
    e = Env(tmp_path)
    job_id = link_job(e)
    with e.client(BOB) as c:
        url = c.get(f"/api/jobs/{job_id}").json()["result"]["lectures"][0]["video_url"]
    with e.client(ALICE) as c:
        assert set_vis(c, job_id, "private").json() == {"visibility": "private"}
    with e.client(BOB) as c:
        for r in (c.get(f"/api/jobs/{job_id}"), c.get(f"/api/jobs/{job_id}/lectures/1/learn"), c.get(f"/api/jobs/{job_id}/lectures/1/video"),
                  c.post(f"/api/jobs/{job_id}/lectures/1/watch", json={"position": 1})):  # fmt: skip
            assert r.status_code == 404 and r.json()["error"] == "job_not_found"
    with e.client() as anon:
        assert anon.get(url).status_code == 200  # 이미 받은 서명 주소는 만료(1시간)까지 열린다 (docs/visibility/README.md)
        e.now[0] += 3601
        assert anon.get(url).status_code == 401


def test_link_needs_an_allowed_login(tmp_path):
    e = Env(tmp_path)
    job_id = link_job(e)
    with e.client() as anon:
        assert anon.get(f"/api/jobs/{job_id}").json()["error"] == "login_required"
    with e.client("mallory@example.com") as c:  # 허용 목록에 없는 계정
        r = c.get(f"/api/jobs/{job_id}")
        assert r.status_code == 403 and r.json()["error"] == "forbidden"


def test_legacy_owner_public_job_made_link_is_no_longer_public(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e)
    e.set_owner(job_id, "public")
    with e.client(ADMIN) as c:
        assert set_vis(c, job_id, "link").json() == {"visibility": "link"}
    assert "owner" not in e.meta(job_id) and e.meta(job_id)["visibility"] == "link"
    with e.client(BOB) as c:
        body = c.get(f"/api/jobs/{job_id}").json()
        assert (body["visibility"], body["can_edit"]) == ("link", False)
        assert c.get(f"/api/jobs/{job_id}/scenes").status_code == 404 and c.get("/api/jobs").json()["jobs"] == []


def test_link_is_refused_for_bad_spellings_and_examples(tmp_path):
    e = Env(tmp_path)
    job_id = made_by(e)
    before = e.meta(job_id)
    with e.client(ALICE) as c:
        for v in ("Link", "LINK", "links", " link", "link "):
            r = set_vis(c, job_id, v)
            assert r.status_code == 400 and r.json()["error"] == "bad_request", v
    assert e.meta(job_id) == before
    meta = {k: v for k, v in before.items() if k != "owner"} | {"kind": "example"}
    (e.root / job_id / "job.json").write_text(json.dumps(meta), encoding="utf-8")
    with e.client(ADMIN) as c:
        assert set_vis(c, job_id, "link").json()["error"] == "bad_request"


def test_without_login_link_is_refused_like_before(tmp_path):
    app, manager, settings = make(tmp_path, real_storage_dir=tmp_path / "real")
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        assert wait_state(c, job_id, {"done", "failed"})["state"] == "done"
        r = c.post(f"/api/jobs/{job_id}/visibility", json={"visibility": "link"})
        assert r.status_code == 400 and r.json()["error"] == "bad_request"
        assert manager.wait_idle()
    assert "visibility" not in json.loads((settings.resolved_jobs_dir() / job_id / "job.json").read_text(encoding="utf-8"))

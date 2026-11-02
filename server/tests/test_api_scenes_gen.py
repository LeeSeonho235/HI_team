"""장면 구성이 목차를 못 받을 때(ScenesGenError): 500 internal_error 가 아니라 422 scenes_gen_failed 로 안내한다.
가짜 낱말만 쓴다. 진짜 Claude·ElevenLabs 호출 없음 (test_api_real 의 가짜 video_fn, 네트워크 함수는 부르면 실패)."""

import pytest
from fastapi.testclient import TestClient
from test_api import GOOD, wait_state
from test_api_doc import MD, review_job
from test_api_doc import make as make_mock
from test_api_real import HDR, build, estimate, no_network, read, tree, wait_done  # noqa: F401

pytestmark = pytest.mark.skipif(not MD.exists() or not GOOD.exists(), reason="samples/ missing")

AUTO = {"web_real_auto": True}
LONG_WORD_POINT = "다차하파 파나마나 아파아 아카사파 라나아가하사사차파파가타아마타파 라차나바가가 가카자가사카라사타가자라파"  # 한 장면에 안 들어가고 둘로 나누면 들어간다
NO_FIT_WORD = "W" * 58  # 나눌 곳도 없고 한 장면에도 안 들어간다
MESSAGE = "목차 글 일부가 화면에 들어가지 않습니다. 해당 항목을 줄이거나 나눠 다시 올려 주세요"


def add_point(c, job_id, text):
    """review 대기 목차의 첫 섹션 끝에 핵심 내용 하나를 더한다 (PUT /outline)."""
    view = c.get(f"/api/jobs/{job_id}/outline/edit").json()
    body = {"base_sha256": view["base_sha256"], "title": view["title"], "objectives": list(view["objectives"]),
            "sections": [{"title": s["title"], "points": [{"text": p["text"], "from": p["id"]} for p in s["points"]]} for s in view["sections"]]}  # fmt: skip
    body["sections"][0]["points"].append({"text": text, "from": None})
    r = c.put(f"/api/jobs/{job_id}/outline", json=body)
    assert r.status_code == 200, r.text


def assert_scenes_gen_failed(r):
    assert r.status_code == 422, r.text
    assert r.json() == {"error": "scenes_gen_failed", "message": MESSAGE}
    assert "WWWWWWWWWW" not in r.text and "다차하파" not in r.text  # 원인 글은 응답에 없다


def test_long_word_point_is_split_and_the_mock_approve_finishes(tmp_path):
    app, manager, _ = make_mock(tmp_path)
    with TestClient(app) as c:
        job_id, _ = review_job(c)
        add_point(c, job_id, LONG_WORD_POINT)
        assert c.post(f"/api/jobs/{job_id}/approve").status_code == 202
        assert wait_state(c, job_id, {"done", "failed"})["state"] == "done"
        assert manager.wait_idle()


def test_mock_approve_with_an_unfixable_point_is_422_and_stays_in_review(tmp_path):
    app, manager, settings = make_mock(tmp_path)
    with TestClient(app) as c:
        job_id, _ = review_job(c)
        add_point(c, job_id, NO_FIT_WORD)
        folder = settings.resolved_jobs_dir() / job_id
        before = tree(folder)
        assert_scenes_gen_failed(c.post(f"/api/jobs/{job_id}/approve"))
        assert c.get(f"/api/jobs/{job_id}").json()["state"] == "review" and tree(folder) == before
        assert manager.wait_idle()
        assert c.post(f"/api/jobs/{job_id}/approve").status_code == 422  # review 로 돌려놨으니 다시 눌러도 같은 안내


def test_real_estimate_and_real_approve_are_422_not_internal_error(tmp_path):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        add_point(c, job_id, NO_FIT_WORD)
        before = tree(e.root / job_id)
        assert_scenes_gen_failed(estimate(c, job_id))
        assert_scenes_gen_failed(c.post(f"/api/jobs/{job_id}/real-approve", headers=HDR, json={"estimate_hash": "0" * 64}))
        assert c.get(f"/api/jobs/{job_id}").json()["state"] == "review" and tree(e.root / job_id) == before
        assert e.video.real_runs == [] and not (tmp_path / "real").exists()  # 호출 0회, 예약 없음
        assert e.manager.wait_idle()


def test_auto_approve_is_422_without_any_reservation(tmp_path):
    e = build(tmp_path, **AUTO)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        add_point(c, job_id, NO_FIT_WORD)
        before = tree(e.root / job_id)
        assert_scenes_gen_failed(c.post(f"/api/jobs/{job_id}/approve"))
        assert c.get(f"/api/jobs/{job_id}").json()["state"] == "review" and tree(e.root / job_id) == before
        assert e.video.real_runs == [] and e.video.calls and all(kw["dry_run"] for kw in e.video.calls)  # 예상(dry-run)뿐, 진짜 실행 없음
        assert not (e.settings.resolved_real_dir() / f"usage-{e.usage.day()}.json").exists()  # 예약도 시작 횟수도 없다
        assert e.manager.wait_idle()


def test_auto_approve_with_a_splittable_point_runs_real(tmp_path):
    e = build(tmp_path, **AUTO)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        add_point(c, job_id, LONG_WORD_POINT)
        assert c.post(f"/api/jobs/{job_id}/approve").status_code == 202
        assert wait_done(c, job_id)["state"] == "done"
        assert e.manager.wait_idle()
    assert len(e.video.real_runs) == 1


def test_split_scenes_over_max_scenes_are_rejected_by_the_existing_limit(tmp_path):
    e = build(tmp_path, **AUTO)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        add_point(c, job_id, LONG_WORD_POINT)
        scenes = estimate(c, job_id).json()["estimate"]["scenes"]  # 나뉜 장면까지 센 수
        e.settings.real_max_scenes = scenes - 1
        before = tree(e.root / job_id)
        r = c.post(f"/api/jobs/{job_id}/approve")
        assert r.status_code == 400 and r.json()["error"] == "estimate_exceeded" and "max_scenes_exceeded" in r.json()["exceeded"]
        assert c.get(f"/api/jobs/{job_id}").json()["state"] == "review" and tree(e.root / job_id) == before
        assert e.video.real_runs == [] and not (e.settings.resolved_real_dir() / f"usage-{e.usage.day()}.json").exists()
        assert e.manager.wait_idle()

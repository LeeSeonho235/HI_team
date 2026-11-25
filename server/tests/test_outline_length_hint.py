"""목차 분량 안내(length_hint)와 분량 바꾸기(PUT /outline/minutes). 계산은 순수 함수, API 는 TestClient + 가짜 렌더러. 실제 호출 0회."""

import json

import pytest
from fastapi.testclient import TestClient
from test_api import GOOD
from test_api_doc import MD, make, post_doc, review_job
from test_outline_edit import _body, _put, _put_body, _read, _snapshot

from api.doc_flow import length_hint
from pipeline import length_fit
from pipeline.length_fit import cap_seconds, estimate_outline_seconds, recommended_minutes
from pipeline.outline import budget, content_sha256, MAX_MINUTES, MIN_MINUTES
from pipeline.outline_to_scenes import TARGET_CHARS

PER_SCENE = TARGET_CHARS["body"] * length_fit.REAL_SEC_PER_CHAR + length_fit.PADDING_SEC


def _outline(minutes: int, n_points: int) -> dict:
    return {"minutes": minutes, "sections": [{"points": [{"text": "가"}] * n_points}]}


# ---------------------------------------------------------------- 계산


def test_estimate_reuses_length_fit_constants():
    assert estimate_outline_seconds(4) == pytest.approx(6 * PER_SCENE)
    assert cap_seconds(2) == pytest.approx(2 * 60 * length_fit.OVER_RATIO)


@pytest.mark.parametrize("minutes", range(MIN_MINUTES, MAX_MINUTES + 1))
def test_over_needs_both_cap_exceeded_and_beyond_budget_range(minutes):
    # 경고는 길이 어림이 한도를 넘고 항목 수도 목차 예산 허용 폭(points_range 위쪽)을 넘을 때만.
    # (기존 시험은 한도만 봤다: 예산 허용 폭 안으로 만든 목차가 경고돼 업로드 추천과 어긋났다)
    cap = cap_seconds(minutes)
    top = budget(minutes).points_range[1]
    n = 0
    while estimate_outline_seconds(n + 1) <= cap:  # 한도 안(같으면 통과)에서 가장 큰 개수
        n += 1
    first_over = max(n, top) + 1
    assert length_hint(_outline(minutes, first_over - 1)) == {}
    hint = length_hint(_outline(minutes, first_over))["length_hint"]
    assert hint["over"] is True and hint["minutes"] == minutes
    assert hint["points"] == first_over and hint["max_points"] == top
    assert hint["estimated_seconds"] > hint["cap_seconds"] - 0.05
    assert hint["recommended_minutes"] is None or hint["recommended_minutes"] > minutes


@pytest.mark.parametrize("minutes", range(MIN_MINUTES, MAX_MINUTES + 1))
def test_outline_within_budget_range_never_warns(minutes):
    # Claude 목차는 예산의 +1 까지 허용된다 (4분: 9개 = 사용자가 본 "분량 4분 · 섹션 2개"). 이 목차에 경고가 뜨면 안 된다
    for n in range(budget(minutes).points_range[0], budget(minutes).points_range[1] + 1):
        assert length_hint(_outline(minutes, n)) == {}


def test_four_minutes_nine_points_regression():
    assert estimate_outline_seconds(9) > cap_seconds(4)  # 예전 판정은 넘침 (5분 권장)
    assert length_hint(_outline(4, 9)) == {}
    assert "length_hint" in length_hint(_outline(4, 10))


def test_exactly_at_cap_passes(monkeypatch):
    monkeypatch.setattr("api.doc_flow.estimate_outline_seconds", lambda n: cap_seconds(3))
    assert length_hint(_outline(3, 9)) == {}
    monkeypatch.setattr("api.doc_flow.estimate_outline_seconds", lambda n: cap_seconds(3) + 0.01)
    assert "length_hint" in length_hint(_outline(3, 9))
    assert length_hint(_outline(3, 6)) == {}  # 예산 안이면 한도를 넘어도 경고 없음


def test_recommended_minutes_smallest_none_and_two_to_three_boundary():
    assert recommended_minutes(1) == 2
    assert recommended_minutes(3) == 2 and recommended_minutes(4) == 3  # 2분 한도는 핵심 내용 3개까지
    assert recommended_minutes(100) is None
    top = max(n for n in range(100) if recommended_minutes(n) is not None)
    assert recommended_minutes(top) == MAX_MINUTES and recommended_minutes(top + 1) is None
    hint = length_hint(_outline(2, 100))["length_hint"]
    assert hint["recommended_minutes"] is None


def test_estimate_makes_no_llm_or_network_call(monkeypatch):
    import socket

    def boom(*a, **k):
        raise AssertionError("external call")

    monkeypatch.setattr(socket, "socket", boom)
    assert length_hint(_outline(2, 5))["length_hint"]["recommended_minutes"] == 3


def test_bad_minutes_value_gives_no_hint():
    assert length_hint({"minutes": None, "sections": []}) == {}
    assert length_hint({"minutes": True, "sections": []}) == {}


# ---------------------------------------------------------------- API


def _job(c, settings, minutes="2"):
    job_id, _ = review_job(c, minutes=minutes)
    return settings.resolved_jobs_dir() / job_id


def _add_points(view: dict, extra: int) -> dict:
    body = _put_body(view)
    for k in range(extra):
        body["sections"][0]["points"].append({"text": f"추가 항목 {k}", "from": None})
    return body


def test_put_recomputes_hint_on_add_remove_and_move(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        view = c.get(f"/api/jobs/{job.name}/outline/edit").json()
        n = sum(len(s["points"]) for s in view["sections"])
        over_n = next(k for k in range(1, 20) if estimate_outline_seconds(n + k) > cap_seconds(2))
        assert "length_hint" not in view or n + 0 > 0
        r = _put(c, job.name, _add_points(view, over_n))
        assert r.status_code == 200, r.text
        assert r.json()["length_hint"]["over"] is True
        assert c.get(f"/api/jobs/{job.name}/outline").json()["length_hint"] == r.json()["length_hint"]
        view2 = r.json()
        body = _put_body(view2)  # 이동: 첫 섹션 마지막 항목을 다른 섹션으로
        moved = body["sections"][0]["points"].pop()
        body["sections"][-1]["points"].append(moved)
        r = _put(c, job.name, body)
        assert r.status_code == 200 and "length_hint" in r.json()
        body = _put_body(r.json())  # 삭제: 추가한 항목을 모두 지운다
        body["sections"][0]["points"] = body["sections"][0]["points"][: max(2, len(body["sections"][0]["points"]) - over_n - 1)]
        r = _put(c, job.name, body)
        assert r.status_code == 200
        total = sum(len(s["points"]) for s in r.json()["sections"])
        assert ("length_hint" in r.json()) == (estimate_outline_seconds(total) > cap_seconds(2))


def test_not_over_response_has_no_length_hint_key(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings, minutes="10")
        for url in ("outline", "outline/edit"):
            assert "length_hint" not in c.get(f"/api/jobs/{job.name}/{url}").json()


def test_minutes_api_success_keeps_points_marks_and_job_json(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        job_json = (job / "job.json").read_bytes()
        view = c.get(f"/api/jobs/{job.name}/outline/edit").json()
        body = _add_points(view, 3)
        body["sections"][0]["points"][0]["text"] = "고친 글"
        edited = _put(c, job.name, body).json()
        hint = edited["length_hint"]
        rec = hint["recommended_minutes"]
        assert rec and rec > 2
        marks = [[p["mark"] for p in s["points"]] for s in edited["sections"]]
        points = [[p["text"] for p in s["points"]] for s in edited["sections"]]
        r = c.put(f"/api/jobs/{job.name}/outline/minutes", json={"base_sha256": edited["base_sha256"], "minutes": rec})
        assert r.status_code == 200, r.text
        v = r.json()
        assert v["minutes"] == rec and "length_hint" not in v
        assert v["base_sha256"] != edited["base_sha256"] and v["base_sha256"] == content_sha256(_read(job / "outline"))
        assert [[p["text"] for p in s["points"]] for s in v["sections"]] == points  # 핵심 내용 수·글 불변
        assert [[p["mark"] for p in s["points"]] for s in v["sections"]] == marks  # 수정됨/직접 추가 표시 유지
        assert (job / "job.json").read_bytes() == job_json
        assert _read(job / "outline")["budget"]["minutes"] == rec


def test_minutes_api_works_for_continued_job_without_touching_job_json(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        meta = json.loads((job / "job.json").read_text(encoding="utf-8"))
        meta["continued_from"] = "0" * 32
        meta["minutes"] = 2
        (job / "job.json").write_text(json.dumps(meta), encoding="utf-8")
        before = (job / "job.json").read_bytes()
        sha = c.get(f"/api/jobs/{job.name}/outline/edit").json()["base_sha256"]
        r = c.put(f"/api/jobs/{job.name}/outline/minutes", json={"base_sha256": sha, "minutes": 5})
        assert r.status_code == 200 and r.json()["minutes"] == 5
        assert (job / "job.json").read_bytes() == before


@pytest.mark.parametrize("minutes", [1, 11, 0, -3, "5", None, 2.5, True])
def test_minutes_api_rejects_out_of_range(tmp_path, minutes):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        sha = c.get(f"/api/jobs/{job.name}/outline/edit").json()["base_sha256"]
        before = _snapshot(job / "outline")
        r = c.put(f"/api/jobs/{job.name}/outline/minutes", json={"base_sha256": sha, "minutes": minutes})
        assert r.status_code == 400 and r.json()["error"] == "bad_minutes"
        assert _snapshot(job / "outline") == before


def test_minutes_api_stale_hash_and_missing_hash(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        before = _snapshot(job / "outline")
        r = c.put(f"/api/jobs/{job.name}/outline/minutes", json={"base_sha256": "0" * 64, "minutes": 5})
        assert r.status_code == 409 and r.json()["error"] == "outline_changed"
        r = c.put(f"/api/jobs/{job.name}/outline/minutes", json={"minutes": 5})
        assert r.status_code == 400 and r.json()["error"] == "bad_outline"
        assert _snapshot(job / "outline") == before


def test_minutes_api_rejects_deck_and_unknown_jobs(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        sha = c.get(f"/api/jobs/{job.name}/outline/edit").json()["base_sha256"]
        assert manager.wait_idle()
        deck = c.post("/api/jobs", files={"file": ("deck.pptx", GOOD.read_bytes(), "application/octet-stream")}).json()["job_id"]
        r = c.put(f"/api/jobs/{deck}/outline/minutes", json={"base_sha256": sha, "minutes": 5})
        assert r.status_code == 409 and r.json()["error"] == "not_in_review"
        r = c.put(f"/api/jobs/{'0' * 32}/outline/minutes", json={"base_sha256": sha, "minutes": 5})
        assert r.status_code == 404 and r.json()["error"] == "job_not_found"
        assert manager.wait_idle()


def test_minutes_api_rejects_after_approve(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        sha = c.get(f"/api/jobs/{job.name}/outline/edit").json()["base_sha256"]
        status = json.loads((job / "status.json").read_text(encoding="utf-8"))
        status["state"] = "running"  # 승인해서 만드는 중 (승인 API 는 동시 실행 한도에 걸릴 수 있어 상태만 맞춘다)
        (job / "status.json").write_text(json.dumps(status), encoding="utf-8")
        before = _snapshot(job / "outline")
        r = c.put(f"/api/jobs/{job.name}/outline/minutes", json={"base_sha256": sha, "minutes": 5})
        assert r.status_code == 409 and r.json()["error"] == "not_in_review"
        assert _snapshot(job / "outline") == before

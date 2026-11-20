"""PPT 화면의 예상 영상 길이 (POST /api/deck-estimate): 장면 나누기를 AI·그림 없이 미리 돌려 어림한다. 작업을 만들지 않고 외부 호출 없음."""

import pytest
from fastapi.testclient import TestClient
from test_api import GOOD
from test_api_doc import MD, make, no_network  # noqa: F401  (no_network: 자동 적용 fixture)

from api.deck_estimate import scene_targets, seconds_of, to_minutes
from api.jobs import MOCK_STYLE

pytestmark = pytest.mark.skipif(not GOOD.exists(), reason="samples/ missing")


def post(client, name, data):
    return client.post("/api/deck-estimate", files=[("file", (name, data, "application/octet-stream"))])


def test_minutes_round_to_nearest_and_at_least_one():
    assert [to_minutes(x) for x in (10, 89, 90, 185, 269)] == [1, 1, 2, 3, 4]


def test_length_follows_scene_plan_not_slide_count(tmp_path):
    """장면마다 목표 글자 수로: 표지 100자, 일반 200자, 마지막 230자 (good_deck 7장, 6번 표는 글 칸 표 장면). 진짜 음성이 가짜보다 짧다."""
    targets = scene_targets(GOOD, tmp_path / "w", MOCK_STYLE)
    assert targets == [100, 200, 200, 200, 200, 200, 200, 230]
    assert round(seconds_of(targets, "real")) == 213 and round(seconds_of(targets, "mock")) == 282


def test_estimates_without_creating_a_job(tmp_path):
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        r = post(c, GOOD.name, GOOD.read_bytes())
        assert r.status_code == 200, r.text
        assert r.json() == {"slides": 7, "minutes": 5}  # mock 서버: 가짜 음성(0.18초/자) 282초 -> 약 5분
        assert c.get("/api/jobs").json()["jobs"] == [] and manager.store.all_ids() == []


def test_rejects_like_upload(tmp_path):
    app, _, _ = make(tmp_path)
    with TestClient(app) as c:
        assert post(c, "a.md", MD.read_bytes()).json()["error"] == "bad_extension"
        assert post(c, "a.pptx", b"not a zip").json()["error"] == "not_a_pptx"
        assert c.post("/api/deck-estimate?x=1", files=[("file", ("a.pptx", GOOD.read_bytes(), "application/octet-stream"))]).json()["error"] == "unsupported_param"
        r = c.post("/api/deck-estimate", data={"minutes": "4"}, files=[("file", ("a.pptx", GOOD.read_bytes(), "application/octet-stream"))])
        assert r.json()["error"] == "unsupported_param"  # 분량은 받지 않는다


def test_too_many_slides(tmp_path):
    app, _, _ = make(tmp_path, max_slides=5)
    with TestClient(app) as c:
        assert post(c, GOOD.name, GOOD.read_bytes()).json()["error"] == "too_many_slides"

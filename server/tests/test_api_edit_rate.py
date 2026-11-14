"""승인·목차 저장·분량 바꾸기는 업로드와 속도 제한을 따로 센다. 실제 호출 없음."""
from fastapi.testclient import TestClient

from tests.test_api import make, upload


def test_edit_calls_do_not_use_the_upload_budget(tmp_path):
    app, _, _ = make(tmp_path, upload_rate_per_min=2, edit_rate_per_min=30)
    with TestClient(app) as c:
        for _ in range(5):  # 존재하지 않는 작업이어도 속도 제한 확인은 먼저다. 업로드 한도(2)를 넘기지 않는다
            r = c.put("/api/jobs/" + "0" * 32 + "/outline/minutes", json={})
            assert r.json()["error"] != "rate_limited"
        assert upload(c, name="x.txt").json()["error"] != "rate_limited"


def test_edit_limit_applies_and_zero_turns_it_off(tmp_path):
    app, _, _ = make(tmp_path, edit_rate_per_min=2)
    with TestClient(app) as c:
        codes = [c.put("/api/jobs/" + "0" * 32 + "/outline/minutes", json={}).json().get("error") for _ in range(3)]
        assert codes[2] == "rate_limited" and "rate_limited" not in codes[:2]
    app, _, _ = make(tmp_path / "b", edit_rate_per_min=0)
    with TestClient(app) as c:
        assert all(c.put("/api/jobs/" + "0" * 32 + "/outline/minutes", json={}).json().get("error") != "rate_limited" for _ in range(40))

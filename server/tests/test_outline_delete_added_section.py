"""목차 확인 화면에서 직접 추가한 섹션을 지운 뒤 저장해도 목차를 다시 읽을 수 있고, 영상 만들기(승인)가 되는지. 가짜 렌더러만."""

import pytest
from fastapi.testclient import TestClient
from test_api import GOOD, wait_state
from test_api_doc import MD, make
from test_outline_edit import _job, _put, _put_body

pytestmark = pytest.mark.skipif(not MD.exists() or not GOOD.exists(), reason="samples/ missing")


def test_delete_added_section_then_reload_and_approve(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        name = job.name
        n0 = len(c.get(f"/api/jobs/{name}/outline").json()["sections"])
        body = _put_body(c.get(f"/api/jobs/{name}/outline/edit").json())
        body["sections"].append({"title": "내가 넣은 섹션", "points": [{"text": "직접 쓴 핵심 내용입니다.", "from": None}]})
        r = _put(c, name, body)
        assert r.status_code == 200, r.text
        assert len(c.get(f"/api/jobs/{name}/outline").json()["sections"]) == n0 + 1

        body = _put_body(c.get(f"/api/jobs/{name}/outline/edit").json())
        body["sections"] = [s for s in body["sections"] if s["title"] != "내가 넣은 섹션"]  # 화면에서 삭제
        r = _put(c, name, body)
        assert r.status_code == 200, r.text
        plain = c.get(f"/api/jobs/{name}/outline")
        view = c.get(f"/api/jobs/{name}/outline/edit")
        assert plain.status_code == 200 and view.status_code == 200
        assert len(plain.json()["sections"]) == n0 and view.json()["editable"] and view.json()["base_sha256"]
        assert c.get(f"/api/jobs/{name}").json()["state"] == "review"
        assert c.post(f"/api/jobs/{name}/approve").status_code == 202
        assert wait_state(c, name, {"done", "failed"})["state"] == "done"
        assert manager.wait_idle()

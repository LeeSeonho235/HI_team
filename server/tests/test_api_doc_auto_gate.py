"""자동 진짜 실행 서버: 문서 올리기도 파일 저장 전에 오늘 글자 한도를 본다 (시작 횟수는 승인에서 센다). 실제 호출 없음."""
import pytest
from fastapi.testclient import TestClient
from test_api import GOOD
from test_api_doc import MD, post_doc, review_job
from test_api_real_auto import AUTO, build, no_network  # noqa: F401

pytestmark = pytest.mark.skipif(not MD.exists() or not GOOD.exists(), reason="samples/ missing")


def test_doc_upload_is_refused_before_saving_when_todays_chars_are_used_up(tmp_path):
    e = build(tmp_path, **AUTO)
    with TestClient(e.app) as c:
        ids = sorted(e.manager.store.all_ids())
        e.usage.reserve("filled", e.settings.real_daily_chars - e.usage.used(), e.settings.real_daily_chars, e.usage.day())
        r = post_doc(c)
        assert r.status_code == 400 and r.json()["error"] == "estimate_exceeded" and r.json()["exceeded"] == ["daily_chars_exceeded"]
        assert sorted(e.manager.store.all_ids()) == ids  # 작업 폴더가 생기지 않았다


def test_doc_upload_still_works_when_only_the_start_count_is_used_up(tmp_path):
    e = build(tmp_path, real_daily_jobs=1, **AUTO)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)  # 시작 횟수는 승인에서 센다: 올리기는 막지 않는다
        assert job_id

"""글자 없는 PDF 를 자동 모드에서 AI 로 읽어 문서 흐름에 연결 (스텁 LLM, 실제 호출 없음)."""

import json
import re
import shutil
import threading
import time

import pytest
from fastapi.testclient import TestClient
from test_api import FakeRender, wait_state
from test_api_doc import MD, PDF, post_doc
from test_api_doc import review_job as _review_job
from test_api_real import EL_KEY, KEY, TOKEN, VOICE, no_network  # noqa: F401  (autouse: 네트워크 차단과 키 환경변수)
from test_page_reader import StubLLM
from test_sources import make_pdf, needs_pdftotext

from api.jobs import JobManager
from api.main import create_app
from api.settings import ApiSettings
from api.uploads import ApiError
from providers.llm.claude import ClaudeLLM

pytestmark = [
    needs_pdftotext,
    pytest.mark.skipif(shutil.which("pdftoppm") is None or not MD.exists(), reason="poppler 또는 samples 없음"),
]
AUTO = {"web_allow_real": True, "web_admin_token": TOKEN, "web_real_auto": True}


def build(tmp_path, llm=None, factory=None, **kw):
    kw.setdefault("jobs_dir", tmp_path / "jobs")
    kw.setdefault("real_storage_dir", tmp_path / "real")
    kw.setdefault("upload_rate_per_min", 0)
    settings = ApiSettings(_env_file=None, **kw)
    manager = JobManager(settings)
    app = create_app(settings, manager=manager, read_llm_factory=factory or (lambda: llm))
    return app, settings


def review_job(client, **kw):
    """작업이 review/failed 가 된 뒤 실행 슬롯이 비기까지 기다린다 (바로 다음 업로드가 busy 로 거절되지 않게)."""
    out = _review_job(client, **kw)
    assert client.app.state.manager.wait_idle()
    return out


def scan(tmp_path, n, name="scan.pdf"):
    return make_pdf(tmp_path / name, [None] * n)


def sources_of(settings, job_id):
    return json.loads((settings.resolved_jobs_dir() / job_id / "src" / "sources.json").read_text(encoding="utf-8"))


def test_auto_mode_reads_scanned_pdf_and_reaches_review(tmp_path):
    llm = StubLLM()
    app, settings = build(tmp_path, llm, **AUTO)
    with TestClient(app) as c:
        job_id, body = review_job(c, files=(scan(tmp_path, 7),))
        assert body["state"] == "review" and body["stages"]["sources"]["state"] == "done"
        assert [x["n"] for x in llm.calls] == [5, 2]
        src = sources_of(settings, job_id)
        assert src["sources"] and any(w["code"] == "pdf_read_by_ai" for w in src["warnings"])
        outline = c.get(f"/api/jobs/{job_id}/outline").json()
        assert any(n["code"] == "pdf_read_by_ai" for n in outline["notices"]) and outline["scanned_files"] == []
        assert app.state.usage.read_pages() == 7 and (settings.resolved_real_dir() / f"reads-{app.state.usage.day()}.json").is_file()


@pytest.mark.parametrize("kw", [{}, {**AUTO, "web_read_pdf": False}, {"web_allow_real": True, "web_admin_token": TOKEN}])
def test_not_auto_or_kill_switch_keeps_pdf_scanned(tmp_path, kw):
    llm = StubLLM()
    app, _ = build(tmp_path, llm, **kw)
    with TestClient(app) as c:
        _, body = review_job(c, files=(scan(tmp_path, 3),))
        assert body["state"] == "failed" and body["stages"]["sources"]["error"] == "pdf_scanned"
    assert llm.calls == []


def test_missing_keys_keeps_pdf_scanned(tmp_path, monkeypatch):
    llm = StubLLM()
    def no_keys():
        raise ApiError("real_not_configured")

    app, _ = build(tmp_path, llm, factory=no_keys, **AUTO)
    with TestClient(app) as c:
        _, body = review_job(c, files=(scan(tmp_path, 3),))
        assert body["stages"]["sources"]["error"] == "pdf_scanned"


def test_total_60_pages_cap_skips_the_rest_with_warning(tmp_path):
    llm = StubLLM()
    app, settings = build(tmp_path, llm, **AUTO)
    with TestClient(app) as c:
        job_id, body = review_job(c, files=(scan(tmp_path, 58, "a.pdf"), scan(tmp_path, 9, "b.pdf")))
        assert body["state"] == "review"
        assert sum(x["n"] for x in llm.calls) == 60  # 58 + 2
        warns = sources_of(settings, job_id)["warnings"]
        assert any(w["code"] == "pdf_pages_truncated" for w in warns)
        llm2 = StubLLM()
        app2, settings2 = build(tmp_path / "x", llm2, **AUTO)
    with TestClient(app2) as c:
        job_id, body = review_job(c, files=(scan(tmp_path, 60, "c.pdf"), scan(tmp_path, 4, "d.pdf")))
        assert sum(x["n"] for x in llm2.calls) == 60
        warns = sources_of(settings2, job_id)["warnings"]
        assert any(w["code"] == "pdf_pages_truncated" and w["file"] == "02.pdf" for w in warns)
        assert any(w["code"] == "pdf_no_text" and w["file"] == "02.pdf" for w in warns)


def test_read_failure_ends_failed_with_easy_error_and_no_leak(tmp_path):
    llm = StubLLM(fail_on_call=1)
    app, settings = build(tmp_path, llm, **AUTO)
    with TestClient(app) as c:
        job_id, body = review_job(c, files=(scan(tmp_path, 3),))
        assert body["state"] == "failed" and body["stages"]["sources"]["error"] == "read_failed"
        dump = json.dumps(c.get(f"/api/jobs/{job_id}").json(), ensure_ascii=False)
        assert "boom" not in dump and str(tmp_path) not in dump and ".jpg" not in dump and KEY not in dump
    wrong = StubLLM(wrong_pages=True)  # 쪽 번호 불일치도 같은 오류
    app, _ = build(tmp_path / "w", wrong, **AUTO)
    with TestClient(app) as c:
        _, body = review_job(c, files=(scan(tmp_path, 3, "w.pdf"),))
        assert body["stages"]["sources"]["error"] == "read_failed"


def test_reupload_resumes_from_llm_cache(tmp_path):
    """같은 PDF 를 다시 올리면 이미 읽은 묶음은 요청 캐시에서 나와 API 를 다시 부르지 않는다 (키가 아니라 스텁 http)."""
    calls = []

    def http(url, headers, body, timeout=None):
        req = json.loads(body)
        text = req["messages"][0]["content"][-1]["text"]
        first, last = (int(x) for x in re.search(r"문서의 (\d+)쪽부터 (\d+)쪽까지", text).groups())
        calls.append(first)
        if first == 6 and len(calls) == 2:
            return 500, json.dumps({"error": {"type": "api_error", "message": "x"}}).encode()
        pages = [{"page": n, "text": f"## 제목 {n}\n본문입니다 {n} " + "가나다라 " * 20} for n in range(first, last + 1)]
        return 200, json.dumps({"content": [{"type": "text", "text": json.dumps({"pages": pages}, ensure_ascii=False)}],
                                "usage": {"input_tokens": 1, "output_tokens": 1}, "stop_reason": "end_turn"}).encode()

    cache = tmp_path / "cache"
    fac = lambda: ClaudeLLM(KEY, model="claude-sonnet-5-5", max_tokens=8000, cache_dir=cache, cost_log_path=tmp_path / "cost.jsonl", http_post=http)  # noqa: E731
    app, _ = build(tmp_path, factory=fac, **AUTO)
    pdf = scan(tmp_path, 8)
    with TestClient(app) as c:
        _, body = review_job(c, files=(pdf,))
        assert body["state"] == "failed" and body["stages"]["sources"]["error"] == "read_failed"
        assert calls == [1, 6]
        _, body = review_job(c, files=(pdf,))
        assert body["state"] == "review"
        assert calls == [1, 6, 6]  # 1~5쪽 묶음은 캐시, 6~8쪽만 다시


def test_progress_shows_pages_while_reading(tmp_path):
    gate, entered = threading.Event(), threading.Event()

    class Slow(StubLLM):
        def generate_json(self, *a, **k):
            if len(self.calls) == 1:
                entered.set()
                assert gate.wait(10)
            return super().generate_json(*a, **k)

    app, _ = build(tmp_path, Slow(), **AUTO)
    with TestClient(app) as c:
        job_id = post_doc(c, files=(scan(tmp_path, 11),)).json()["job_id"]
        assert entered.wait(10)
        prog = None
        for _ in range(200):
            prog = c.get(f"/api/jobs/{job_id}").json().get("progress")
            if prog and prog.get("stage") == "read" and prog.get("pages_done") == 5:
                break
            time.sleep(0.02)
        assert prog and prog["stage"] == "read" and (prog["pages_done"], prog["pages_total"]) == (5, 11)
        assert set(prog) <= {"stage", "state", "pages_done", "pages_total"}
        gate.set()
        wait_state(c, job_id, {"review", "failed"})


def test_daily_read_pages_limit_and_zero_means_unlimited(tmp_path):
    llm = StubLLM()
    app, settings = build(tmp_path, llm, real_daily_read_pages=6, **AUTO)
    with TestClient(app) as c:
        _, body = review_job(c, files=(scan(tmp_path, 4, "a.pdf"),))
        assert body["state"] == "review" and app.state.usage.read_pages() == 4
        _, body = review_job(c, files=(scan(tmp_path, 5, "b.pdf"),))  # 남은 2쪽만 읽는다
        assert body["state"] == "review" and app.state.usage.read_pages() == 6
        _, body = review_job(c, files=(scan(tmp_path, 3, "c.pdf"),))
        assert body["state"] == "failed" and body["stages"]["sources"]["error"] == "read_limit_exceeded"
        assert app.state.usage.read_pages() == 6 and sum(x["n"] for x in llm.calls) == 6
    app2, _ = build(tmp_path / "u", StubLLM(), real_daily_read_pages=0, **AUTO)
    with TestClient(app2) as c:
        for i in range(2):
            _, body = review_job(c, files=(scan(tmp_path, 7, f"u{i}.pdf"),))
            assert body["state"] == "review"
        assert app2.state.usage.read_pages() == 14
    assert ApiSettings(_env_file=None).real_daily_read_pages == 0 and ApiSettings(_env_file=None).web_read_pdf is True


def test_text_pdf_md_txt_never_call_the_reader(tmp_path):
    llm = StubLLM()
    app, _ = build(tmp_path, llm, **AUTO)
    txt = tmp_path / "n.txt"
    txt.write_text("보안 수칙 문서입니다. " * 30, encoding="utf-8")
    with TestClient(app) as c:
        for files in ((MD,), (txt,), (PDF,), (MD, PDF, txt)):
            job_id, body = review_job(c, files=files)
            assert body["state"] == "review", files
            assert "progress" not in c.get(f"/api/jobs/{job_id}").json()
    assert llm.calls == []


def test_existing_flow_is_identical_with_auto_on_or_off(tmp_path):
    llm = StubLLM()
    outs = []
    for name, kw in (("off", {}), ("auto", AUTO)):
        app, settings = build(tmp_path / name, llm, **kw)
        with TestClient(app) as c:
            job_id, body = review_job(c, files=(MD, PDF))
            assert body["state"] == "review"
            outs.append(((settings.resolved_jobs_dir() / job_id / "src" / "sources.json").read_bytes(),
                         sorted(c.get(f"/api/jobs/{job_id}").json()), sorted(body["stages"])))
    assert outs[0] == outs[1] and llm.calls == []

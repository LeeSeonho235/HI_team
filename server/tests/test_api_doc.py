"""웹 API 흐름 B (문서 + 주제 → 목차 확인 → 영상과 PPT): TestClient + 가짜 렌더러만. 실제 API·실제 렌더 호출 없음."""

import json
import threading
from functools import partial
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_api import GOOD, KEY, FakeRender, strings, wait_state
from test_sources import make_pdf, needs_pdftotext

from api.jobs import JobManager
from api.main import create_app
from api.settings import ApiSettings
from pipeline.deck_to_video import run_deck_to_video
from pipeline.outline_to_video import run_outline_to_video

SRC_DIR = Path(__file__).resolve().parents[2] / "samples" / "sources"
MD = SRC_DIR / "security_rules.md"
PDF = SRC_DIR / "security_rules.pdf"
pytestmark = pytest.mark.skipif(not MD.exists() or not GOOD.exists(), reason="samples/ missing")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 네트워크 호출 시도")

    monkeypatch.setattr("providers.llm.claude._urllib_post", boom)
    monkeypatch.setattr("providers.tts.elevenlabs._urllib_post", boom)
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setenv("ELEVENLABS_API_KEY", "el-SECRET456")


def make(tmp_path, render=None, **kw):
    kw.setdefault("jobs_dir", tmp_path / "jobs")
    kw.setdefault("upload_rate_per_min", 0)
    settings = ApiSettings(_env_file=None, **kw)
    render = render or FakeRender()
    video_fn = partial(run_outline_to_video, render=render, probe=render.probe, concat=render.concat)
    # 흐름 A(PPT) 작업도 가짜 렌더러로: 기본값(진짜 Remotion 렌더)이면 renderer 의존성이 설치된 곳에서 백그라운드 렌더가 돈다
    run_fn = partial(run_deck_to_video, render=render, probe=render.probe, concat=render.concat)
    manager = JobManager(settings, run_fn=run_fn, video_fn=video_fn)
    return create_app(settings, manager=manager), manager, settings


def post_doc(client, files=(MD,), topic="사내 보안 수칙", **fields):
    data = {"topic": topic, **fields}
    parts = [("files", (Path(f).name, Path(f).read_bytes(), "application/octet-stream")) for f in files]
    return client.post("/api/doc-jobs", data=data, files=parts or None)


def review_job(client, **kw):
    r = post_doc(client, **kw)
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    return job_id, wait_state(client, job_id, {"review", "failed"})


# ---------------------------------------------------------------- 성공 흐름


def test_doc_flow_review_approve_and_download(tmp_path):
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        job_id, body = review_job(c, files=(MD, PDF), audience="신입 사원", minutes="3")
        assert body["state"] == "review" and body["flow"] == "doc" and body["name"] == "사내 보안 수칙"
        assert [body["stages"][s]["state"] for s in ("sources", "outline", "review", "scenes")] == ["done", "done", "pending", "pending"]

        outline = c.get(f"/api/jobs/{job_id}/outline").json()
        assert outline["grounding"] == "sources" and outline["minutes"] == 3 and not outline["approved"]
        assert outline["sections"] and all(p["sources"] for s in outline["sections"] for p in s["points"])
        assert any("security_rules" in src for s in outline["sections"] for p in s["points"] for src in p["sources"])

        assert c.get(f"/api/jobs/{job_id}/deck.pptx").status_code == 404  # 승인 전에는 없다
        r = c.post(f"/api/jobs/{job_id}/approve")
        assert r.status_code == 202, r.text
        done = wait_state(c, job_id, {"done", "failed"})
        assert done["state"] == "done", done
        assert all(done["stages"][s]["state"] == "done" for s in ("review", "scenes", "script", "lecture"))
        assert c.get(f"/api/jobs/{job_id}/outline").json()["approved"]

        res = done["result"]
        assert res["lecture_count"] >= 1 and res["pptx"]["slides"] > 0 and res["mode"] == {"llm": "mock", "tts": "mock"}
        video = c.get(res["lectures"][0]["video_url"])
        assert video.status_code == 200 and video.headers["content-type"] == "video/mp4"
        pptx = c.get(res["pptx"]["url"])
        assert pptx.status_code == 200 and pptx.content[:4] == b"PK\x03\x04"

        row = next(j for j in c.get("/api/jobs").json()["jobs"] if j["job_id"] == job_id)
        assert row["flow"] == "doc" and row["kind"] == "upload"
        assert manager.wait_idle()


def test_documents_are_required_on_the_web(tmp_path):
    app, _, _ = make(tmp_path)
    with TestClient(app) as c:
        r = post_doc(c, files=())  # 주제만으로는 웹에서 만들지 않는다 (CLI 는 그대로)
        assert r.status_code == 400 and r.json()["error"] == "missing_doc"
        assert not list((tmp_path / "jobs").glob("*"))


def test_empty_topic_is_taken_from_the_document(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job_id, body = review_job(c, topic="")
        assert body["state"] == "review"
        assert body["name"] == "모래시계소프트(가상) 정보 보안 수칙"  # md 의 맨 위 제목
        outline = c.get(f"/api/jobs/{job_id}/outline").json()
        assert outline["title"] == "모래시계소프트(가상) 정보 보안 수칙" and outline["grounding"] == "sources"
        meta = json.loads((settings.resolved_jobs_dir() / job_id / "job.json").read_text(encoding="utf-8"))
        assert meta["topic_auto"] is True


def test_derive_topic_fallbacks():
    from api.doc_flow import derive_topic

    chunk = {"heading": None, "text": "## \n**보안 점검** 안내문입니다\n둘째 줄"}
    assert derive_topic({"sources": [{"chunks": [chunk]}]}, ["a.pdf"]) == "보안 점검 안내문입니다"
    assert derive_topic({"sources": []}, ["2026 교육 자료.pdf"]) == "2026 교육 자료"
    assert len(derive_topic({"sources": [{"chunks": [{"heading": "가" * 90, "text": ""}]}]}, [])) == 40


def test_responses_do_not_leak_paths_or_keys(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job_id, _ = review_job(c)
        bodies = [c.get(f"/api/jobs/{job_id}").json(), c.get(f"/api/jobs/{job_id}/outline").json(), c.get("/api/config").json()]
        for s in strings(bodies):
            assert KEY not in s and str(settings.resolved_jobs_dir()) not in s and "sk-ant" not in s


# ---------------------------------------------------------------- 입력 검증


@pytest.mark.parametrize(
    ("kw", "code"),
    [
        ({"topic": "가" * 101}, "bad_topic"),
        ({"audience": "가" * 61}, "bad_audience"),
        ({"minutes": "1"}, "bad_minutes"),
        ({"minutes": "11"}, "bad_minutes"),
        ({"minutes": "3.5"}, "bad_minutes"),
        ({"llm": "real"}, "unsupported_param"),
    ],
)
def test_bad_fields(tmp_path, kw, code):
    app, _, _ = make(tmp_path)
    with TestClient(app) as c:
        r = post_doc(c, **kw)
        assert r.status_code == 400 and r.json()["error"] == code
        assert not list((tmp_path / "jobs").glob("*"))


def test_bad_files(tmp_path):
    app, _, settings = make(tmp_path, max_upload_mb=1)
    exe = tmp_path / "run.exe"
    exe.write_bytes(b"MZ")
    fake_pdf = tmp_path / "fake.pdf"
    fake_pdf.write_bytes(b"not a pdf")
    big = tmp_path / "big.txt"
    big.write_bytes(b"a" * (settings.max_upload_mb * 1024 * 1024 + 1))
    with TestClient(app) as c:
        assert post_doc(c, files=(exe,)).json()["error"] == "bad_doc_extension"
        r = post_doc(c, files=(MD, GOOD))  # PPT 는 문서로 받지 않는다 (PPT로 만들기 안내)
        assert r.status_code == 400 and r.json()["error"] == "pptx_in_doc"
        assert c.get("/api/config").json()["doc"]["extensions"] == [".txt", ".md", ".markdown", ".pdf"]
        assert post_doc(c, files=(fake_pdf,)).json()["error"] == "not_a_pdf"
        assert post_doc(c, files=(big,)).json()["error"] == "file_too_large"
        assert post_doc(c, files=[MD] * 11).json()["error"] == "too_many_files"
        r = c.post("/api/doc-jobs?tts=real", data={"topic": "x"})
        assert r.json()["error"] == "unsupported_param"
        assert not [p for p in (tmp_path / "jobs").glob("*") if p.is_dir()]


def test_unreadable_sources_fail_instead_of_silently_ignoring(tmp_path):
    app, _, _ = make(tmp_path)
    blank = tmp_path / "blank.txt"
    blank.write_text("   \n\n", encoding="utf-8")
    with TestClient(app) as c:
        _, body = review_job(c, files=(blank,))
        assert body["state"] == "failed" and body["stages"]["sources"]["error"] == "sources_empty"


@needs_pdftotext
def test_scanned_pdf_only_fails_with_ocr_code(tmp_path):
    app, _, _ = make(tmp_path)
    scan = make_pdf(tmp_path / "스캔본.pdf", [None, None])
    with TestClient(app) as c:
        _, body = review_job(c, files=(scan,))
        assert body["state"] == "failed" and body["stages"]["sources"]["error"] == "pdf_scanned"


@needs_pdftotext
def test_partly_scanned_lists_unread_pdf_in_outline(tmp_path):
    app, _, _ = make(tmp_path)
    scan = make_pdf(tmp_path / "스캔본.pdf", [None, None])
    with TestClient(app) as c:
        job_id, body = review_job(c, files=(MD, scan))
        assert body["state"] == "review"
        outline = c.get(f"/api/jobs/{job_id}/outline").json()
        assert outline["scanned_files"] == ["스캔본.pdf"]  # 저장 이름(02.pdf)이 아니라 올린 이름
        job2, _ = review_job(c, files=(MD,), topic="스캔본 없음")
        assert c.get(f"/api/jobs/{job2}/outline").json()["scanned_files"] == []


# ---------------------------------------------------------------- 승인 규칙


def test_approve_only_in_review_and_only_once(tmp_path):
    gate = threading.Event()
    app, manager, _ = make(tmp_path, render=FakeRender(gate=gate))
    with TestClient(app) as c:
        job_id, _ = review_job(c)
        assert c.post(f"/api/jobs/{job_id}/approve").status_code == 202
        r = c.post(f"/api/jobs/{job_id}/approve")
        assert r.status_code in (409, 429) and r.json()["error"] in ("not_in_review", "busy")
        gate.set()
        assert wait_state(c, job_id, {"done", "failed"})["state"] == "done"
        r = c.post(f"/api/jobs/{job_id}/approve")
        assert r.status_code == 409 and r.json()["error"] == "not_in_review"
        assert manager.wait_idle()


def test_approve_rejects_deck_jobs_and_unknown_ids(tmp_path):
    app, _, _ = make(tmp_path)
    with TestClient(app) as c:
        r = c.post("/api/jobs", files={"file": ("deck.pptx", GOOD.read_bytes(), "application/octet-stream")})
        deck_id = r.json()["job_id"]
        assert c.post(f"/api/jobs/{deck_id}/approve").json()["error"] == "not_in_review"
        assert c.get(f"/api/jobs/{deck_id}/outline").status_code == 404
        assert c.post(f"/api/jobs/{'0' * 32}/approve").status_code == 404


def test_busy_approve_keeps_review_state(tmp_path):
    gate = threading.Event()
    app, manager, _ = make(tmp_path, render=FakeRender(gate=gate))
    with TestClient(app) as c:
        first, _ = review_job(c)
        second, _ = review_job(c, topic="두 번째 주제")
        assert c.post(f"/api/jobs/{first}/approve").status_code == 202
        r = c.post(f"/api/jobs/{second}/approve")
        assert r.status_code == 429 and r.json()["error"] == "busy"
        assert c.get(f"/api/jobs/{second}").json()["state"] == "review"  # 다시 승인할 수 있다
        gate.set()
        assert manager.wait_idle()


def test_review_survives_restart(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job_id, _ = review_job(c)
    app2, _, _ = make(tmp_path)
    with TestClient(app2) as c:
        assert c.get(f"/api/jobs/{job_id}").json()["state"] == "review"  # 서버를 다시 켜도 interrupted 로 바꾸지 않는다
        status = json.loads((settings.resolved_jobs_dir() / job_id / "status.json").read_text(encoding="utf-8"))
        assert status["flow"] == "doc"


def test_state_between_review_and_next_stage_is_running_not_review(tmp_path):
    """승인 뒤 review 단계가 끝나고 다음 단계가 시작되기 전 순간에도 전체 state 는 running 이다.

    예전에는 이 순간 review 로 계산되어 승인된 작업의 목차를 저장(PUT)할 수 있었다 (test_put_rejects_running_jobs 가 가끔 실패한 원인).
    """
    from api import doc_flow

    st = doc_flow._Status(tmp_path)
    for s in ("sources", "outline"):
        st.update(s, state="done")
    assert st.data["state"] == "review"  # 확인 대기
    st.update("review", state="running")
    assert st.data["state"] == "running"
    st.update("review", state="done")  # 다음 단계는 아직 pending
    assert st.data["state"] == "running"
    with pytest.raises(doc_flow.ApiError):
        doc_flow.claim_review(tmp_path)

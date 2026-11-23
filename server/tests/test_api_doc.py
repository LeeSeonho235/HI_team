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
    body = wait_state(client, job_id, {"review", "failed"})
    manager = getattr(client.app.state, "manager", None)  # review 가 보인 뒤에도 이 작업의 스레드가 슬롯을 잠깐 더 쥐고 있다 (다음 요청이 busy 가 되는 간헐 실패)
    thread = manager and manager._active.get(job_id)  # noqa: SLF001
    if thread is not None:
        thread.join(30)
    return job_id, body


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
        assert manager.wait_idle()
        second, _ = review_job(c, topic="두 번째 주제")
        assert manager.wait_idle()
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


# ---------------------------------------------------------------- 목차 화면의 "알아 두세요" (notices)

SENTENCE = "이 문장은 열 글자를 넘겨서 핵심 내용 후보가 됩니다 번호 {n}."


def md_file(tmp_path, name, body):
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    return path


def sections_md(n_sections=4, per=4, title="# 문서 제목\n\n"):
    return title + "".join(
        f"## {s}. 절 제목\n\n" + "\n\n".join(SENTENCE.format(n=f"{s}-{i}") for i in range(per)) + "\n\n" for s in range(1, n_sections + 1)
    )


def notices_of(client, tmp_path, files, **kw):
    job_id, body = review_job(client, files=files, **kw)
    assert body["state"] == "review", body
    return client.get(f"/api/jobs/{job_id}/outline").json()["notices"]


def test_notices_empty_when_nothing_to_tell(tmp_path):
    app, _, _ = make(tmp_path)
    with TestClient(app) as c:
        assert notices_of(c, tmp_path, (MD,)) == []
        assert notices_of(c, tmp_path, (md_file(tmp_path, "정상.md", sections_md()),), topic="정상") == []


def test_notice_single_heading_md(tmp_path):
    app, _, _ = make(tmp_path)
    body = "# 큰 제목 하나\n\n" + "\n\n".join(SENTENCE.format(n=i) for i in range(12))
    with TestClient(app) as c:
        got = notices_of(c, tmp_path, (md_file(tmp_path, "하나뿐.md", body),))
    assert got == [{"code": "outline_single_heading", "files": ["하나뿐.md"]}]


def test_notice_md_without_heading(tmp_path):
    app, _, _ = make(tmp_path)
    body = "\n\n".join(SENTENCE.format(n=i) for i in range(12))
    with TestClient(app) as c:
        got = notices_of(c, tmp_path, (md_file(tmp_path, "제목없음.md", body),))
    assert got == [{"code": "outline_no_heading", "files": ["제목없음.md"]}]


def test_single_heading_notice_follows_the_outline_branch(tmp_path):
    """판정은 outline._heading_groups_with_items 와 같다: 이 함수가 None 일 때만 알리고, 목차는 실제로 나눈 길(제목 순서가 아님)로 만든다."""
    from pipeline.outline import _heading_groups_with_items, load_sources

    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        for name, body, expect in (("가.md", sections_md(), False), ("나.md", "# 하나\n\n" + SENTENCE.format(n=1) * 3, True)):
            job_id, _ = review_job(c, files=(md_file(tmp_path, name, body),), topic=name)
            sources = load_sources(settings.jobs_dir / job_id / "src" / "sources.json")
            assert (_heading_groups_with_items(sources) is None) is expect
            codes = [n["code"] for n in c.get(f"/api/jobs/{job_id}/outline").json()["notices"]]
            assert ("outline_single_heading" in codes) is expect


def test_notice_duplicate_file_lists_dropped_then_kept(tmp_path):
    app, _, _ = make(tmp_path)
    a = md_file(tmp_path, "원본.md", sections_md())
    b = md_file(tmp_path, "복사본.md", sections_md())
    with TestClient(app) as c:
        got = notices_of(c, tmp_path, (a, b))
    assert got == [{"code": "duplicate_source", "files": ["복사본.md", "원본.md"]}]  # 저장 이름(02.md)이 아니라 올린 이름


def test_notice_empty_and_oversized_files(tmp_path):
    app, _, _ = make(tmp_path)
    ok = md_file(tmp_path, "정상.md", sections_md())
    empty = md_file(tmp_path, "빈파일.md", "")
    big = md_file(tmp_path, "너무큼.md", "가" * ((2 << 20) // 3 + 10))  # 한글 3바이트: 2MB 초과
    with TestClient(app) as c:
        got = notices_of(c, tmp_path, (ok, empty, big))
    assert {"code": "empty_source", "files": ["빈파일.md"]} in got
    assert {"code": "file_too_large", "files": ["너무큼.md"]} in got
    assert len(got) == 2


def test_notice_total_chars_truncated_names_the_file_and_no_file_is_skipped(tmp_path):
    app, _, _ = make(tmp_path)
    long_md = md_file(tmp_path, "긴글.md", sections_md(n_sections=60, per=30))  # 5만 자 초과
    other = md_file(tmp_path, "뒤파일.md", sections_md(title="# 다른 문서\n\n"))
    with TestClient(app) as c:
        got = notices_of(c, tmp_path, (long_md, other))
    codes = [n["code"] for n in got]
    assert {"code": "total_chars_truncated", "files": ["긴글.md"]} in got  # 줄인 파일 이름이 안내에 나온다
    assert "source_skipped_limit" not in codes  # 파일을 통째로 빼지 않는다 (뒤파일.md 도 일부가 들어간다)


def test_notice_table_pipes_only_with_table(tmp_path):
    app, _, _ = make(tmp_path)
    table = "| 항목 | 값 |\n|---|---|\n| 가 | 나 |\n"
    with_table = md_file(tmp_path, "표있음.md", sections_md() + table)
    one_pipe = md_file(tmp_path, "파이프한줄.md", sections_md(title="# 다른\n\n") + "선택지: 가 | 나\n")
    with TestClient(app) as c:
        got = notices_of(c, tmp_path, (with_table,))
        assert got == [{"code": "table_pipes", "files": ["표있음.md"]}]
        assert notices_of(c, tmp_path, (one_pipe,), topic="한 줄") == []


def test_notices_keep_scanned_files_and_leak_nothing(tmp_path):
    app, _, _ = make(tmp_path)
    a = md_file(tmp_path, "원본.md", sections_md())
    b = md_file(tmp_path, "복사본.md", sections_md())
    with TestClient(app) as c:
        job_id, _ = review_job(c, files=(a, b))
        res = c.get(f"/api/jobs/{job_id}/outline")
    body = res.json()
    assert body["scanned_files"] == [] and all(set(n) <= {"code", "files", "n"} for n in body["notices"])
    assert str(tmp_path) not in res.text and KEY not in res.text and "sha256" not in res.text

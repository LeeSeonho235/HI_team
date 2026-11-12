"""이어 만들기에서 새로 올린 자료를 목차에 "새로 추가"로 표시 (POST /api/doc-jobs 의 from_job, GET /outline 의 is_new·new_files·new_file_unused).
가짜 렌더러, 외부 호출 없음. 서버는 이전 작업 inputs/ 의 sha256 과 새 업로드 파일을 대조해 새 파일을 가린다."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_api import upload, wait_state
from test_api_continue import doc_job, rewrite_meta
from test_api_doc import MD, make, post_doc
from test_auth import ADMIN, ALICE, BOB, Env, made_by

from api import doc_flow

pytestmark = pytest.mark.skipif(not MD.exists(), reason="samples/ missing")

NEW_MD = """# 새 자료

## 출장 보안

- 출장 중에는 공용 와이파이에 접속하지 않는다.
- 노트북은 잠금 화면을 켠 채 자리를 비운다.
- 분실하면 즉시 보안팀에 알린다.

## 퇴사 절차

- 퇴사자는 마지막 근무일에 출입증을 반납한다.
- 업무 계정은 퇴사 당일 정지한다.
- 인수인계 문서는 팀장이 확인한다.
"""


def new_file(tmp_path, name="새자료.md", text=NEW_MD):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def job_dir(settings, job_id):
    return settings.resolved_jobs_dir() / job_id


def review(c, manager, files, **fields):
    r = post_doc(c, files=files, **fields)
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    assert wait_state(c, job_id, {"review", "failed"})["state"] == "review"
    return job_id


def meta(settings, job_id):
    return json.loads((job_dir(settings, job_id) / "job.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- from_job 없음: 예전과 같다


def test_without_from_job_nothing_changes(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        job_id = doc_job(c)
        assert "continued_from" not in meta(settings, job_id) and "new_files" not in meta(settings, job_id)
        body = c.get(f"/api/jobs/{job_id}/outline").json()
        assert {"new_files", "new_file_unused"}.isdisjoint(body)
        assert all(set(p) == {"text", "sources"} for s in body["sections"] for p in s["points"])
        assert manager.wait_idle()


def test_outline_bytes_are_same_with_and_without_the_new_code_path(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        job_id = doc_job(c)
        first = c.get(f"/api/jobs/{job_id}/outline").content
        assert doc_flow.outline_view(job_dir(settings, job_id)) == json.loads(first)
        assert c.get(f"/api/jobs/{job_id}/outline").content == first
        assert manager.wait_idle()


# ---------------------------------------------------------------- 새 파일 판정


def test_new_files_by_content_even_if_renamed_reordered_or_reuploaded(tmp_path):
    app, manager, settings = make(tmp_path)
    extra = new_file(tmp_path)
    renamed = tmp_path / "다른이름.md"
    renamed.write_bytes(MD.read_bytes())
    with TestClient(app) as c:
        prev = doc_job(c)
        # 새 파일을 앞에 두고, 옛 파일은 이름을 바꿔 올린다: 내용이 같으면 옛 파일
        r = post_doc(c, files=(extra, renamed), from_job=prev)
        assert r.status_code == 202
        cur = r.json()["job_id"]
        assert wait_state(c, cur, {"review", "failed"})["state"] == "review"
        m = meta(settings, cur)
        assert m["continued_from"] == prev and m["new_files"] == [1]
        # 같은 파일을 다시 올려도(옛 파일 그대로) 새 파일이 아니다
        r = post_doc(c, files=(MD,), from_job=prev)
        again = r.json()["job_id"]
        assert wait_state(c, again, {"review", "failed"})["state"] == "review"
        assert meta(settings, again)["new_files"] == []
        assert manager.wait_idle()


# ---------------------------------------------------------------- is_new, new_file_unused


def test_is_new_for_all_new_all_old_and_mixed(tmp_path):
    app, manager, settings = make(tmp_path)
    extra = new_file(tmp_path)
    with TestClient(app) as c:
        prev = doc_job(c, minutes="3")
        cur = review(c, manager, (MD, extra), minutes="10", from_job=prev)
        body = c.get(f"/api/jobs/{cur}/outline").json()
        assert body["new_files"] == [extra.name]
        points = [p for s in body["sections"] for p in s["points"]]
        assert all("is_new" in p and len(p["sources_new"]) == len(p["sources"]) for p in points)
        # 목차에 새 파일 내용이 들어갔는지는 분량에 달렸으니, 인용 조각을 직접 정해 판정만 본다: 옛+새 섞임은 거짓, 새만은 참, 옛만은 거짓
        d = job_dir(settings, cur)
        outline = json.loads((d / "outline" / "outline.json").read_text(encoding="utf-8"))
        old_id = next(i for s in json.loads((d / "src" / "sources.json").read_text(encoding="utf-8"))["sources"]
                      if s["file"] == "01.md" for i in [s["chunks"][0]["id"]])
        new_id = next(i for s in json.loads((d / "src" / "sources.json").read_text(encoding="utf-8"))["sources"]
                      if s["file"] == "02.md" for i in [s["chunks"][0]["id"]])
        flat = [p for sec in outline["sections"] for p in sec["points"]]
        flat[0]["sources"], flat[1]["sources"], flat[2]["sources"] = [old_id, new_id], [new_id], [old_id]
        (d / "outline" / "outline.json").write_text(json.dumps(outline, ensure_ascii=False), encoding="utf-8")
        pts = [p for sec in doc_flow.outline_view(d)["sections"] for p in sec["points"]]
        assert [p["is_new"] for p in pts[:3]] == [False, True, False]
        assert pts[0]["sources_new"] == [False, True]
        assert manager.wait_idle()


def test_new_file_unused_lists_new_files_with_no_point(tmp_path):
    app, manager, settings = make(tmp_path)
    extra = new_file(tmp_path)
    with TestClient(app) as c:
        prev = doc_job(c, minutes="3")
        cur = review(c, manager, (MD, extra), minutes="3", from_job=prev)
        d = job_dir(settings, cur)
        view = doc_flow.outline_view(d)
        assert view["new_file_unused"] == [n for n in view["new_files"] if not any(
            s.startswith(n) for sec in view["sections"] for p in sec["points"] for s in p["sources"])]
        outline = json.loads((d / "outline" / "outline.json").read_text(encoding="utf-8"))
        old_only = {i for s in json.loads((d / "src" / "sources.json").read_text(encoding="utf-8"))["sources"]
                    if s["file"] == "01.md" for ch in s["chunks"] for i in [ch["id"]]}
        for sec in outline["sections"]:
            for p in sec["points"]:
                p["sources"] = [i for i in p["sources"] if i in old_only] or [sorted(old_only)[0]]
        (d / "outline" / "outline.json").write_text(json.dumps(outline, ensure_ascii=False), encoding="utf-8")
        view = doc_flow.outline_view(d)
        assert view["new_file_unused"] == [extra.name] and view["new_files"] == [extra.name]
        assert manager.wait_idle()


def test_answer_has_no_hash_path_or_source_text(tmp_path):
    app, manager, settings = make(tmp_path)
    extra = new_file(tmp_path)
    with TestClient(app) as c:
        prev = doc_job(c)
        cur = review(c, manager, (MD, extra), minutes="10", from_job=prev)
        body = c.get(f"/api/jobs/{cur}/outline").json()
        text = json.dumps(body, ensure_ascii=False)
        sources = json.loads((job_dir(settings, cur) / "src" / "sources.json").read_text(encoding="utf-8"))
        for s in sources["sources"]:
            assert s["sha256"] not in text and s["id"] not in text
            for ch in s["chunks"]:
                assert ch["text"] not in text and ch["id"] not in text
        assert "inputs/" not in text and str(tmp_path) not in text and "0" + "2.md" not in text and "01.md" not in text
        assert {k for k in body if k.startswith("new")} == {"new_files", "new_file_unused"}
        assert manager.wait_idle()


# ---------------------------------------------------------------- 권한, PPT·예시


def test_from_job_needs_a_continuable_job(tmp_path):
    e = Env(tmp_path)
    extra = new_file(tmp_path)
    with e.client(ALICE) as c:
        prev = doc_job(c)
    assert e.manager.wait_idle()
    with e.client(BOB) as c:  # 남의 작업
        before = len(list(e.root.iterdir()))
        r = post_doc(c, files=(MD, extra), from_job=prev)
        assert r.status_code == 404 and r.json()["error"] == "job_not_found"
        assert len(list(e.root.iterdir())) == before  # 새 작업이 생기지 않았다
    with e.client(ALICE) as c:  # 없는 작업, 형식이 틀린 id
        for bad in ("0" * 32, "../x", "nope"):
            assert post_doc(c, files=(MD,), from_job=bad).status_code == 404
        r = post_doc(c, files=(MD, extra), from_job=prev)  # 주인은 된다
        assert r.status_code == 202
        cur = r.json()["job_id"]
    assert e.manager.wait_idle()
    assert json.loads((e.root / cur / "job.json").read_text(encoding="utf-8"))["new_files"] == [2]
    with e.client(ADMIN) as c:  # 관리자는 남의 작업도
        r = post_doc(c, files=(MD, extra), from_job=prev)
        assert r.status_code == 202
    assert e.manager.wait_idle()


def test_ppt_and_example_jobs_cannot_be_continued(tmp_path):
    e = Env(tmp_path)
    ppt = made_by(e, ALICE)
    with e.client(ALICE) as c:
        doc = doc_job(c)
        r = post_doc(c, files=(MD,), from_job=ppt)
        assert r.status_code == 404 and r.json()["error"] == "job_not_found"
    assert e.manager.wait_idle()
    rewrite_meta(e.root, doc, kind="example")
    with e.client(ALICE) as c:
        r = post_doc(c, files=(MD,), from_job=doc)
        assert r.status_code == 404 and r.json()["error"] == "job_not_found"


def test_from_job_is_rejected_when_sent_twice(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        prev = doc_job(c)
        r = c.post("/api/doc-jobs", data={"topic": "t", "from_job": [prev, prev]},
                   files=[("files", (MD.name, MD.read_bytes(), "application/octet-stream"))])
        assert r.status_code == 400 and r.json()["error"] == "unsupported_param"
        assert manager.wait_idle()


def test_continued_meta_unit(tmp_path):
    prev, cur = tmp_path / "prev", tmp_path / "cur"
    (prev / "inputs").mkdir(parents=True)
    (cur / "inputs").mkdir(parents=True)
    (prev / "inputs" / "01.md").write_text("옛", encoding="utf-8")
    (cur / "inputs" / "01.md").write_text("새", encoding="utf-8")
    (cur / "inputs" / "02.md").write_text("옛", encoding="utf-8")
    assert doc_flow.continued_meta(prev, cur) == {"continued_from": "prev", "new_files": [1]}

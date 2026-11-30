"""예시 결과 등록(api.register_result)과 응답의 kind, 섹션 이름. 실제 API·렌더 호출 없음 (가짜 결과 폴더)."""

import json
import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.cleanup import cleanup_jobs
from api.jobs import JobManager, initial_status, write_json_atomic
from api.main import create_app
from api.register_result import RegisterError, main as register_main, register, remove, validate_result_dir
from api.settings import ApiSettings

SECTIONS = ["OSI 7계층, 택배로 이해하기", "왜 계층일까"]
SECRET_BODY = "슬라이드본문절대노출금지문장"


def make_result(root: Path, *, tts="real", state="done", lectures=2, name="real_good") -> Path:
    src = root / name
    lec = src / "4_lecture"
    lec.mkdir(parents=True)
    items, res_items = [], []
    for i in range(1, lectures + 1):
        (lec / f"lecture_{i}.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"x" * 100)
        items.append({"file": f"lecture_{i}.mp4", "duration_sec": 60.5, "input": f"/abs/path/{i}"})
        res_items.append({"file": f"4_lecture/lecture_{i}.mp4", "duration_sec": 60.5, "sections": SECTIONS, "warning_count": 0,
                          "scenes": [{"scene": 1, "template": "title_bullets", "duration_sec": 10, "title": SECRET_BODY}]})  # fmt: skip
    (lec / "lectures.json").write_text(json.dumps({"input": "/abs/in", "lectures": items}))
    st = initial_status("abc")
    st.update(state=state, stage="lecture")
    for s in st["stages"].values():
        s["state"] = "done"
    (src / "status.json").write_text(json.dumps(st))
    (src / "deck_result.json").write_text(json.dumps({
        "version": 1, "stages": {"import": {"slide_count": 7}, "scenes": {"scene_count": 7, "skipped_slides": 0, "warning_count": 0,
        "templates": {"title_bullets": 7}, "themes": {"burgundy": 7}}}, "lectures": res_items, "total_duration_sec": 121.0,
        "calls": {"llm": {"mode": "real"}, "tts": {"mode": tts}}, "elapsed_sec": 3.0}))  # fmt: skip
    return src


def client_for(jobs: Path):
    settings = ApiSettings(_env_file=None, jobs_dir=jobs, upload_rate_per_min=0)
    return TestClient(create_app(settings, manager=JobManager(settings, lambda *a, **k: {})))


def test_register_copies_only_needed_files_and_marks_example(tmp_path):
    src, jobs = make_result(tmp_path), tmp_path / "jobs"
    job_id, size = register(src, "예시 1", jobs)
    d = jobs / job_id
    assert size > 0 and (d / "4_lecture" / "lecture_1.mp4").is_file() and (d / "4_lecture" / "lecture_2.mp4").is_file()
    assert sorted(p.name for p in d.iterdir()) == ["4_lecture", "deck_result.json", "job.json", "status.json"]
    assert json.loads((d / "job.json").read_text())["kind"] == "example"
    assert "/abs" not in (d / "4_lecture" / "lectures.json").read_text()  # 절대경로가 든 원본은 가져오지 않는다
    assert not any(p.is_symlink() for p in d.rglob("*"))
    assert [p.name for p in jobs.iterdir()] == [job_id]  # 임시 폴더가 남지 않는다


@pytest.mark.parametrize("breaker", ["state", "tts", "no_lectures_json", "missing_video", "symlink_video", "bad_name", "not_mp4",
                                     "count_mismatch", "no_result", "symlink_dir"])  # fmt: skip
def test_register_rejects_invalid_result_dirs(tmp_path, breaker):
    src, jobs = make_result(tmp_path, state="running" if breaker == "state" else "done", tts="mock" if breaker == "tts" else "real"), tmp_path / "jobs"
    lec = src / "4_lecture"
    if breaker == "no_lectures_json":
        (lec / "lectures.json").unlink()
    elif breaker == "missing_video":
        (lec / "lecture_2.mp4").unlink()
    elif breaker == "symlink_video":
        (tmp_path / "outside.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42")
        (lec / "lecture_2.mp4").unlink()
        (lec / "lecture_2.mp4").symlink_to(tmp_path / "outside.mp4")
    elif breaker == "bad_name":
        data = json.loads((lec / "lectures.json").read_text())
        data["lectures"][0]["file"] = "../../etc/passwd.mp4"
        (lec / "lectures.json").write_text(json.dumps(data))
    elif breaker == "not_mp4":
        (lec / "lecture_1.mp4").write_bytes(b"this is not a video at all")
    elif breaker == "count_mismatch":
        res = json.loads((src / "deck_result.json").read_text())
        res["lectures"].pop()
        (src / "deck_result.json").write_text(json.dumps(res))
    elif breaker == "no_result":
        (src / "deck_result.json").unlink()
    elif breaker == "symlink_dir":
        link = tmp_path / "link"
        link.symlink_to(src, target_is_directory=True)
        src = link
    with pytest.raises(RegisterError):
        register(src, "x", jobs)
    assert not jobs.exists() or list(jobs.iterdir()) == []  # 실패하면 아무것도 남기지 않는다


def test_register_rejects_duplicate_name_and_bad_names(tmp_path):
    src, jobs = make_result(tmp_path), tmp_path / "jobs"
    register(src, "예시", jobs)
    with pytest.raises(RegisterError):
        register(src, "예시", jobs)
    for bad in ("", "  ", "a/b", "a\\b", "a\nb"):
        with pytest.raises(RegisterError):
            register(src, bad, jobs)


def test_api_reports_kind_sections_and_example_mode(tmp_path):
    src, jobs = make_result(tmp_path), tmp_path / "jobs"
    example_id, _ = register(src, "예시 결과", jobs)
    with client_for(jobs) as c:
        listed = c.get("/api/jobs").json()["jobs"]
        assert [(j["name"], j["kind"]) for j in listed] == [("예시 결과", "example")]
        body = c.get(f"/api/jobs/{example_id}").json()
        assert body["kind"] == "example" and body["mode"] == "example" and body["state"] == "done"
        assert body["result"]["mode"]["tts"] == "real"
        lec = body["result"]["lectures"][0]
        assert lec["sections"] == SECTIONS and lec["section_count"] == 2
        assert set(lec) == {"n", "duration_sec", "scene_count", "section_count", "sections", "templates", "warning_count", "video_url", "video_version"}
        v = c.get(lec["video_url"])
        assert v.status_code == 200 and v.headers["content-type"] == "video/mp4"
        assert c.get(f"/api/jobs/{example_id}/lectures/3/video").status_code == 404
        blob = c.get(f"/api/jobs/{example_id}").text + c.get("/api/jobs").text
    for forbidden in (SECRET_BODY, str(tmp_path), "/abs", "input_sha256", "lectures.json", "4_lecture", "input.pptx"):
        assert forbidden not in blob, forbidden


def test_sections_are_sanitized_and_limited(tmp_path):
    src, jobs = make_result(tmp_path, lectures=1), tmp_path / "jobs"
    res = json.loads((src / "deck_result.json").read_text())
    res["lectures"][0]["sections"] = ["가\x00나\n", "", 5, None, "x" * 500] + [f"s{i}" for i in range(100)]
    (src / "deck_result.json").write_text(json.dumps(res))
    job_id, _ = register(src, "e", jobs)
    with client_for(jobs) as c:
        sections = c.get(f"/api/jobs/{job_id}").json()["result"]["lectures"][0]["sections"]
    assert sections[0] == "가나" and len(sections[1]) == 80 and len(sections) == 60 and all(isinstance(s, str) for s in sections)


def test_uploaded_jobs_have_kind_upload(tmp_path):
    jobs = tmp_path / "jobs"
    d = jobs / ("b" * 32)
    d.mkdir(parents=True)
    write_json_atomic(d / "status.json", initial_status("x"))
    write_json_atomic(d / "job.json", {"display_name": "u.pptx", "created_at": "2026-10-21T00:00:00+00:00"})
    with client_for(jobs) as c:
        assert c.get("/api/jobs").json()["jobs"][0]["kind"] == "upload"
        assert c.get(f"/api/jobs/{'b' * 32}").json()["mode"] == "mock"


def test_examples_survive_many_recent_uploads_in_list(tmp_path):
    src, jobs = make_result(tmp_path), tmp_path / "jobs"
    example_id, _ = register(src, "예시", jobs)
    for i in range(25):
        d = jobs / f"{i:032x}"
        d.mkdir()
        write_json_atomic(d / "status.json", initial_status("x"))
        write_json_atomic(d / "job.json", {"display_name": f"d{i}", "created_at": f"2030-01-01T00:00:{i:02d}+00:00"})
    with client_for(jobs) as c:
        items = c.get("/api/jobs").json()["jobs"]
    assert len(items) == 26 and [j["job_id"] for j in items if j["kind"] == "example"] == [example_id]  # 목록 상한 없음 (예전 20 + 예시 1)


def test_cleanup_never_selects_examples(tmp_path):
    src, jobs = make_result(tmp_path), tmp_path / "jobs"
    example_id, _ = register(src, "예시", jobs)
    old = time.time() - 365 * 86400
    os.utime(jobs / example_id, (old, old))
    assert cleanup_jobs(jobs, keep=0, max_age_days=0, apply=True) == []
    assert (jobs / example_id / "4_lecture" / "lecture_1.mp4").is_file()


def test_remove_only_removes_examples(tmp_path):
    src, jobs = make_result(tmp_path), tmp_path / "jobs"
    example_id, _ = register(src, "예시", jobs)
    plain = jobs / ("c" * 32)
    plain.mkdir()
    write_json_atomic(plain / "job.json", {"display_name": "u"})
    with pytest.raises(RegisterError):
        remove("c" * 32, jobs)
    with pytest.raises(RegisterError):
        remove("../x", jobs)
    remove(example_id, jobs)
    assert not (jobs / example_id).exists() and plain.is_dir()


def test_cli_register_and_failure_exit_codes(tmp_path, monkeypatch, capsys):
    src, jobs = make_result(tmp_path), tmp_path / "jobs"
    monkeypatch.setenv("JOBS_DIR", str(jobs))
    assert register_main([str(src), "--name", "예시"]) == 0
    assert "등록 완료" in capsys.readouterr().out
    assert register_main([str(tmp_path / "nope"), "--name", "x"]) == 1
    assert str(tmp_path) not in capsys.readouterr().out  # 실패 메시지에 절대경로를 싣지 않는다


def test_validate_returns_lecture_list(tmp_path):
    _, _, lectures = validate_result_dir(make_result(tmp_path, lectures=2))
    assert [lec["file"] for lec in lectures] == ["lecture_1.mp4", "lecture_2.mp4"]

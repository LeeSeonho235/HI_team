"""웹 API: FastAPI TestClient + 가짜 렌더러만 쓴다. 실제 API·실제 렌더 호출 없음."""

import io
import json
import os
import re
import threading
import time
import zipfile
from functools import partial
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.cleanup import cleanup_jobs
from api.jobs import JobManager, initial_status, write_json_atomic
from api.main import create_app
from api.settings import ApiSettings
from pipeline.deck_to_video import STAGE_KEYS, STAGES, STATUS_KEYS, run_deck_to_video
from pipeline.scene import RenderError

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
GOOD = SAMPLES / "good_deck.pptx"
pytestmark = pytest.mark.skipif(not GOOD.exists(), reason="samples/ missing")

KEY = "sk-ant-SECRET123"
HEX32 = re.compile(r"^[0-9a-f]{32}$")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 네트워크 호출 시도")

    monkeypatch.setattr("providers.llm.claude._urllib_post", boom)
    monkeypatch.setattr("providers.tts.elevenlabs._urllib_post", boom)
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setenv("ELEVENLABS_API_KEY", "el-SECRET456")


class FakeRender:
    """가짜 mp4(텍스트)에 길이를 적는다. gate 가 있으면 첫 씬 렌더에서 풀어 줄 때까지 기다린다."""

    def __init__(self, gate: threading.Event | None = None, fail: bool = False):
        self.gate, self.fail, self.calls = gate, fail, 0

    def __call__(self, props_path, public_dir, out_mp4):
        self.calls += 1
        if self.gate is not None:
            assert self.gate.wait(20), "gate timeout"
        if self.fail:
            raise RenderError("가짜 렌더 실패")
        out_mp4.write_text(str(json.loads(props_path.read_text(encoding="utf-8"))["durationInSeconds"]))

    @staticmethod
    def probe(path):
        dur = float(Path(path).read_text())
        return {"video": {"codec": "h264", "width": 1920, "height": 1080, "fps": "30/1", "duration": dur},
                "audio": {"codec": "aac", "sample_rate": "48000", "channels": 2, "duration": dur + 0.015}, "duration": dur}  # fmt: skip

    @staticmethod
    def concat(clips, list_path, out_mp4, reencode):
        out_mp4.write_text(str(round(sum(d for _, d in clips), 6)))


def pipeline_run_fn(render: FakeRender):
    return partial(run_deck_to_video, render=render, probe=render.probe, concat=render.concat)


def make(tmp_path, run_fn=None, clock=None, **kw):
    kw.setdefault("jobs_dir", tmp_path / "jobs")
    kw.setdefault("upload_rate_per_min", 0)
    settings = ApiSettings(_env_file=None, **kw)
    manager = JobManager(settings, run_fn or pipeline_run_fn(FakeRender()))
    app = create_app(settings, manager=manager, **({"clock": clock} if clock else {}))
    return app, manager, settings


def upload(client, data: bytes | None = None, name="deck.pptx", **kw):
    data = GOOD.read_bytes() if data is None else data
    return client.post("/api/jobs", files={"file": (name, data, "application/octet-stream")}, **kw)


def wait_state(client, job_id, states, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        body = client.get(f"/api/jobs/{job_id}").json()
        if body["state"] in states:
            return body
        time.sleep(0.02)
    raise AssertionError(f"timeout: {body}")


def zip_with(extra: dict[str, bytes], base: Path = GOOD) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(base) as src, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
        for info in src.infolist():
            out.writestr(info.filename, src.read(info.filename))
        for name, data in extra.items():
            out.writestr(name, data)
    return buf.getvalue()


def strings(obj) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in strings(v)]
    if isinstance(obj, list):
        return [s for v in obj for s in strings(v)]
    return []


# ---------------------------------------------------------------- 성공 흐름


def test_upload_run_poll_and_download(tmp_path):
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        r = upload(c)
        assert r.status_code == 202
        body = r.json()
        assert set(body) == {"job_id", "state"} and HEX32.match(body["job_id"]) and body["state"] == "pending"
        job_id = body["job_id"]
        done = wait_state(c, job_id, ("done", "failed"))
        assert done["state"] == "done" and done["name"] == "deck.pptx" and done["mode"] == "mock"
        res = done["result"]
        assert res["lecture_count"] >= 1 and res["mode"] == {"llm": "mock", "tts": "mock"}
        n = res["lectures"][0]["n"]
        version = res["lectures"][0]["video_version"]  # 파일 수정 시각(ns)-크기, 16진수
        assert re.fullmatch(r"[0-9a-f]+-[0-9a-f]+", version)
        assert res["lectures"][0]["video_url"] == f"/api/jobs/{job_id}/lectures/{n}/video?v={version}"  # 로그인이 꺼지면 ?v=버전
        v = c.get(res["lectures"][0]["video_url"])
        assert v.status_code == 200 and v.headers["content-type"] == "video/mp4" and v.headers["accept-ranges"] == "bytes"
        assert v.headers["x-content-type-options"] == "nosniff"
        part = c.get(res["lectures"][0]["video_url"], headers={"Range": "bytes=0-1"})
        assert part.status_code == 206 and part.content == v.content[:2]
        assert part.headers["content-range"] == f"bytes 0-1/{len(v.content)}"
        assert c.get(res["lectures"][0]["video_url"], headers={"Range": "bytes=999999-"}).status_code == 416
    jd = tmp_path / "jobs" / job_id
    assert (jd / "input.pptx").is_file() and (jd / "1_import").is_dir() and (jd / "deck_result.json").is_file()


def test_polling_goes_pending_running_done(tmp_path):
    gate = threading.Event()
    app, manager, _ = make(tmp_path, pipeline_run_fn(FakeRender(gate)))
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        running = wait_state(c, job_id, ("running", "done", "failed"))
        assert running["state"] == "running"
        assert wait_state(c, job_id, ("running",))["stages"]["import"]["state"] in ("running", "done")
        gate.set()
        done = wait_state(c, job_id, ("done", "failed"))
        assert done["state"] == "done" and all(s["state"] == "done" for s in done["stages"].values())
        assert "progress" not in done
        assert manager.wait_idle()


def test_failed_job_reports_short_code(tmp_path):
    app, manager, _ = make(tmp_path, pipeline_run_fn(FakeRender(fail=True)))
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        body = wait_state(c, job_id, ("failed", "done"))
        assert body["state"] == "failed" and body["stages"]["lecture"]["error"] == "render_failed"
        assert "result" not in body
        assert c.get(f"/api/jobs/{job_id}/lectures/1/video").status_code == 404


def test_unexpected_exception_in_runner_becomes_failed_job(tmp_path):
    def boom(*a, **k):
        raise RuntimeError(f"내부 오류 {tmp_path} {KEY}")

    app, manager, _ = make(tmp_path, boom)
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        body = wait_state(c, job_id, ("failed",))
        assert body["stages"]["import"]["error"] == "unexpected_error"
        assert str(tmp_path) not in json.dumps(body) and KEY not in json.dumps(body)
        assert manager.wait_idle() and manager.running_count() == 0


# ---------------------------------------------------------------- 업로드 검증


def job_dirs(tmp_path):
    jobs = tmp_path / "jobs"
    return [p for p in jobs.iterdir()] if jobs.exists() else []


def test_extension_is_case_insensitive_and_required(tmp_path):
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        assert upload(c, name="DECK.PPTX").status_code == 202
        manager.wait_idle()
        for bad in ("deck.ppt", "deck.pptx.txt", "deck.zip", ".pptx", "deck", "deck.pptm"):
            r = upload(c, name=bad)
            assert r.status_code == 400 and r.json()["error"] == "bad_extension", bad
    assert len(job_dirs(tmp_path)) == 1


def test_size_limit_and_chunked_body(tmp_path):
    app, manager, _ = make(tmp_path, max_upload_mb=1)
    big = zip_with({"ppt/media/pad.bin": os.urandom(2 * 1024 * 1024)})
    with TestClient(app) as c:
        r = upload(c, big)
        assert r.status_code == 413 and r.json()["error"] == "file_too_large"
        # Content-Length 없이 조각으로 보내도 읽는 도중에 끊는다
        chunks = (big[i : i + 65536] for i in range(0, len(big), 65536))
        r = c.post("/api/jobs", content=chunks, headers={"Content-Type": "multipart/form-data; boundary=x"})
        assert r.status_code == 413 and r.json()["error"] == "file_too_large"
    assert job_dirs(tmp_path) == []


def test_not_a_zip_or_not_a_pptx(tmp_path):
    app, manager, _ = make(tmp_path)
    plain_zip = io.BytesIO()
    with zipfile.ZipFile(plain_zip, "w") as z:
        z.writestr("hello.txt", "hi")
    with TestClient(app) as c:
        for data in (b"hello not a zip", b"", b"PK\x03\x04garbage-garbage", plain_zip.getvalue()):
            r = upload(c, data)
            assert r.status_code == 400 and r.json()["error"] == "not_a_pptx", data[:8]
    assert job_dirs(tmp_path) == []


def test_zip_bomb_is_rejected(tmp_path):
    app, manager, _ = make(tmp_path, max_unzipped_mb=1)
    bomb = zip_with({"ppt/media/zeros.bin": b"\0" * (3 * 1024 * 1024)})
    assert len(bomb) < 1024 * 1024 < 3 * 1024 * 1024  # 압축본은 작고 해제하면 크다
    with TestClient(app) as c:
        r = upload(c, bomb)
        assert r.status_code == 413 and r.json()["error"] == "zip_too_large"
    assert job_dirs(tmp_path) == []


def test_slide_count_limit(tmp_path):
    app, manager, _ = make(tmp_path, max_slides=3)  # good_deck 은 7장
    with TestClient(app) as c:
        r = upload(c)
        assert r.status_code == 413 and r.json()["error"] == "too_many_slides"
    assert job_dirs(tmp_path) == []


@pytest.mark.parametrize("name", ["../../evil.pptx", "..\\..\\evil.pptx", "/etc/passwd.pptx", "a\x07b\x1b[31m.pptx", "x" * 300 + ".pptx"])
def test_filename_is_never_used_for_storage(tmp_path, name):
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        r = upload(c, name=name)
        assert r.status_code == 202, r.text
        job_id = r.json()["job_id"]
        shown = c.get(f"/api/jobs/{job_id}").json()["name"]
        manager.wait_idle()
    assert len(shown) <= 80 and not re.search(r"[\x00-\x1f\x7f/\\]", shown) and ".." not in shown.replace("...", "")
    names = {p.name for p in (tmp_path / "jobs" / job_id).iterdir()}
    assert "input.pptx" in names and not any("evil" in n or "passwd" in n for n in names)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["jobs"]  # jobs 밖에는 아무것도 생기지 않았다


def test_missing_file_and_bad_form(tmp_path):
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        assert c.post("/api/jobs", data={"x": "1"}).status_code in (400,)  # urlencoded
        assert c.post("/api/jobs", files={"other": ("a.pptx", b"x")}).json()["error"] == "unsupported_param"
        assert c.post("/api/jobs", files={"file": (None, "text")}).json()["error"] in ("missing_file", "bad_extension")
        assert c.post("/api/jobs", content=b"nothing", headers={"Content-Type": "multipart/form-data"}).status_code == 400
        two = [("file", ("a.pptx", GOOD.read_bytes())), ("file", ("b.pptx", GOOD.read_bytes()))]
        assert c.post("/api/jobs", files=two).json()["error"] == "bad_form"  # 파일 둘 이상
    assert job_dirs(tmp_path) == []


# ---------------------------------------------------------------- real / llm / tts / voice 거절


@pytest.mark.parametrize("field", ["llm", "tts", "voice", "mode", "real", "provider_mode"])
def test_extra_form_fields_are_rejected_not_ignored(tmp_path, field):
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        r = upload(c, data=None, **{}) if False else c.post(
            "/api/jobs", files={"file": ("deck.pptx", GOOD.read_bytes())}, data={field: "real"}
        )
        assert r.status_code == 400 and r.json()["error"] == "unsupported_param"
    assert job_dirs(tmp_path) == [] and manager.running_count() == 0


@pytest.mark.parametrize("query", ["llm=real", "tts=real", "voice=abc", "x=1"])
def test_query_params_are_rejected(tmp_path, query):
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        r = upload(c, params=dict(p.split("=") for p in query.split("&")))
        assert r.status_code == 400 and r.json()["error"] == "unsupported_param"
    assert job_dirs(tmp_path) == []


def test_deck_upload_stays_mock_even_when_real_is_enabled(tmp_path, monkeypatch):  # 업로드는 항상 mock. PPT 의 진짜 실행은 끝난 mock 작업에서 real-estimate 로 (test_api_real_deck.py)
    monkeypatch.setenv("WEB_ALLOW_REAL", "1")
    monkeypatch.setenv("WEB_ADMIN_TOKEN", "tok-123")
    calls = []

    def spy(pptx, out, **kw):
        calls.append(kw)
        return run_deck_to_video(pptx, out, render=FakeRender(), probe=FakeRender.probe, concat=FakeRender.concat, **kw)

    app, manager, settings = make(tmp_path, spy)
    assert settings.web_allow_real is True  # 환경변수는 읽지만
    with TestClient(app) as c:
        cfg = c.get("/api/config").json()
        assert cfg["real_allowed"] is True and cfg["mode"] == "mock"  # 켜졌다는 표시만. 기본 모드는 계속 mock
        hdr = {"X-Admin-Token": "tok-123"}
        for extra in ({"llm": "real"}, {"tts": "real", "voice": "v"}, {"real": "1"}):
            r = c.post("/api/jobs", files={"file": ("deck.pptx", GOOD.read_bytes())}, data=extra, headers=hdr)
            assert r.status_code == 400 and r.json()["error"] == "unsupported_param"
        assert calls == []
        job_id = upload(c, headers=hdr).json()["job_id"]  # 토큰이 있어도 mock 으로만 돈다
        done = wait_state(c, job_id, ("done", "failed"))
    assert done["state"] == "done" and done["result"]["mode"] == {"llm": "mock", "tts": "mock"}
    assert len(calls) == 1
    kw = calls[0]
    assert kw["llm_mode"] == "mock" and kw["tts_mode"] == "mock" and kw["voice"] is None
    assert kw["dry_run"] is False and kw["yes"] is False
    assert "llm" not in kw and "tts" not in kw  # provider 를 직접 넣지 않는다
    assert kw["settings"].anthropic_api_key is None and kw["settings"].elevenlabs_api_key is None  # 환경변수에 키가 있어도
    res = json.loads((tmp_path / "jobs" / job_id / "deck_result.json").read_text(encoding="utf-8"))
    assert res["calls"]["llm"]["external_calls"] == 0 and res["calls"]["tts"]["external_calls"] == 0
    assert res["models"] == {"llm": "mock", "tts": "mock", "voice_id": "mock"}


def test_config_endpoint_has_only_display_values(tmp_path):
    app, manager, settings = make(tmp_path, web_admin_token="tok-123")
    with TestClient(app) as c:
        r = c.get("/api/config")
        body = r.json()
        assert set(body) == {"mode", "real_allowed", "max_upload_mb", "max_slides", "max_running_jobs",
                             "upload_rate_per_min", "extensions", "busy", "doc"}  # fmt: skip
        text = r.text
        assert "tok-123" not in text and KEY not in text and str(tmp_path) not in text
        assert c.get("/api/health").json()["ok"] is True


# ---------------------------------------------------------------- job_id / 경로 안전


@pytest.mark.parametrize("job_id", ["abc", "A" * 32, "g" * 32, "0" * 31, "0" * 33, "..", "%2e%2e", "..%2f..%2fetc%2fpasswd",
                                    "0" * 32 + "%2f..", "%00", "0123456789abcdef0123456789ABCDEF"])  # fmt: skip
def test_bad_job_ids_are_404(tmp_path, job_id):
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        assert c.get(f"/api/jobs/{job_id}").status_code == 404
        assert c.get(f"/api/jobs/{job_id}/lectures/1/video").status_code == 404


def test_unknown_but_valid_job_id_is_404(tmp_path):
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        r = c.get(f"/api/jobs/{'0' * 32}")
        assert r.status_code == 404 and r.json()["error"] == "job_not_found"


def test_symlinked_job_dir_is_not_followed(tmp_path):
    app, manager, _ = make(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "status.json").write_text(json.dumps(initial_status("x")))
    (tmp_path / "jobs").mkdir()
    (tmp_path / "jobs" / ("a" * 32)).symlink_to(outside, target_is_directory=True)
    with TestClient(app) as c:
        assert c.get(f"/api/jobs/{'a' * 32}").status_code == 404
        assert c.get("/api/jobs").json()["jobs"] == []


def test_video_response_is_privately_cacheable_but_other_responses_stay_no_store(tmp_path):
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, ("done",))
        v = c.get(f"/api/jobs/{job_id}/lectures/1/video")
        assert v.status_code == 200 and v.headers["cache-control"] == "private, max-age=300"  # no-store 아님, 서명 주소 만료(1시간)보다 짧음
        part = c.get(f"/api/jobs/{job_id}/lectures/1/video", headers={"Range": "bytes=0-1"})
        assert part.status_code == 206 and part.headers["cache-control"] == "private, max-age=300"
        assert c.get(f"/api/jobs/{job_id}").headers["cache-control"] == "no-store"  # 다른 응답은 그대로
        assert c.get("/api/config").headers["cache-control"] == "no-store"


def test_video_only_serves_files_listed_in_lectures_json(tmp_path):
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        done = wait_state(c, job_id, ("done",))
        count = done["result"]["lecture_count"]
        base = f"/api/jobs/{job_id}/lectures"
        assert c.get(f"{base}/1/video").status_code == 200
        for n in (0, count + 1, 999, "abc", "-1", "1.5", "01x", "%2e%2e", "1000", "+1", " 1"):
            assert c.get(f"{base}/{n}/video").status_code == 404, n
        lec_dir = tmp_path / "jobs" / job_id / "4_lecture"
        (lec_dir / "stray.mp4").write_bytes(b"secret")  # lectures.json 에 없는 파일
        assert c.get(f"{base}/{count + 1}/video").status_code == 404
        meta = json.loads((lec_dir / "lectures.json").read_text(encoding="utf-8"))
        for evil in ("../../../outside.mp4", "/etc/passwd", "stray.mp4/../x.mp4", "a/b.mp4", "..\\x.mp4", "x.txt"):
            meta["lectures"][0]["file"] = evil
            (lec_dir / "lectures.json").write_text(json.dumps(meta), encoding="utf-8")
            assert c.get(f"{base}/1/video").status_code == 404, evil
        # 심볼릭 링크 거절
        meta["lectures"][0]["file"] = "link.mp4"
        (lec_dir / "lectures.json").write_text(json.dumps(meta), encoding="utf-8")
        target = tmp_path / "private.mp4"
        target.write_bytes(b"private-bytes")
        (lec_dir / "link.mp4").symlink_to(target)
        r = c.get(f"{base}/1/video")
        assert r.status_code == 404 and b"private-bytes" not in r.content


def test_video_of_unfinished_job_is_404(tmp_path):
    gate = threading.Event()
    app, manager, _ = make(tmp_path, pipeline_run_fn(FakeRender(gate)))
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, ("running",))
        assert c.get(f"/api/jobs/{job_id}/lectures/1/video").status_code == 404
        gate.set()
        manager.wait_idle()


# ---------------------------------------------------------------- 동시 실행, 재시작, 저장 한도


def test_only_one_job_runs_and_the_second_gets_429(tmp_path):
    gate = threading.Event()
    app, manager, _ = make(tmp_path, pipeline_run_fn(FakeRender(gate)))
    with TestClient(app) as c:
        first = upload(c)
        assert first.status_code == 202
        wait_state(c, first.json()["job_id"], ("running",))
        assert c.get("/api/config").json()["busy"] is True
        second = upload(c)
        assert second.status_code == 429 and second.json()["error"] == "busy"
        assert manager.running_count() == 1 and len(job_dirs(tmp_path)) == 1  # 큐에도 폴더에도 남지 않는다
        gate.set()
        wait_state(c, first.json()["job_id"], ("done",))
        manager.wait_idle()
        assert upload(c).status_code == 202  # 끝나면 다시 받는다
        manager.wait_idle()


def test_start_slot_is_atomic_under_race(tmp_path):
    gate = threading.Event()
    app, manager, settings = make(tmp_path, lambda *a, **k: gate.wait(10))
    ids = [f"{i:032x}" for i in range(8)]
    results = []

    def go(job_id):
        try:
            manager.start(job_id)
            results.append("ok")
        except Exception as e:  # ApiError busy
            results.append(getattr(e, "code", repr(e)))

    ts = [threading.Thread(target=go, args=(i,)) for i in ids]
    [t.start() for t in ts]
    [t.join() for t in ts]
    gate.set()
    manager.wait_idle()
    assert results.count("ok") == settings.max_running_jobs == 1 and results.count("busy") == 7


def test_restart_marks_running_and_pending_jobs_interrupted(tmp_path):
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    ids = {"running": "1" * 32, "pending": "2" * 32, "done": "3" * 32}
    for state, job_id in ids.items():
        d = jobs / job_id
        d.mkdir()
        st = initial_status("x")
        if state == "running":
            st["state"] = "running"
            st["stages"]["import"]["state"] = "done"
            st["stages"]["scenes"]["state"] = "running"
        if state == "done":
            st["state"] = "done"
            for s in STAGES:
                st["stages"][s]["state"] = "done"
        write_json_atomic(d / "status.json", st)
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:  # lifespan 이 정리한다
        run, pend, done = (c.get(f"/api/jobs/{ids[k]}").json() for k in ("running", "pending", "done"))
    assert run["state"] == "failed" and run["stages"]["scenes"]["error"] == "interrupted" and run["stages"]["import"]["state"] == "done"
    assert pend["state"] == "failed" and pend["stages"]["import"]["error"] == "interrupted"
    assert done["state"] == "done"
    assert manager.store.sweep_interrupted() == []  # 두 번째는 할 일 없음


def test_storage_limit_blocks_new_jobs_without_deleting(tmp_path):
    app, manager, _ = make(tmp_path, max_stored_jobs=1)
    with TestClient(app) as c:
        assert upload(c).status_code == 202
        manager.wait_idle()
        r = upload(c)
        assert r.status_code == 503 and r.json()["error"] == "storage_full"
    assert len(job_dirs(tmp_path)) == 1


def test_rate_limit_per_ip_per_minute(tmp_path):
    now = [1000.0]
    app, manager, _ = make(tmp_path, clock=lambda: now[0], upload_rate_per_min=2)
    with TestClient(app) as c:
        codes = [upload(c, name="x.txt").status_code for _ in range(3)]  # 실패한 시도도 센다
        assert codes == [400, 400, 429]
        assert upload(c, name="x.txt").json()["error"] == "rate_limited"
        assert c.get("/api/health").status_code == 200  # 읽기는 제한하지 않는다
        now[0] += 61
        assert upload(c, name="x.txt").status_code == 400


# ---------------------------------------------------------------- 목록, 응답 안전


def test_list_has_no_limit_and_has_only_summary_fields(tmp_path):
    app, manager, _ = make(tmp_path, max_stored_jobs=100)
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    for i in range(25):
        d = jobs / f"{i:032x}"
        d.mkdir()
        write_json_atomic(d / "status.json", initial_status("x"))
        write_json_atomic(d / "job.json", {"display_name": f"d{i}.pptx", "created_at": f"2026-10-21T00:00:{i:02d}+00:00"})
    with TestClient(app) as c:
        items = c.get("/api/jobs").json()["jobs"]
    assert len(items) == 25  # 상한 없음 (예전 20: 오래된 작업이 마이페이지에서 밀려났다)
    assert all(set(j) == {"job_id", "name", "state", "kind", "mode", "flow", "created_at", "updated_at"} for j in items)
    assert [j["created_at"] for j in items] == sorted((j["created_at"] for j in items), reverse=True)


def test_responses_do_not_leak_paths_keys_or_slide_and_script_text(tmp_path):
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        job_id = upload(c).json()["job_id"]
        done = wait_state(c, job_id, ("done",))
        texts = [json.dumps(done, ensure_ascii=False), c.get("/api/jobs").text, c.get("/api/config").text,
                 c.get(f"/api/jobs/{'0' * 32}").text, c.get(f"/api/jobs/{job_id}/lectures/99/video").text,
                 upload(c, name="x.txt").text]  # fmt: skip
    blob = "\n".join(texts)
    for forbidden in (str(tmp_path), "/home", "tmp/jobs", KEY, "el-SECRET456", "sk-ant", "input_sha256", "lectures.json", "4_lecture", "input.pptx"):
        assert forbidden not in blob, forbidden
    jd = tmp_path / "jobs" / job_id
    source = strings(json.loads((jd / "1_import" / "slides.json").read_text(encoding="utf-8")))
    script = strings(json.loads((jd / "3_script" / "scenes.json").read_text(encoding="utf-8")))
    structural = set(strings(done["result"])) | set(done["result"]["templates"]) | set(done["result"]["themes"])  # 코드값(키)은 본문이 아니다
    leaked = [s for s in source + script if len(s) >= 6 and s not in structural and s in blob]
    assert leaked == []
    assert len([s for s in source if len(s) >= 6]) > 5  # 비교 대상이 실제로 있었다


def test_status_json_written_by_api_matches_pipeline_keys():
    st = initial_status("abc")
    assert tuple(st) == STATUS_KEYS
    assert all(tuple(s) == STAGE_KEYS for s in st["stages"].values()) and tuple(st["stages"]) == STAGES


def test_unknown_routes_and_methods_use_the_same_error_shape(tmp_path):
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        for r in (c.get("/nope"), c.delete(f"/api/jobs/{'0' * 32}"), c.get("/docs"), c.get("/openapi.json")):
            assert r.status_code in (404, 405) and set(r.json()) == {"error", "message"}


def test_internal_errors_do_not_leak(tmp_path):
    app, manager, _ = make(tmp_path)
    manager.store.recent = lambda limit=20: (_ for _ in ()).throw(RuntimeError(f"secret {tmp_path} {KEY}"))
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.get("/api/jobs")
    assert r.status_code == 500 and r.json()["error"] == "internal_error"
    assert str(tmp_path) not in r.text and KEY not in r.text


# ---------------------------------------------------------------- CORS


def test_cors_allows_only_configured_origins(tmp_path):
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        for origin in ("http://localhost:3007", "http://localhost:3008"):
            r = c.get("/api/health", headers={"Origin": origin})
            assert r.headers["access-control-allow-origin"] == origin
            assert "access-control-allow-credentials" not in r.headers
            pre = c.options("/api/jobs", headers={"Origin": origin, "Access-Control-Request-Method": "POST"})
            assert pre.status_code == 200 and pre.headers["access-control-allow-origin"] == origin
        for origin in ("http://localhost:3009", "http://evil.example", "https://localhost:3007", "null", "http://localhost:3007.evil.example"):
            r = c.get("/api/health", headers={"Origin": origin})
            assert "access-control-allow-origin" not in r.headers, origin
            pre = c.options("/api/jobs", headers={"Origin": origin, "Access-Control-Request-Method": "POST"})
            assert pre.status_code == 400 and "access-control-allow-origin" not in pre.headers
        bad = c.options("/api/jobs", headers={"Origin": "http://localhost:3007", "Access-Control-Request-Method": "DELETE"})
        assert bad.status_code == 400


def test_cors_origins_are_configurable_and_wildcard_is_refused(tmp_path):
    app, _, _ = make(tmp_path, cors_origins="http://localhost:5173")
    with TestClient(app) as c:
        assert c.get("/api/health", headers={"Origin": "http://localhost:5173"}).headers["access-control-allow-origin"] == "http://localhost:5173"
        assert "access-control-allow-origin" not in c.get("/api/health", headers={"Origin": "http://localhost:3007"}).headers
    for bad in ("*", "http://localhost:3007,*", "https://*.example.com"):
        with pytest.raises(ValueError):
            make(tmp_path, cors_origins=bad)


# ---------------------------------------------------------------- 오래된 작업 정리 (수동)


def test_cleanup_is_manual_and_dry_run_by_default(tmp_path):
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    now = 1_000_000_000.0
    ids = {}
    for name, age_days, state in [("new", 0.1, "done"), ("mid", 3, "done"), ("old1", 20, "done"), ("old2", 30, "failed"),
                                  ("oldrun", 40, "running")]:  # fmt: skip
        d = jobs / (name.ljust(4, "0").encode().hex().ljust(32, "0")[:32])
        d.mkdir()
        st = initial_status("x")
        st["state"] = state
        write_json_atomic(d / "status.json", st)
        os.utime(d, (now - age_days * 86400,) * 2)
        ids[name] = d.name
    (jobs / "not-a-job").mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (jobs / ("f" * 32)).symlink_to(outside, target_is_directory=True)
    stale = cleanup_jobs(jobs, keep=2, max_age_days=7, now=now)
    assert sorted(stale) == sorted([ids["old1"], ids["old2"]])  # keep 안쪽, 최근, 진행 중, 형식 밖, 링크는 제외
    assert all((jobs / i).exists() for i in ids.values())  # dry-run 은 지우지 않는다
    assert cleanup_jobs(jobs, keep=2, max_age_days=7, apply=True, now=now) == stale
    assert not (jobs / ids["old1"]).exists() and not (jobs / ids["old2"]).exists()
    assert (jobs / ids["oldrun"]).exists() and (jobs / ids["new"]).exists() and (jobs / "not-a-job").exists()
    assert outside.exists() and (jobs / ("f" * 32)).is_symlink()


def test_server_never_deletes_jobs_by_itself(tmp_path):
    app, manager, _ = make(tmp_path)
    old = tmp_path / "jobs" / ("9" * 32)
    old.mkdir(parents=True)
    write_json_atomic(old / "status.json", {**initial_status("x"), "state": "done"})
    os.utime(old, (1.0, 1.0))
    with TestClient(app) as c:
        upload(c)
        manager.wait_idle()
    assert old.exists()


def test_web_mock_style_is_server_constant_explainer_and_request_style_is_rejected(tmp_path):
    seen = []

    def spy(pptx, out, **kw):
        seen.append(kw)
        return pipeline_run_fn(FakeRender())(pptx, out, **kw)

    app, manager, _ = make(tmp_path, spy)
    with TestClient(app) as c:
        for style in ("explainer", "classic", "bogus"):  # 요청에서 style 은 값과 상관없이 받지 않는다
            for r in (c.post("/api/jobs", files=[("file", ("deck.pptx", GOOD.read_bytes(), "application/octet-stream")), ("style", (None, style))]),
                      upload(c, params={"style": style})):  # form 과 쿼리 둘 다
                assert r.status_code == 400 and r.json()["error"] == "unsupported_param"
        assert seen == [] and not list((tmp_path / "jobs").glob("*"))  # 거절된 요청은 작업도 실행도 만들지 않는다
        job_id = upload(c).json()["job_id"]
        wait_state(c, job_id, ("done",))
        assert manager.wait_idle()
    assert [kw["style"] for kw in seen] == ["explainer"] and seen[0]["llm_mode"] == "mock" and seen[0]["tts_mode"] == "mock"

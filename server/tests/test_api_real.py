"""웹 진짜 실행(real-estimate → real-approve, 흐름 B와 끝난 mock PPT 작업 = 흐름 A): 가짜 video_fn·run_fn(진짜 dry-run + mock 으로 끝까지)과 가짜 렌더러만 쓴다.
진짜 Claude·ElevenLabs 호출 없음: 네트워크 함수는 부르면 실패하게 막아 두고, 영상은 mock 모드로 만든다. 키가 환경에 있어도 통과한다."""

import json
import logging
import re
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_api import GOOD, KEY, FakeRender, strings, upload, wait_state
from test_api_doc import MD, post_doc, review_job
from test_script_marker_word import GOOD as GOOD_SCRIPT
from test_script_marker_word import LONG, scene
from test_script_marker_word import FakeLLM as ScriptLLM

from api import real_run
from api.jobs import JobManager
from api.main import create_app
from api.settings import ApiSettings
from pipeline import script_gen as sg
from pipeline.deck_to_video import DeckAborted, DeckError, run_deck_to_video
from pipeline.deck_to_video import COPYRIGHT_NOTICE as PPT_NOTICE
from pipeline.outline_to_video import COPYRIGHT_NOTICE as DOC_NOTICE
from pipeline.outline_to_video import run_outline_to_video

pytestmark = pytest.mark.skipif(not MD.exists() or not GOOD.exists(), reason="samples/ missing")

TOKEN = "tok-ADMIN-789"
VOICE = "VOICE-SECRET-ID"
EL_KEY = "el-SECRET456"  # test_api.no_network 가 넣는 값과 같다
SECRETS = (KEY, EL_KEY, TOKEN, VOICE)
HDR = {"X-Admin-Token": TOKEN}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 네트워크 호출 시도")

    monkeypatch.setattr("providers.llm.claude._urllib_post", boom)
    monkeypatch.setattr("providers.tts.elevenlabs._urllib_post", boom)
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setenv("ELEVENLABS_API_KEY", EL_KEY)
    monkeypatch.setenv("ELEVENLABS_DEFAULT_VOICE_ID", VOICE)
    monkeypatch.setenv("WEB_ALLOW_REAL", "1")
    monkeypatch.setenv("WEB_ADMIN_TOKEN", TOKEN)


class FakeVideo:
    """흐름 B 의 video_fn 자리. dry_run 은 진짜 파이프라인의 예상 계산(외부 호출 0회)을 그대로 쓴다.
    진짜 모드로 불리면 파이프라인처럼 확인(confirm)을 거친 뒤, mock 모드로 끝까지 만든다 (provider 는 만들지 않는다)."""

    def __init__(self, render: FakeRender, fail: str | None = None, drift: bool = False, script_llm: ScriptLLM | None = None) -> None:
        self.render, self.fail, self.drift, self.script_llm = render, fail, drift, script_llm
        self.script_results: list[dict] = []
        self.calls: list[dict] = []
        self.real_runs: list[dict] = []
        self.confirmed: list[dict] = []

    def __call__(self, outline, out, **kw):
        self.calls.append(kw)
        if kw.get("dry_run"):
            return run_outline_to_video(outline, out, **kw)
        if kw["llm_mode"] == "real" or kw["tts_mode"] == "real":
            self.real_runs.append(kw)
            est = run_outline_to_video(outline, out, **{**kw, "dry_run": True, "say": lambda _m: None})["estimate"]
            if self.drift:
                est = {**est, "scenes": est["scenes"] + 1}
            if not kw["yes"] and not kw["confirm"](est):  # 파이프라인과 같은 순서: 확인을 거치지 않고는 아무것도 부르지 않는다
                raise DeckAborted("user_aborted", "사용자가 중단했습니다 (호출 0회)")
            self.confirmed.append(est)
            if self.script_llm is not None:  # 대본 단계만 진짜 script_gen 에 가짜 LLM 을 물려 돌린다 (넘겨받은 allow_length_warning 그대로)
                src = Path(out).parent / "fake-script"  # 영상 폴더(out) 밖: 비어 있지 않으면 파이프라인이 거절한다
                src.mkdir(parents=True, exist_ok=True)
                (src / "in.json").write_text(json.dumps({"scenes": [scene()]}, ensure_ascii=False), encoding="utf-8")
                self.script_results.append(sg.run_script_gen(src / "in.json", src / "out", llm=self.script_llm, model_label="fake",
                                                             say=lambda _m: None, allow_length_warning=kw.get("allow_length_warning", False)))  # fmt: skip
            if self.fail == "before":
                raise DeckError("render_failed", "x")
            if self.fail == "after_tts":
                Path(out).mkdir(parents=True, exist_ok=True)
                (Path(out) / "status.json").write_text(json.dumps({"stages": {"lecture": {"state": "running"}}}), encoding="utf-8")
                raise DeckError("render_failed", "x")
            kw = {**kw, "llm_mode": "mock", "tts_mode": "mock", "voice": None}
        return run_outline_to_video(outline, out, render=self.render, probe=self.render.probe, concat=self.render.concat, **kw)

    def dry_calls(self) -> int:
        return sum(1 for k in self.calls if k.get("dry_run"))


class FakeDeck:
    """흐름 A 의 run_fn 자리 (JobManager.run_fn). mock 실행과 dry_run 은 진짜 파이프라인 그대로.
    진짜 모드로 불리면 FakeVideo 처럼 확인(confirm)을 거친 뒤 mock 으로 끝까지 만든다.
    drift 면 진짜 파이프라인이 진짜 모드로 확인 단계까지 가서(키는 있지만 호출은 없다) 예상이 다르다고 중단한다.
    dry_gate 가 있으면 dry_run 이 풀어 줄 때까지 기다린다 (예상 시간 제한 시험)."""

    def __init__(self, render: FakeRender, fail: str | None = None, drift: bool = False) -> None:
        self.render, self.fail, self.drift = render, fail, drift
        self.dry_gate: threading.Event | None = None
        self.calls: list[dict] = []
        self.real_runs: list[dict] = []
        self.confirmed: list[dict] = []

    def _run(self, pptx, out, **kw):
        return run_deck_to_video(pptx, out, render=self.render, probe=self.render.probe, concat=self.render.concat, **kw)

    def __call__(self, pptx, out, **kw):
        self.calls.append(kw)
        if kw.get("dry_run"):
            if self.dry_gate is not None:
                assert self.dry_gate.wait(20), "dry_gate timeout"
            return self._run(pptx, out, **kw)
        if kw["llm_mode"] == "real" or kw["tts_mode"] == "real":
            self.real_runs.append(kw)
            if self.drift:
                confirm = kw["confirm"]
                return self._run(pptx, out, **{**kw, "confirm": lambda est: confirm({**est, "scenes": est["scenes"] + 1})})
            est = self._run(pptx, out, **{**kw, "dry_run": True, "say": lambda _m: None})["estimate"]
            if not kw["yes"] and not kw["confirm"](est):
                raise DeckAborted("user_aborted", "사용자가 중단했습니다 (호출 0회)")
            self.confirmed.append(est)
            if self.fail == "before":
                raise DeckError("render_failed", "x")
            if self.fail == "after_tts":
                Path(out).mkdir(parents=True, exist_ok=True)
                (Path(out) / "status.json").write_text(json.dumps({"stages": {"lecture": {"state": "running"}}}), encoding="utf-8")
                raise DeckError("render_failed", "x")
            kw = {**kw, "llm_mode": "mock", "tts_mode": "mock", "voice": None}
        return self._run(pptx, out, **kw)

    def dry_calls(self) -> int:
        return sum(1 for k in self.calls if k.get("dry_run"))


def build(tmp_path, *, fail=None, drift=False, render=None, script_llm=None, **kw):
    kw.setdefault("jobs_dir", tmp_path / "jobs")
    kw.setdefault("real_storage_dir", tmp_path / "real")
    kw.setdefault("upload_rate_per_min", 0)
    settings = ApiSettings(_env_file=None, **kw)
    render = render or FakeRender()
    video = FakeVideo(render, fail, drift, script_llm)
    deck = FakeDeck(render, fail, drift)
    manager = JobManager(settings, run_fn=deck, video_fn=video)
    app = create_app(settings, manager=manager)
    return SimpleNamespace(app=app, manager=manager, settings=settings, video=video, deck=deck, usage=app.state.usage, root=settings.resolved_jobs_dir())


FLOWS = ["doc", "deck"]


def new_job(c, e, flow):
    """안전 테스트의 준비 단계. doc: 목차 확인 대기 작업 / deck: 끝난 mock PPT 작업 (스레드까지 끝나 폴더가 더 바뀌지 않는다).
    돌려주는 것: (job_id, 시작 상태, 호출을 기록하는 가짜)."""
    if flow == "doc":
        job_id, _ = review_job(c)
        return job_id, "review", e.video
    job_id = upload(c).json()["job_id"]
    assert wait_done(c, job_id)["state"] == "done"
    assert e.manager.wait_idle()
    return job_id, "done", e.deck


def estimate(c, job_id, headers=HDR):
    return c.post(f"/api/jobs/{job_id}/real-estimate", headers=headers)


def real_approve(c, job_id, est_hash, headers=HDR, **extra):
    return c.post(f"/api/jobs/{job_id}/real-approve", headers=headers, json={"estimate_hash": est_hash, **extra})


def wait_done(c, job_id):
    """done 이 보인 뒤 결과 요약(result)까지 나올 때까지 (기존 흐름도 state 가 먼저 done 이 되는 짧은 틈이 있다)."""
    for _ in range(500):
        body = wait_state(c, job_id, {"done", "failed"})
        if body["state"] == "failed" or body.get("result"):
            return body
        time.sleep(0.01)
    raise AssertionError("result 가 나오지 않았다")


def tree(d: Path) -> dict[str, bytes]:
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file() and not p.is_symlink()}


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 안전 조건: 꺼짐, 토큰 없음, 틀림 → real 불가 (video_fn 호출 0회)


@pytest.mark.parametrize(
    ("env", "headers", "status", "code"),
    [
        ({"WEB_ALLOW_REAL": "0"}, HDR, 403, "real_disabled"),  # 설정이 꺼져 있다 (토큰이 맞아도)
        ({"WEB_ADMIN_TOKEN": ""}, HDR, 403, "real_disabled"),  # 토큰이 설정되지 않았다
        ({}, {}, 401, "admin_required"),  # 헤더 없음
        ({}, {"X-Admin-Token": "wrong"}, 401, "admin_required"),
        ({}, {"X-Admin-Token": TOKEN + "x"}, 401, "admin_required"),
        ({}, {"X-Admin-Token": ""}, 401, "admin_required"),
    ],
)
@pytest.mark.parametrize("route", ["real-estimate", "real-approve"])
@pytest.mark.parametrize("flow", FLOWS)
def test_real_is_impossible_without_setting_and_correct_token(tmp_path, monkeypatch, env, headers, status, code, route, flow):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id, start, fake = new_job(c, e, flow)
        before, ids = tree(e.root / job_id), sorted(e.manager.store.all_ids())
        calls = len(fake.calls)
        kw = {"json": {"estimate_hash": "0" * 64}} if route == "real-approve" else {}
        r = c.post(f"/api/jobs/{job_id}/{route}", headers=headers, **kw)
        assert r.status_code == status and r.json()["error"] == code
        assert c.get("/api/config").json()["real_allowed"] is (code != "real_disabled")
        assert len(fake.calls) == calls and fake.real_runs == []  # dry-run 도 부르지 않았다
        assert tree(e.root / job_id) == before and c.get(f"/api/jobs/{job_id}").json()["state"] == start
        assert sorted(e.manager.store.all_ids()) == ids  # 새 작업도 만들지 않았다
        assert not (tmp_path / "real").exists()
        assert e.manager.wait_idle()


def test_config_real_allowed_follows_the_setting_only(tmp_path, monkeypatch):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        cfg = c.get("/api/config").json()
        assert cfg["real_allowed"] is True and cfg["mode"] == "mock"
        assert set(cfg) == {"mode", "real_allowed", "max_upload_mb", "max_slides", "max_running_jobs", "upload_rate_per_min",
                            "extensions", "busy", "doc"}  # fmt: skip
        assert not any(s in json.dumps(cfg) for s in SECRETS)


# ---------------------------------------------------------------- 요청 본문과 쿼리의 llm/tts/voice 는 계속 거절


@pytest.mark.parametrize("query", ["llm=real", "tts=real", "voice=x", "x=1"])
@pytest.mark.parametrize("flow", FLOWS)
def test_queries_are_rejected_on_every_route_even_with_a_valid_token(tmp_path, query, flow):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id, _, fake = new_job(c, e, flow)
        calls = len(fake.calls)
        for path, kw in ((f"/api/jobs/{job_id}/real-estimate", {}), (f"/api/jobs/{job_id}/real-approve", {"json": {"estimate_hash": "0" * 64}}),
                         (f"/api/jobs/{job_id}/approve", {}), ("/api/doc-jobs", {"data": {"topic": "x"}})):  # fmt: skip
            r = c.post(f"{path}?{query}", headers=HDR, **kw)
            assert r.status_code == 400 and r.json()["error"] == "unsupported_param", path
        assert upload(c, params={query.split("=")[0]: "real"}, headers=HDR).json()["error"] == "unsupported_param"
        assert len(fake.calls) == calls and fake.real_runs == []
        assert e.manager.wait_idle()


@pytest.mark.parametrize("extra", [{"llm": "real"}, {"tts": "real"}, {"voice": "v"}, {"yes": True}, {"max_chars": 99999}, {"mode": "real"}])
@pytest.mark.parametrize("flow", FLOWS)
def test_body_fields_are_rejected_not_ignored(tmp_path, extra, flow):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id, _, fake = new_job(c, e, flow)
        h = estimate(c, job_id).json()["estimate_hash"]
        r = real_approve(c, job_id, h, **extra)
        assert r.status_code == 400 and r.json()["error"] == "unsupported_param"
        r = c.post(f"/api/jobs/{job_id}/real-estimate", headers=HDR, json=extra)  # 예상은 본문이 없다
        assert r.status_code == 400 and r.json()["error"] == "unsupported_param"
        assert fake.real_runs == [] and not (tmp_path / "real").exists()
        assert e.manager.wait_idle()


@pytest.mark.parametrize("body", ["not json", "[]", '{"estimate_hash": 1}', '{"estimate_hash": "abc"}', '{"estimate_hash": "' + "G" * 64 + '"}'])
@pytest.mark.parametrize("flow", FLOWS)
def test_bad_approve_bodies_are_bad_request(tmp_path, body, flow):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id, _, fake = new_job(c, e, flow)
        r = c.post(f"/api/jobs/{job_id}/real-approve", headers={**HDR, "Content-Type": "application/json"}, content=body)
        assert r.status_code == 400 and r.json()["error"] == "bad_request"
        assert c.post(f"/api/jobs/{job_id}/real-approve", headers=HDR, content=b"{}").json()["error"] == "bad_request"  # JSON 이 아니다
        assert fake.real_runs == []


# ---------------------------------------------------------------- 기존 approve 는 항상 mock


def test_plain_approve_is_always_mock_even_when_real_is_enabled(tmp_path):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        assert c.post(f"/api/jobs/{job_id}/approve", headers=HDR).status_code == 202  # 토큰과 키가 다 있어도
        done = wait_done(c, job_id)
        assert done["state"] == "done" and done["mode"] == "mock" and done["result"]["mode"] == {"llm": "mock", "tts": "mock"}
    kw = e.video.calls[-1]
    assert kw["llm_mode"] == "mock" and kw["tts_mode"] == "mock" and kw["voice"] is None and kw["yes"] is False and kw["dry_run"] is False
    assert "confirm" not in kw and "max_scenes" not in kw and "max_chars" not in kw
    assert not kw.get("allow_length_warning", False)  # mock 승인은 그대로 (넘기지 않는다)
    assert kw["settings"].anthropic_api_key is None and kw["settings"].elevenlabs_api_key is None  # 환경변수에 키가 있어도
    assert e.video.real_runs == [] and e.video.dry_calls() == 0 and not (tmp_path / "real").exists()
    assert "real" not in read(e.root / job_id / "job.json") and read(e.root / job_id / "job.json").get("mode") is None


# ---------------------------------------------------------------- real-estimate: 호출 0회, 작업 폴더에 쓰지 않음


def test_estimate_is_free_read_only_and_shaped(tmp_path, monkeypatch):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        before = tree(e.root / job_id)
        r = estimate(c, job_id)
        assert r.status_code == 200, r.text
        body = r.json()
        assert set(body) == {"job_id", "estimate_hash", "estimate", "copyright_notice", "busy"} and body["job_id"] == job_id
        assert len(body["estimate_hash"]) == 64 and body["busy"] is False and "외부 API" in body["copyright_notice"]
        assert body["copyright_notice"] == DOC_NOTICE and "목차와 참고 자료" in DOC_NOTICE and body["copyright_notice"] != PPT_NOTICE
        est = body["estimate"]
        assert set(est) == {"scenes", "claude", "tts", "limits", "daily"}
        assert set(est["claude"]) == {"model", "min_calls", "max_calls"} and set(est["tts"]) == {"chars", "chars_reserved"}
        assert est["limits"] == {"max_scenes": 12, "max_chars": 2500} and est["daily"]["limit"] == 6000 and est["daily"]["used"] == 0
        assert est["scenes"] >= 1 and est["claude"]["min_calls"] == est["scenes"] + 1 and est["claude"]["max_calls"] >= est["claude"]["min_calls"]
        assert est["tts"]["chars"] > 0 and est["tts"]["chars_reserved"] >= est["tts"]["chars"]
        assert est["daily"]["remaining_after"] == 6000 - est["tts"]["chars_reserved"]
        assert tree(e.root / job_id) == before  # 작업 폴더에 아무것도 쓰지 않았다 (목차도 승인되지 않았다)
        assert read(e.root / job_id / "outline" / "outline.json")["review"]["status"] != "approved"
        assert list(scratch.iterdir()) == []  # 임시 폴더도 남지 않는다
        assert not (tmp_path / "real").exists()  # 카운터에도 쓰지 않는다
        assert c.get(f"/api/jobs/{job_id}").json()["state"] == "review"
        assert e.video.dry_calls() >= 1 and all(k["dry_run"] for k in e.video.calls[-1:]) and e.video.real_runs == []
        assert e.video.calls[-1]["yes"] is False and e.video.calls[-1]["settings"] is not None
        assert estimate(c, job_id).json()["estimate_hash"] == body["estimate_hash"]  # 같은 입력이면 같은 해시
        assert e.manager.wait_idle()


# ---------------------------------------------------------------- real-approve: 인자, 확인(confirm) 경로, 표시


def test_real_approve_args_keep_the_confirm_path_and_show_real(tmp_path):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        q = estimate(c, job_id).json()
        r = real_approve(c, job_id, q["estimate_hash"])
        assert r.status_code == 202 and r.json() == {"job_id": job_id, "state": "running", "mode": "real"}
        done = wait_done(c, job_id)
        assert done["state"] == "done" and done["mode"] == "real", done
        row = next(j for j in c.get("/api/jobs").json()["jobs"] if j["job_id"] == job_id)
        assert row["mode"] == "real" and row["flow"] == "doc"
        assert c.get(f"/api/jobs/{job_id}/outline").json()["approved"]
    assert len(e.video.real_runs) == 1
    kw = e.video.real_runs[0]
    assert kw["llm_mode"] == "real" and kw["tts_mode"] == "real" and kw["voice"] == VOICE
    assert kw["yes"] is False  # 확인을 건너뛰지 않는다
    assert callable(kw["confirm"]) and kw["dry_run"] is False and kw["pptx"] is True
    assert kw["allow_length_warning"] is True  # 서버가 고정 (요청에서 받지 않는다)
    assert kw["max_scenes"] == 12 and kw["max_chars"] == 2500  # 요청이 아니라 서버 설정
    assert "llm" not in kw and "scenes_llm" not in kw and "tts" not in kw  # provider 를 직접 넣지 않는다
    assert len(e.video.confirmed) == 1  # 파이프라인의 확인 단계가 실제로 불렸고 사람이 본 숫자와 같았다
    assert e.video.confirmed[0]["scenes"] == q["estimate"]["scenes"] and e.video.confirmed[0]["tts"]["estimated_chars"] == q["estimate"]["tts"]["chars"]
    meta = read(e.root / job_id / "job.json")
    assert meta["mode"] == "real" and meta["real"] == {"reserved_chars": q["estimate"]["tts"]["chars_reserved"], "hash8": q["estimate_hash"][:8]}
    assert read(tmp_path / "real" / f"usage-{e.usage.day()}.json")["jobs"] == {job_id: q["estimate"]["tts"]["chars_reserved"]}
    assert e.manager.wait_idle()


def test_confirm_blocks_the_run_when_the_pipeline_estimate_differs_from_what_the_human_saw(tmp_path):
    e = build(tmp_path, drift=True)  # 실행 직전 파이프라인 예상이 승인한 숫자와 다르다
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        assert real_approve(c, job_id, estimate(c, job_id).json()["estimate_hash"]).status_code == 202
        done = wait_state(c, job_id, {"done", "failed"})
        assert done["state"] == "failed" and done["stages"]["scenes"]["error"] == "user_aborted"
        assert e.video.confirmed == []  # 확인을 통과하지 못했으니 만들기 시작도 안 했다
        assert e.usage.used() == 0  # 음성 전에 멈췄으니 환불
        assert e.manager.wait_idle()


def test_confirm_matching_compares_every_number():
    approved = {"scenes": 5, "chars": 1000, "min_calls": 6, "max_calls": 12}
    ok = {"scenes": 5, "tts": {"estimated_chars": 1000}, "llm": {"min_calls": 6, "max_calls": 12}}
    confirm = real_run.confirm_matching(approved)
    assert confirm(ok) is True
    assert confirm({**ok, "scenes": 6}) is False
    assert confirm({**ok, "tts": {"estimated_chars": 1001}}) is False
    assert confirm({**ok, "llm": {"min_calls": 6, "max_calls": 13}}) is False
    assert confirm({**ok, "llm": {"min_calls": 7, "max_calls": 12}}) is False


# ---------------------------------------------------------------- 길이 경고 통과 (서버 고정)


def test_length_only_violation_passes_on_the_real_path_and_is_recorded(tmp_path):
    llm = ScriptLLM(LONG, LONG)  # 길이만 어긋난 대본 두 번 (재요청 뒤에도)
    e = build(tmp_path, script_llm=llm)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        assert real_approve(c, job_id, estimate(c, job_id).json()["estimate_hash"]).status_code == 202
        assert wait_done(c, job_id)["state"] == "done"
    assert len(llm.calls) == 2
    [res] = e.video.script_results
    assert res["allow_length_warning"] is True and res["length_warning_scenes"] == [0]
    assert [w["kind"] for w in res["scenes"][0]["length_warnings"]] == ["length_out_of_range"]  # 경고는 결과에 남는다
    assert e.manager.wait_idle()


def test_marker_violation_still_stops_the_real_path(tmp_path):
    # 마커가 하나도 없음(marker_set, 보정 불가) + 긴 문장. 마커 위반이라 경고로 통과하지 않는다
    bad = re.sub(r"\{\{e\d\}\}", "", GOOD_SCRIPT) + " " + "가" * 55 + "."
    e = build(tmp_path, script_llm=ScriptLLM(bad, bad))
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        assert real_approve(c, job_id, estimate(c, job_id).json()["estimate_hash"]).status_code == 202
        assert wait_state(c, job_id, {"done", "failed"})["state"] == "failed"
        assert e.usage.used() == 0  # 음성 전에 멈췄으니 환불
    errs = read(next(e.root.glob("*/fake-script/out/errors.json")))["errors"][0]["violations"]
    assert "marker_set" in {v["kind"] for v in errs}
    assert e.video.script_results == [] and e.manager.wait_idle()


def test_missing_marker_is_autofixed_on_the_real_path(tmp_path):
    bad = GOOD_SCRIPT.replace("{{e3}}", "") + " " + "가" * 55 + "."  # 마커 하나만 빠짐 + 긴 문장: 보정 + 길이 경고로 끝까지 간다
    e = build(tmp_path, script_llm=ScriptLLM(bad, bad))
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        assert real_approve(c, job_id, estimate(c, job_id).json()["estimate_hash"]).status_code == 202
        assert wait_done(c, job_id)["state"] == "done"
    [res] = e.video.script_results
    assert res["warnings"] == ["marker_autofixed: scene 1, e3"] and res["scenes"][0]["markers"] == ["e1", "e2", "e3"]
    assert e.manager.wait_idle()


def test_allow_length_warning_is_not_in_the_hash_or_the_request(tmp_path):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        r = real_approve(c, job_id, estimate(c, job_id).json()["estimate_hash"], allow_length_warning=False)
        assert r.status_code == 400 and r.json()["error"] == "unsupported_param"  # 요청에서 받지 않는다
        assert e.video.real_runs == [] and e.manager.wait_idle()
    assert "allow_length_warning" not in Path(real_run.__file__).read_text(encoding="utf-8")  # 해시 입력에 없다
    assert all("allow_length_warning" not in k for k in e.video.calls)  # estimate(dry-run)에도 넘기지 않는다


# ---------------------------------------------------------------- 해시


def test_hash_must_match_the_current_estimate(tmp_path):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        a, _ = review_job(c)
        assert e.manager.wait_idle()
        b, _ = review_job(c)
        ha = estimate(c, a).json()["estimate_hash"]
        hb = estimate(c, b).json()["estimate_hash"]
        assert ha != hb  # 작업 id 가 들어간다
        r = real_approve(c, a, hb)
        assert r.status_code == 409 and r.json()["error"] == "estimate_changed"
        assert real_approve(c, a, "0" * 64).json()["error"] == "estimate_changed"
        # 목차가 바뀌면(승인 전에 고치면) 다시 받아야 한다
        md = e.root / a / "outline" / "outline.md"
        md.write_text(md.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        assert real_approve(c, a, ha).json()["error"] == "estimate_changed"
        ha2 = estimate(c, a).json()["estimate_hash"]
        assert ha2 != ha
        # 날짜가 넘어가면 예상이 낡은 것
        e.usage.clock = lambda: datetime(2031, 1, 2, 9, 0, tzinfo=real_run.TZ)
        assert real_approve(c, a, ha2).json()["error"] == "estimate_changed"
        assert e.video.real_runs == [] and not (tmp_path / "real").exists()
        assert c.get(f"/api/jobs/{a}").json()["state"] == "review"
        assert e.manager.wait_idle()


def test_hash_cannot_be_forged_without_the_token(tmp_path, monkeypatch):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        h = estimate(c, job_id).json()["estimate_hash"]
    monkeypatch.setenv("WEB_ADMIN_TOKEN", "another-token")  # 토큰이 다르면 같은 입력도 다른 해시
    e2 = build(tmp_path, jobs_dir=e.root)
    with TestClient(e2.app) as c:
        r = real_approve(c, job_id, h, headers={"X-Admin-Token": "another-token"})
        assert r.status_code == 409 and r.json()["error"] == "estimate_changed"
        assert e2.manager.wait_idle()


# ---------------------------------------------------------------- 상한: 씬 수, 글자 수, 하루 누적

@pytest.mark.parametrize(
    ("kw", "code"),
    [({"real_max_scenes": 1}, "max_scenes_exceeded"), ({"real_max_chars": 10}, "max_chars_exceeded"),
     ({"real_daily_chars": 10}, "daily_chars_exceeded")],
)  # fmt: skip
def test_limits_stop_at_estimate_before_any_call(tmp_path, kw, code):
    e = build(tmp_path, **kw)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        r = estimate(c, job_id)
        assert r.status_code == 400 and r.json()["error"] == "estimate_exceeded" and code in r.json()["exceeded"]
        assert r.json()["estimate"]["scenes"] >= 1 and "estimate_hash" not in r.json()
        r = real_approve(c, job_id, "0" * 64)  # 해시를 알아도(받을 수 없지만) 상한은 승인에서도 먼저 막는다
        assert r.status_code == 400 and r.json()["error"] == "estimate_exceeded"
        assert e.video.real_runs == [] and not (tmp_path / "real" / f"usage-{e.usage.day()}.json").exists()
        assert c.get(f"/api/jobs/{job_id}").json()["state"] == "review"
        assert e.manager.wait_idle()


def test_daily_counter_accumulates_and_blocks_the_next_estimate(tmp_path):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        a, _ = review_job(c)
        assert e.manager.wait_idle()
        b, _ = review_job(c)
        assert e.manager.wait_idle()
        qa = estimate(c, a).json()
        reserve = qa["estimate"]["tts"]["chars_reserved"]
        e.settings.real_daily_chars = reserve + reserve // 2  # 한 번은 되고 두 번째는 안 되는 상한
        assert real_approve(c, a, qa["estimate_hash"]).json()["error"] == "estimate_changed"  # 상한도 해시에 들어 있다
        qa = estimate(c, a).json()
        assert real_approve(c, a, qa["estimate_hash"]).status_code == 202
        assert wait_state(c, a, {"done", "failed"})["state"] == "done"
        assert e.usage.used() == reserve
        r = estimate(c, b)
        assert r.status_code == 400 and r.json()["error"] == "estimate_exceeded" and "daily_chars_exceeded" in r.json()["exceeded"]
        assert len(e.video.real_runs) == 1
        e.usage.clock = lambda: datetime(2031, 1, 2, 0, 5, tzinfo=real_run.TZ)  # 다음 날(Asia/Seoul)은 0 에서 시작
        assert estimate(c, b).status_code == 200 and e.usage.used() == 0
        assert e.manager.wait_idle()


def test_usage_reserve_is_atomic_under_race_and_release_works(tmp_path):
    u = real_run.Usage(tmp_path / "u", clock=lambda: datetime(2030, 5, 5, 12, 0, tzinfo=real_run.TZ))
    day, results = u.day(), []

    def go(i):
        try:
            u.reserve(f"job{i}", 400, 1000, day)
            results.append("ok")
        except Exception as ex:  # noqa: BLE001
            results.append(getattr(ex, "code", "?"))

    threads = [threading.Thread(target=go, args=(i,)) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count("ok") == 2 and results.count("estimate_exceeded") == 6 and u.used() == 800
    held = next(iter(json.loads((tmp_path / "u" / f"usage-{day}.json").read_text())["jobs"]))
    u.reserve(held, 400, 1000, day)  # 같은 작업의 재예약은 두 번 세지 않는다
    assert u.used() == 800
    u.release("job-never", day)
    first = next(iter(json.loads((tmp_path / "u" / f"usage-{day}.json").read_text())["jobs"]))
    u.release(first, day)
    assert u.used() == 400
    assert (tmp_path / "u" / ".lock").exists() and not list((tmp_path / "u").glob("*.tmp"))


def test_show_prints_numbers_only_and_writes_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("REAL_STORAGE_DIR", str(tmp_path / "real"))
    monkeypatch.setenv("REAL_DAILY_CHARS", "6000")
    assert real_run.main(["--show"]) == 0
    assert not (tmp_path / "real").exists()  # 읽기 전용: 폴더도 만들지 않는다
    real_run.Usage(tmp_path / "real").reserve("j1", 1234, 6000, real_run.Usage(tmp_path / "real").day())
    assert real_run.main(["--show"]) == 0
    out = capsys.readouterr().out
    assert "예약 0자" in out and "예약 1,234자" in out and "남음 4,766자" in out and "작업 1개" in out and "켜짐" in out
    assert not any(s in out for s in SECRETS)
    with pytest.raises(SystemExit):
        real_run.main([])  # --show 가 꼭 필요하다


# ---------------------------------------------------------------- 시작 실패, 실행 실패, 재시작의 복구

def test_busy_start_rolls_everything_back(tmp_path):
    gate = threading.Event()
    e = build(tmp_path, render=FakeRender(gate=gate))
    with TestClient(e.app) as c:
        a, _ = review_job(c)
        assert e.manager.wait_idle()
        b, _ = review_job(c)
        assert e.manager.wait_idle()
        h = estimate(c, b).json()["estimate_hash"]
        assert c.post(f"/api/jobs/{a}/approve").status_code == 202  # 슬롯 하나를 쓰고 있다
        before = (e.root / b / "job.json").read_bytes()
        r = real_approve(c, b, h)
        assert r.status_code == 429 and r.json()["error"] == "busy"
        assert c.get(f"/api/jobs/{b}").json()["state"] == "review"  # 승인 대기 그대로
        assert (e.root / b / "job.json").read_bytes() == before and e.usage.used() == 0 and e.video.real_runs == []
        gate.set()
        assert wait_state(c, a, {"done", "failed"})["state"] == "done"
        assert real_approve(c, b, estimate(c, b).json()["estimate_hash"]).status_code == 202  # 슬롯이 비면 된다
        assert wait_state(c, b, {"done", "failed"})["state"] == "done"
        assert e.manager.wait_idle()


def test_second_approve_of_the_same_job_is_refused(tmp_path):
    gate = threading.Event()
    e = build(tmp_path, render=FakeRender(gate=gate))
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        h = estimate(c, job_id).json()["estimate_hash"]
        codes = []

        def go():
            codes.append(real_approve(c, job_id, h).status_code)

        ts = [threading.Thread(target=go) for _ in range(2)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert sorted(codes) in ([202, 409], [202, 429]) and len(e.video.real_runs) <= 1
        reserved = e.usage.used()
        assert real_approve(c, job_id, h).status_code in (409, 429)  # 다시 승인해도 두 번 예약하지 않는다
        assert e.usage.used() == reserved
        gate.set()
        assert wait_state(c, job_id, {"done", "failed"})["state"] == "done"
        assert real_approve(c, job_id, h).status_code == 409  # 끝난 작업은 not_in_review
        assert e.usage.used() == reserved and len(e.video.real_runs) == 1
        assert e.manager.wait_idle()


def test_failure_before_tts_refunds_and_after_tts_keeps_the_reservation(tmp_path):
    for fail, kept in (("before", False), ("after_tts", True)):
        e = build(tmp_path / fail, fail=fail)
        with TestClient(e.app) as c:
            job_id, _ = review_job(c)
            q = estimate(c, job_id).json()
            assert real_approve(c, job_id, q["estimate_hash"]).status_code == 202
            done = wait_state(c, job_id, {"done", "failed"})
            assert done["state"] == "failed" and done["mode"] == "real"
            assert e.usage.used() == (q["estimate"]["tts"]["chars_reserved"] if kept else 0), fail
            assert e.manager.wait_idle()


def test_restart_marks_the_run_interrupted_and_keeps_the_counter(tmp_path):
    gate = threading.Event()
    render = FakeRender(gate=gate)
    e = build(tmp_path, render=render)
    with TestClient(e.app) as c:
        job_id, _ = review_job(c)
        q = estimate(c, job_id).json()
        assert real_approve(c, job_id, q["estimate_hash"]).status_code == 202
        for _ in range(500):  # 실행 스레드가 렌더 게이트에 닿을 때까지 (그 전에는 status.json 을 같이 쓰고 있다)
            if render.calls:
                break
            time.sleep(0.01)
        assert render.calls
        reserve = q["estimate"]["tts"]["chars_reserved"]
        assert e.usage.used() == reserve
        e2 = build(tmp_path)  # 같은 폴더로 서버를 다시 띄운다 (옛 스레드는 아직 게이트에 있다)
        with TestClient(e2.app) as c2:
            body = c2.get(f"/api/jobs/{job_id}").json()
            assert body["state"] == "failed" and body["mode"] == "real"
            assert e2.usage.used() == reserve  # 환불하지 않는다 (이미 썼을 수 있다)
            assert not any(j["state"] == "running" for j in c2.get("/api/jobs").json()["jobs"])
        gate.set()
        e.manager.wait_idle()


# ---------------------------------------------------------------- 그 밖의 거절

def test_other_jobs_and_states_are_refused_before_any_call(tmp_path):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        for jid in ("0" * 32, "../x"):
            for r in (estimate(c, jid), real_approve(c, jid, "0" * 64)):
                assert r.status_code in (404, 409) and r.json()["error"] in ("not_in_review", "job_not_found"), jid
        deck = upload(c).json()["job_id"]  # 흐름 A: 끝난 mock 작업은 이제 원본이 될 수 있다 (자세한 거절 조건은 test_api_real_deck.py)
        assert wait_done(c, deck)["state"] == "done"
        assert e.manager.wait_idle() and e.deck.real_runs == []
        doc, _ = review_job(c)
        assert c.post(f"/api/jobs/{doc}/approve").status_code == 202
        wait_state(c, doc, {"done", "failed"})
        assert estimate(c, doc).json()["error"] == "not_in_review"  # 이미 승인한 작업
        assert e.video.dry_calls() == 0 and e.video.real_runs == []
        assert e.manager.wait_idle()


@pytest.mark.parametrize("missing", ["ANTHROPIC_API_KEY", "ELEVENLABS_API_KEY", "ELEVENLABS_DEFAULT_VOICE_ID"])
@pytest.mark.parametrize("flow", FLOWS)
def test_missing_keys_or_voice_is_not_configured_with_zero_calls(tmp_path, monkeypatch, missing, flow):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        job_id, start, fake = new_job(c, e, flow)
        monkeypatch.delenv(missing)
        for r in (estimate(c, job_id), real_approve(c, job_id, "0" * 64)):
            assert r.status_code == 503 and r.json()["error"] == "real_not_configured"
        assert fake.dry_calls() == 0 and fake.real_runs == [] and not (tmp_path / "real").exists()
        assert c.get(f"/api/jobs/{job_id}").json()["state"] == start
        assert e.manager.wait_idle()


# ---------------------------------------------------------------- 진짜 음성 영상은 수정이 거절된다 (기존 동작)

@pytest.mark.parametrize("flow", FLOWS)
def test_real_result_is_not_editable(tmp_path, flow):
    """WEB_REAL_AUTO 가 꺼진 서버(이 파일의 기본 설정)는 진짜 음성 결과를 고칠 수 없다 (켜진 서버는 test_api_scene_edit_real.py)."""
    e = build(tmp_path)
    with TestClient(e.app) as c:
        source, _, _ = new_job(c, e, flow)
        ap = real_approve(c, source, estimate(c, source).json()["estimate_hash"])
        assert ap.status_code == 202
        job_id = ap.json()["job_id"]  # doc: 같은 작업, deck: 새 real 작업
        assert (job_id == source) is (flow == "doc")
        wait_done(c, job_id)
        assert c.get(f"/api/jobs/{job_id}/scenes").json()["editable"] is True  # 이 가짜 실행은 mock 음성으로 끝났다
        result = e.root / job_id / ("video/video_result.json" if flow == "doc" else "deck_result.json")
        data = read(result)
        data["models"]["tts"] = "real"  # 진짜 음성으로 만든 결과의 표시
        result.write_text(json.dumps(data), encoding="utf-8")
        body = c.get(f"/api/jobs/{job_id}/scenes").json()
        assert body["editable"] is False and body["reason"] == "real_edit_not_supported"
        r = c.post(f"/api/jobs/{job_id}/scenes/1/edit", json={"script": "x"})
        assert r.status_code == 409 and r.json()["error"] == "real_edit_not_supported"
        assert e.manager.wait_idle()


# ---------------------------------------------------------------- 키, 토큰, 보이스 ID 는 어디에도 없다

@pytest.mark.parametrize("flow", FLOWS)
def test_secrets_never_reach_responses_logs_or_files(tmp_path, caplog, flow):
    caplog.set_level(logging.DEBUG)
    e = build(tmp_path, real_daily_chars=10)
    seen: list[str] = []
    with TestClient(e.app) as c:
        job_id, _, _ = new_job(c, e, flow)
        low = estimate(c, job_id)  # 상한 초과 응답
        seen += [low.text, json.dumps(dict(low.headers))]
        e.settings.real_daily_chars = 6000
        q = estimate(c, job_id)
        seen += [q.text]
        ap = real_approve(c, job_id, q.json()["estimate_hash"])
        for r in (estimate(c, job_id, {}), estimate(c, job_id, {"X-Admin-Token": "wrong"}), real_approve(c, job_id, "0" * 64), ap):
            seen += [r.text, json.dumps(dict(r.headers))]
        run_id = ap.json()["job_id"]  # deck 은 새 real 작업
        done = wait_state(c, run_id, {"done", "failed"})
        seen += [json.dumps(done)] + strings(c.get("/api/jobs").json()) + strings(c.get("/api/config").json())
        seen += [c.get(f"/api/jobs/{run_id}/scenes").text, c.get(f"/api/jobs/{job_id}").text]
        assert e.manager.wait_idle()
    seen += [caplog.text, *[r.getMessage() for r in caplog.records]]
    for path in (tmp_path).rglob("*"):
        if path.is_file() and path.suffix in (".json", ".md", ".txt", ".srt", ".vtt") and "assets" not in path.parts:
            seen.append(path.read_text(encoding="utf-8", errors="ignore"))
    blob = "\n".join(seen)
    for secret in SECRETS:
        assert secret not in blob, secret[:6]
    assert "sk-ant" not in blob and "el-SECRET" not in blob and str(tmp_path) not in "\n".join(strings(q.json()))

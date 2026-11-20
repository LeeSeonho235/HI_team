"""웹 진짜 실행의 흐름 A (끝난 mock PPT 작업 → 새 real 작업). 가짜 run_fn(진짜 dry-run + mock 으로 끝까지)과 가짜 렌더러만 쓴다.
진짜 Claude·ElevenLabs 호출 없음: 네트워크 함수는 부르면 실패하게 막아 두었다. 공통 안전 조건은 test_api_real.py 에서 flow 로 같이 고정한다."""

import json
import tempfile
import threading
import time

import pytest
from fastapi.testclient import TestClient
from test_api import GOOD, FakeRender, upload, wait_state, zip_with
from test_api_real import HDR, TOKEN, VOICE, build, estimate, no_network, read, real_approve, tree, wait_done  # noqa: F401

from api.uploads import ERROR_MESSAGES
from pipeline import import_ as imp
from pipeline.deck_to_video import COPYRIGHT_NOTICE as PPT_NOTICE
from pipeline.outline_to_video import COPYRIGHT_NOTICE as DOC_NOTICE
from pipeline.deck_to_video import run_deck_to_video  # noqa: F401
from media.slide_render import SlideRenderResult

pytestmark = pytest.mark.skipif(not GOOD.exists(), reason="samples/ missing")


def done_deck(c, e):
    job_id = upload(c).json()["job_id"]
    assert wait_done(c, job_id)["state"] == "done"
    assert e.manager.wait_idle()
    return job_id


def approve_real(c, source):
    q = estimate(c, source)
    assert q.status_code == 200, q.text
    r = real_approve(c, source, q.json()["estimate_hash"])
    assert r.status_code == 202, r.text
    return q.json(), r.json()


def meta(e, job_id):
    return read(e.root / job_id / "job.json")


# ---------------------------------------------------------------- 예상: 호출 0회, 작업 폴더에 안 쓴다, 임시 폴더만

def test_deck_estimate_is_free_read_only_and_shaped(tmp_path, monkeypatch):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    e = build(tmp_path)
    with TestClient(e.app) as c:
        src = done_deck(c, e)
        before, ids = tree(e.root / src), sorted(e.manager.store.all_ids())
        r = estimate(c, src)
        assert r.status_code == 200, r.text
        body = r.json()
        assert set(body) == {"job_id", "estimate_hash", "estimate", "copyright_notice", "busy"} and body["job_id"] == src
        assert body["copyright_notice"] == PPT_NOTICE and body["copyright_notice"] != DOC_NOTICE and "PPT 내용" in PPT_NOTICE
        est = body["estimate"]
        assert set(est) == {"scenes", "claude", "tts", "limits", "daily"}
        assert est["claude"]["min_calls"] == est["scenes"] + 1  # 흐름 A 는 장면 구성 호출이 없고, 설명형 아이콘 고르기 +1 (흐름 B 는 장면 구성 +1)
        assert est["claude"]["max_calls"] == 2 * est["scenes"] + 1
        assert est["limits"] == {"max_scenes": 12, "max_chars": 2500} and est["tts"]["chars"] > 0
        assert est["tts"]["chars_reserved"] >= est["tts"]["chars"] and est["daily"]["remaining_after"] == 6000 - est["tts"]["chars_reserved"]
        assert tree(e.root / src) == before and sorted(e.manager.store.all_ids()) == ids  # 작업 폴더도 새 작업도 없다
        assert list(scratch.iterdir()) == [] and not (tmp_path / "real").exists()  # 임시 폴더는 지워졌고 카운터에도 안 썼다
        dry = [k for k in e.deck.calls if k.get("dry_run")]
        assert dry and e.deck.real_runs == []
        assert all(k["style"] == "explainer" and k["subtitles"] == "burn" and k["yes"] is False for k in dry)
        assert dry[-1]["llm_mode"] == "real" and dry[-1]["tts_mode"] == "real" and "llm" not in dry[-1] and "tts" not in dry[-1]
        assert estimate(c, src).json()["estimate_hash"] == body["estimate_hash"]  # 같은 입력이면 같은 해시


def test_slide_pictures_are_made_only_in_the_temp_folder_during_estimate(tmp_path, monkeypatch):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    e = build(tmp_path)
    with TestClient(e.app) as c:
        src = done_deck(c, e)
        monkeypatch.setattr(tempfile, "tempdir", str(scratch))
        monkeypatch.setenv("SLIDE_IMAGES", "1")
        outs = []

        def spy(pptx, out_dir, slides, count):  # LibreOffice 자리: 어디에 그리려 했는지만 기록
            outs.append(out_dir)
            return SlideRenderResult()

        monkeypatch.setattr(imp, "render_slide_pngs", spy)
        monkeypatch.setattr(imp, "slide_image_candidates", lambda data: [1])
        before = tree(e.root / src)
        assert estimate(c, src).status_code == 200
        assert len(outs) == 1 and scratch in outs[0].parents and e.root not in outs[0].parents
        assert tree(e.root / src) == before and list(scratch.iterdir()) == []


# ---------------------------------------------------------------- 해시: 원본 sha256, SLIDE_IMAGES, 같은 원본 확인

def test_hash_binds_the_pptx_bytes_and_the_slide_images_setting(tmp_path, monkeypatch):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        src = done_deck(c, e)
        h1 = estimate(c, src).json()["estimate_hash"]
        monkeypatch.setenv("SLIDE_IMAGES", "1")
        h2 = estimate(c, src).json()["estimate_hash"]  # 같은 원본, 다른 설정 (그림 후보가 없어 숫자는 같아도 해시는 다르다)
        assert h2 != h1
        r = real_approve(c, src, h1)
        assert r.status_code == 409 and r.json()["error"] == "estimate_changed"
        monkeypatch.setenv("SLIDE_IMAGES", "0")
        assert estimate(c, src).json()["estimate_hash"] == h1
        (e.root / src / "input.pptx").write_bytes(zip_with({"docProps/extra.txt": b"x"}))  # 다른 원본 (예상 숫자는 같다)
        h3 = estimate(c, src).json()["estimate_hash"]
        assert h3 != h1
        r = real_approve(c, src, h1)
        assert r.status_code == 409 and r.json()["error"] == "estimate_changed"
        assert e.deck.real_runs == [] and e.usage.used() == 0 and e.manager.wait_idle()


# ---------------------------------------------------------------- 승인: 새 real 작업, 인자, 표시, 카운터

def test_real_approve_makes_a_new_real_job_with_the_confirm_path(tmp_path):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        src = done_deck(c, e)
        src_before = meta(e, src)
        q, ap = approve_real(c, src)
        new = ap["job_id"]
        assert new != src and ap == {"job_id": new, "state": "running", "mode": "real", "source_job_id": src}
        done = wait_done(c, new)
        assert done["state"] == "done" and done["mode"] == "real" and done["flow"] == "deck" and done["name"] == src_before["display_name"] + " (2)"  # 원본과 구별되게 번호
        rows = {j["job_id"]: j for j in c.get("/api/jobs").json()["jobs"]}
        assert rows[new]["mode"] == "real" and rows[new]["flow"] == "deck" and rows[src]["mode"] == "mock"
        assert c.get(f"/api/jobs/{src}").json()["mode"] == "mock"  # 원본은 그대로 mock 결과
        assert (e.root / new / "input.pptx").read_bytes() == (e.root / src / "input.pptx").read_bytes()
        assert meta(e, src) == {**src_before, "real_job": new}
        res = q["estimate"]["tts"]["chars_reserved"]
        assert meta(e, new)["mode"] == "real" and meta(e, new)["real"] == {"reserved_chars": res, "hash8": q["estimate_hash"][:8], "source": src}
        assert read(tmp_path / "real" / f"usage-{e.usage.day()}.json")["jobs"] == {new: res}
        assert e.manager.wait_idle()
    [kw] = e.deck.real_runs
    assert kw["llm_mode"] == "real" and kw["tts_mode"] == "real" and kw["voice"] == VOICE
    assert kw["yes"] is False and callable(kw["confirm"]) and kw["dry_run"] is False
    assert kw["allow_length_warning"] is True  # 서버가 고정 (요청에서 받지 않는다)
    assert kw["max_scenes"] == 12 and kw["max_chars"] == 2500 and kw["style"] == "explainer" and kw["subtitles"] == "burn"
    assert "llm" not in kw and "tts" not in kw
    [confirmed] = e.deck.confirmed  # 파이프라인의 확인 단계가 불렸고 사람이 본 숫자와 같았다
    assert confirmed["scenes"] == q["estimate"]["scenes"] and confirmed["tts"]["estimated_chars"] == q["estimate"]["tts"]["chars"]
    assert confirmed["llm"]["min_calls"] == q["estimate"]["claude"]["min_calls"]


def test_daily_counter_accumulates_across_sources(tmp_path):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        a, b = done_deck(c, e), done_deck(c, e)
        q, ap = approve_real(c, a)
        assert wait_done(c, ap["job_id"])["state"] == "done"
        q2 = estimate(c, b).json()
        assert q2["estimate"]["daily"]["used"] == q["estimate"]["tts"]["chars_reserved"]
        assert e.manager.wait_idle()


# ---------------------------------------------------------------- 같은 원본에서 real 은 한 번만 (하루 누적에 기대지 않는다)

def test_second_real_from_the_same_source_is_refused_even_with_plenty_of_daily_budget(tmp_path):
    e = build(tmp_path, real_daily_chars=10**9)
    with TestClient(e.app) as c:
        src = done_deck(c, e)
        q, ap = approve_real(c, src)
        assert wait_done(c, ap["job_id"])["state"] == "done" and e.manager.wait_idle()
        used, ids, runs = e.usage.used(), sorted(e.manager.store.all_ids()), len(e.deck.real_runs)
        for r in (estimate(c, src), real_approve(c, src, q["estimate_hash"])):
            assert r.status_code == 409 and r.json()["error"] == "real_source_invalid" and r.json()["reason"] == "already_real"
            assert set(r.json()) == {"error", "message", "reason"}
        assert e.usage.used() == used and sorted(e.manager.store.all_ids()) == ids and len(e.deck.real_runs) == runs


def test_refunded_failure_reopens_the_source_but_a_failure_after_tts_does_not(tmp_path):
    e = build(tmp_path, fail="before", real_daily_chars=10**9)
    with TestClient(e.app) as c:
        src = done_deck(c, e)
        _, ap = approve_real(c, src)
        assert wait_state(c, ap["job_id"], {"failed"})["state"] == "failed" and e.manager.wait_idle()
        assert e.usage.used() == 0 and "real_job" not in meta(e, src)  # 환불했고 원본이 다시 열렸다
        e.deck.fail = None
        _, ap2 = approve_real(c, src)  # 환불된 뒤의 두 번째 real
        assert ap2["job_id"] != ap["job_id"] and wait_done(c, ap2["job_id"])["state"] == "done" and e.manager.wait_idle()
        assert meta(e, src)["real_job"] == ap2["job_id"]
    e2 = build(tmp_path / "b", fail="after_tts", real_daily_chars=10**9)
    with TestClient(e2.app) as c:
        src = done_deck(c, e2)
        q, ap = approve_real(c, src)
        assert wait_state(c, ap["job_id"], {"failed"})["state"] == "failed" and e2.manager.wait_idle()
        assert e2.usage.used() == q["estimate"]["tts"]["chars_reserved"]  # 음성에 들어간 뒤 실패: 환불하지 않는다
        assert meta(e2, src)["real_job"] == ap["job_id"]
        r = estimate(c, src)
        assert r.status_code == 409 and r.json()["reason"] == "already_real"


def test_confirm_drift_stops_before_the_script_stage_and_refunds(tmp_path):
    e = build(tmp_path, drift=True)  # 실행 직전 진짜 파이프라인이 다시 계산한 예상이 승인한 숫자와 다르다
    with TestClient(e.app) as c:
        src = done_deck(c, e)
        _, ap = approve_real(c, src)
        failed = wait_state(c, ap["job_id"], {"failed", "done"})
        assert failed["state"] == "failed" and failed["stages"]["script"]["error"] == "user_aborted"  # 흐름 A 는 script 단계에 기록한다
        assert failed["stages"]["lecture"]["state"] == "pending" and e.manager.wait_idle()
        assert e.usage.used() == 0 and "real_job" not in meta(e, src)


def test_failed_start_rolls_back_the_new_job_the_reservation_and_the_mark(tmp_path, monkeypatch):
    e = build(tmp_path)
    with TestClient(e.app) as c:
        src = done_deck(c, e)
        h = estimate(c, src).json()["estimate_hash"]
        before, ids = (e.root / src / "job.json").read_bytes(), sorted(e.manager.store.all_ids())

        def no_slot(*a, **k):
            from api.uploads import ApiError

            raise ApiError("busy")

        with monkeypatch.context() as m:
            m.setattr(e.manager, "start", no_slot)  # 확인과 시작 사이에 슬롯이 찼다
            r = real_approve(c, src, h)
        assert r.status_code == 429 and r.json()["error"] == "busy"
        assert (e.root / src / "job.json").read_bytes() == before and sorted(e.manager.store.all_ids()) == ids
        assert e.usage.used() == 0 and e.deck.real_runs == []
        assert real_approve(c, src, estimate(c, src).json()["estimate_hash"]).status_code == 202
        assert e.manager.wait_idle()


# ---------------------------------------------------------------- 원본 자격: 끝난 mock 업로드만

def test_only_a_finished_mock_upload_can_be_a_source(tmp_path):
    gate = threading.Event()
    render = FakeRender(gate=gate)
    e = build(tmp_path, render=render)
    with TestClient(e.app) as c:
        running = upload(c).json()["job_id"]  # 렌더에서 기다리는 중
        wait_state(c, running, {"running"})
        for r in (estimate(c, running), real_approve(c, running, "0" * 64)):  # 아직 만드는 중
            assert r.status_code == 409 and r.json()["error"] == "real_source_invalid" and r.json()["reason"] == "not_done"
        assert e.deck.dry_calls() == 0 and e.deck.real_runs == []
        refused = {}
        gate.set()
        assert wait_done(c, running)["state"] == "done" and e.manager.wait_idle()
        _, ap = approve_real(c, running)
        assert wait_done(c, ap["job_id"])["state"] == "done" and e.manager.wait_idle()
        refused["real_made"] = (ap["job_id"], "real_made")
        refused["already_real"] = (running, "already_real")
        ex = done_deck(c, e)  # 관리자가 등록한 예시처럼 표시
        (e.root / ex / "job.json").write_text(json.dumps({**meta(e, ex), "kind": "example"}), encoding="utf-8")
        refused["example"] = (ex, "example")
        gone = done_deck(c, e)
        (e.root / gone / "input.pptx").unlink()
        refused["input_missing"] = (gone, "input_missing")
        render.fail = True
        bad = upload(c).json()["job_id"]
        assert wait_state(c, bad, {"failed"})["state"] == "failed" and e.manager.wait_idle()
        refused["failed"] = (bad, "not_done")
        runs, calls, used = len(e.deck.real_runs), len(e.deck.calls), e.usage.used()
        for name, (jid, reason) in refused.items():
            for r in (estimate(c, jid), real_approve(c, jid, "0" * 64)):
                assert r.status_code == 409 and r.json()["error"] == "real_source_invalid" and r.json()["reason"] == reason, name
        assert len(e.deck.real_runs) == runs and len(e.deck.calls) == calls and e.usage.used() == used  # 호출 0회, 카운터 그대로


def test_new_error_codes_have_messages():
    assert "real_source_invalid" in ERROR_MESSAGES and "estimate_timeout" in ERROR_MESSAGES


# ---------------------------------------------------------------- 상한은 예상 단계에서 (호출 0회)

@pytest.mark.parametrize(
    ("kw", "code"),
    [({"real_max_scenes": 1}, "max_scenes_exceeded"), ({"real_max_chars": 1}, "max_chars_exceeded"), ({"real_daily_chars": 1}, "daily_chars_exceeded")],
)
def test_limits_stop_at_estimate_before_any_call(tmp_path, kw, code):
    e = build(tmp_path, **kw)
    with TestClient(e.app) as c:
        src = done_deck(c, e)
        ids = sorted(e.manager.store.all_ids())
        r = estimate(c, src)
        assert r.status_code == 400 and r.json()["error"] == "estimate_exceeded" and code in r.json()["exceeded"]
        assert r.json()["estimate"]["scenes"] >= 1
        assert real_approve(c, src, "0" * 64).status_code == 400
        assert e.deck.real_runs == [] and not (tmp_path / "real").exists() and sorted(e.manager.store.all_ids()) == ids


# ---------------------------------------------------------------- 예상 시간 제한

def test_estimate_timeout_ends_with_zero_calls_cleans_the_temp_folder_and_frees_the_slot(tmp_path, monkeypatch):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    e = build(tmp_path, real_estimate_timeout_sec=0.3)
    with TestClient(e.app) as c:
        src = done_deck(c, e)
        monkeypatch.setattr(tempfile, "tempdir", str(scratch))
        before = tree(e.root / src)
        e.deck.dry_gate = gate = threading.Event()  # 예상 계산이 끝나지 않는다 (LibreOffice 가 멈춘 것처럼)
        try:
            t0 = time.monotonic()
            r = estimate(c, src)
            assert r.status_code == 504 and r.json()["error"] == "estimate_timeout" and time.monotonic() - t0 < 10
            assert real_approve(c, src, "0" * 64).status_code == 429  # 일꾼이 아직 돌아 새 예상을 받지 않는다 (busy)
            assert e.deck.real_runs == [] and not (tmp_path / "real").exists() and tree(e.root / src) == before
        finally:
            gate.set()
        for _ in range(500):  # 일꾼이 끝나면 임시 폴더를 지운다
            if not list(scratch.iterdir()):
                break
            time.sleep(0.01)
        assert list(scratch.iterdir()) == []
        e.deck.dry_gate = None
        monkeypatch.setattr(e.settings, "real_estimate_timeout_sec", 30.0)
        assert estimate(c, src).status_code == 200  # 슬롯이 돌아왔다
        assert tree(e.root / src) == before and e.deck.real_runs == []


# ---------------------------------------------------------------- 진짜 실행의 style 은 서버 상수 explainer

def test_real_style_is_server_constant_explainer_in_hash_and_never_from_request(tmp_path, monkeypatch):
    from api import deck_real, jobs

    assert deck_real.STYLE == "explainer" and deck_real.STYLE == jobs.MOCK_STYLE  # 웹 mock 과 같은 서버 상수
    e = build(tmp_path)
    with TestClient(e.app) as c:
        src = done_deck(c, e)
        pptx = e.root / src / "input.pptx"
        h = estimate(c, src).json()["estimate_hash"]
        digest = deck_real.deck_digest(pptx)
        with monkeypatch.context() as m:  # 해시 입력에 style 이 들어 있다: 바뀌면 지문도, 예상 해시(승인 해시)도 달라진다
            m.setattr(deck_real, "STYLE", "classic")
            assert deck_real.deck_digest(pptx) != digest
            assert estimate(c, src).json()["estimate_hash"] != h
        for body in ({"style": "classic"}, {"style": "explainer"}):  # 요청에서는 style 을 받지 않는다
            r = real_approve(c, src, h, **body)
            assert r.status_code == 400, r.text
        assert e.deck.real_runs == []
        assert real_approve(c, src, h).status_code == 202
        assert e.manager.wait_idle()
    [kw] = e.deck.real_runs
    assert kw["style"] == "explainer"

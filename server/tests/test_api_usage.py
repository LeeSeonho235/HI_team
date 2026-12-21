"""사용량·비용 대시보드와 달 예산 (api/usage_report.py). 비용 로그는 임시 파일, 실제 API 호출 없음."""

import json
from datetime import datetime

from fastapi.testclient import TestClient
from test_api import make
from test_auth import ADMIN, ALICE, Env

from api import real_run, usage_report
from api.uploads import ApiError

NOW = datetime(2026, 12, 21, 15, 0, tzinfo=usage_report.KST)


def write_log(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n", encoding="utf-8")


ROWS = [
    {"ts": "2026-12-01T00:10:00+00:00", "provider": "elevenlabs", "chars": 1000, "cached": False, "status": 200, "cost_usd_estimate": 0.08},
    {"ts": "2026-12-01T01:00:00+00:00", "provider": "elevenlabs", "chars": 500, "cached": True, "status": 200, "cost_usd_estimate": 0.0},
    {"ts": "2026-12-02T03:00:00+00:00", "provider": "anthropic", "model": "m", "input_tokens": 1000, "output_tokens": 200, "cached": False,
     "status": 200, "cost_usd_estimate": 0.02},
    {"ts": "2026-12-02T04:00:00+00:00", "provider": "openrouter", "model": "m", "input_tokens": 10, "output_tokens": 5, "cached": False,
     "status": 500, "cost_usd_estimate": None},
    {"ts": "2026-11-30T16:00:00+00:00", "provider": "anthropic", "input_tokens": 1, "output_tokens": 1, "cached": False, "status": 200,
     "cost_usd_estimate": 1.0},  # 서울 시간으로 12/1 01시: 12월에 센다
    {"ts": "2026-11-30T14:00:00+00:00", "provider": "anthropic", "input_tokens": 1, "output_tokens": 1, "cached": False, "status": 200,
     "cost_usd_estimate": 5.0},  # 서울 시간으로 11/30: 12월이 아니다
]


def test_collect_groups_by_seoul_day_and_skips_cache_and_bad_lines(tmp_path):
    log = tmp_path / "cost.jsonl"
    write_log(log, ROWS)
    d = usage_report.collect(log, "2026-12")
    assert d["usd"] == 1.1
    el, an, op = d["providers"]["elevenlabs"], d["providers"]["anthropic"], d["providers"]["openrouter"]
    assert (el["calls"], el["cached"], el["chars"], el["usd"]) == (2, 1, 1000, 0.08)
    assert (an["calls"], an["input_tokens"], an["usd"]) == (2, 1001, 1.02)
    assert (op["calls"], op["failed"], op["usd"]) == (1, 1, 0.0)
    assert d["days"] == {"2026-12-01": 1.08, "2026-12-02": 0.02}
    assert usage_report.collect(log, "2026-12", tts_usd_per_char=0.0002)["providers"]["elevenlabs"]["usd"] == 0.2  # 글자 x 단가로 다시 센다
    assert usage_report.collect(tmp_path / "none.jsonl", "2026-12")["usd"] == 0


def test_user_chars_sums_month_counter_files(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "usage-2026-12-01.json").write_text(json.dumps({"jobs": {"a": 100, "b": 50}, "owners": {"a": ALICE, "b": ADMIN}}))
    (real / "usage-2026-12-02.json").write_text(json.dumps({"jobs": {"c": 300}, "owners": {"c": ALICE}}))
    (real / "usage-2026-11-30.json").write_text(json.dumps({"jobs": {"d": 999}, "owners": {"d": ADMIN}}))
    (real / "usage-2026-12-03.json").write_text("broken")
    assert usage_report.user_chars(real, "2026-12") == [{"user": ALICE, "chars": 400}, {"user": ADMIN, "chars": 50}]


def test_usage_endpoint_and_month_query(tmp_path):
    log = tmp_path / "cost.jsonl"
    write_log(log, ROWS)
    app, _, _ = make(tmp_path, cost_log_path=log, real_storage_dir=tmp_path / "real", usage_monthly_budget_krw=2000, usage_krw_per_usd=1000)
    with TestClient(app) as c:
        body = c.get("/api/usage?month=2026-12").json()
        assert body["total"] == {"usd": 1.1, "krw": 1100, "videos": 0} and body["estimated"] is True
        assert body["budget"]["krw"] == 2000 and body["budget"]["ratio"] == 0.55
        assert body["providers"]["elevenlabs"]["krw"] == 80
        assert [d["day"] for d in body["days"]] == ["2026-12-01", "2026-12-02"]
        for bad in ("month=2026-13", "month=26-12", "x=1", "month=2026-12&x=1"):
            assert c.get(f"/api/usage?{bad}").json()["error"] == "bad_request"


def add_job(jobs, n, *, created, mode="real", state="done", kind=None):
    d = jobs / f"{n:032x}"
    d.mkdir(parents=True)
    meta = {"created_at": created, "mode": mode, **({"kind": kind} if kind else {})}
    (d / "job.json").write_text(json.dumps(meta))
    (d / "status.json").write_text(json.dumps({"state": state, "stages": {}}))


def test_video_counts_only_finished_real_jobs_by_seoul_day(tmp_path):
    from api.jobs import JobStore

    jobs = tmp_path / "jobs"
    add_job(jobs, 1, created="2026-12-04T01:00:00+00:00")
    add_job(jobs, 2, created="2026-12-04T05:00:00+00:00")
    add_job(jobs, 3, created="2026-12-04T16:00:00+00:00")  # 서울 12/5 01시
    add_job(jobs, 4, created="2026-11-30T16:00:00+00:00")  # 서울 12/1
    add_job(jobs, 5, created="2026-12-04T01:00:00+00:00", mode="mock")  # 가짜 실행: 세지 않는다
    add_job(jobs, 6, created="2026-12-04T01:00:00+00:00", state="failed")  # 실패
    add_job(jobs, 7, created="2026-12-04T01:00:00+00:00", state="running")  # 진행 중
    add_job(jobs, 8, created="2026-12-04T01:00:00+00:00", kind="example")  # 예시
    add_job(jobs, 9, created="2026-11-29T01:00:00+00:00")  # 다른 달
    add_job(jobs, 10, created="broken")
    (jobs / "not-a-job").mkdir()
    store = JobStore(jobs)
    assert usage_report.video_counts(store, "2026-12") == {"2026-12-01": 1, "2026-12-04": 2, "2026-12-05": 1}
    assert usage_report.video_counts(store, "2026-11") == {"2026-11-29": 1}
    assert usage_report.video_counts(JobStore(tmp_path / "none"), "2026-12") == {}


def test_usage_endpoint_reports_videos_per_day(tmp_path):
    log = tmp_path / "cost.jsonl"
    write_log(log, ROWS)
    add_job(tmp_path / "jobs", 1, created="2026-12-02T03:00:00+00:00")
    add_job(tmp_path / "jobs", 2, created="2026-12-03T03:00:00+00:00")  # 비용 기록이 없는 날도 영상이 있으면 줄이 생긴다
    app, _, _ = make(tmp_path, cost_log_path=log, real_storage_dir=tmp_path / "real", usage_krw_per_usd=1000)
    with TestClient(app) as c:
        body = c.get("/api/usage?month=2026-12").json()
        assert body["total"]["videos"] == 2
        assert body["days"] == [{"day": "2026-12-01", "krw": 1080, "videos": 0}, {"day": "2026-12-02", "krw": 20, "videos": 1},
                                {"day": "2026-12-03", "krw": 0, "videos": 1}]


def test_usage_needs_admin_when_login_is_on(tmp_path):
    e = Env(tmp_path, cost_log_path=tmp_path / "cost.jsonl")
    with e.client(ALICE) as c:
        assert c.get("/api/usage").json()["error"] == "forbidden"
    with e.client(ADMIN) as c:
        assert c.get("/api/usage").status_code == 200
    with e.client() as c:
        assert c.get("/api/usage").json()["error"] == "login_required"


class S:
    def __init__(self, log, budget, rate=1000.0):
        self.cost_log_path, self.usage_monthly_budget_krw, self.usage_krw_per_usd, self.usage_tts_usd_per_char = log, budget, rate, 0.0

    def resolved_cost_log(self):
        return self.cost_log_path


def test_over_budget(tmp_path):
    log = tmp_path / "cost.jsonl"
    write_log(log, ROWS)
    assert usage_report.over_budget(S(log, 1100), NOW) is True  # 1.1달러 x 1000원 = 1100원
    assert usage_report.over_budget(S(log, 1101), NOW) is False
    assert usage_report.over_budget(S(log, 0), NOW) is False  # 예산 없음
    assert usage_report.over_budget(S(log, 1100), datetime(2027, 1, 2, tzinfo=usage_report.KST)) is False  # 달이 바뀌면 0부터


def test_quote_is_refused_when_month_budget_is_used(tmp_path):
    from api.settings import ApiSettings

    log = tmp_path / "cost.jsonl"
    write_log(log, ROWS)
    api = ApiSettings(_env_file=None, cost_log_path=log, usage_monthly_budget_krw=1000, usage_krw_per_usd=1000, real_daily_chars=0)
    usage = real_run.Usage(tmp_path / "real", clock=lambda: NOW)
    est = {"scenes": 1, "llm": {"model": "m", "min_calls": 1, "max_calls": 1}, "tts": {"estimated_chars": 10}}
    try:
        real_run.make_quote(api, real_run.DeckSettings(), "v", flow="deck", job_id="j", digest="d", est=est, usage=usage, busy=False, notice="")
        raise AssertionError("should refuse")
    except ApiError as e:
        assert e.code == "estimate_exceeded" and usage_report.EXCEEDED in e.extra["exceeded"]

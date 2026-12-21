"""사용량·비용 대시보드와 달 예산 (api/usage_report.py). 비용 로그는 임시 파일, 실제 API 호출 없음."""

import json
from datetime import datetime

import pytest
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
        self.real_storage_dir = log.parent / "real"
        self.cost_log_path, self.usage_monthly_budget_krw, self.usage_krw_per_usd, self.usage_tts_usd_per_char = log, budget, rate, 0.0

    def resolved_cost_log(self):
        return self.cost_log_path

    def resolved_real_dir(self):
        return self.real_storage_dir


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
    api = ApiSettings(_env_file=None, cost_log_path=log, real_storage_dir=tmp_path / "real", usage_monthly_budget_krw=1000,
                      usage_krw_per_usd=1000, real_daily_chars=0)  # fmt: skip
    usage = real_run.Usage(tmp_path / "real", clock=lambda: NOW)
    est = {"scenes": 1, "llm": {"model": "m", "min_calls": 1, "max_calls": 1}, "tts": {"estimated_chars": 10}}
    try:
        real_run.make_quote(api, real_run.DeckSettings(), "v", flow="deck", job_id="j", digest="d", est=est, usage=usage, busy=False, notice="")
        raise AssertionError("should refuse")
    except ApiError as e:
        assert e.code == "estimate_exceeded" and usage_report.EXCEEDED in e.extra["exceeded"]


# ---------------------------------------------------------------- 웹에서 정한 달 예산 (POST /api/usage/budget)


def budget_app(tmp_path, **kw):
    """이번 달 비용이 늘 1,100원인 서버 (비용 로그의 시각은 오늘)."""
    log = tmp_path / "cost.jsonl"
    write_log(log, [{"ts": datetime.now(usage_report.KST).isoformat(), "provider": "anthropic", "cached": False, "status": 200, "cost_usd_estimate": 1.1}])
    app, manager, settings = make(tmp_path, cost_log_path=log, real_storage_dir=tmp_path / "real", usage_krw_per_usd=1000, **kw)
    return app, manager, settings


def quote(settings, tmp_path):
    est = {"scenes": 1, "llm": {"model": "m", "min_calls": 1, "max_calls": 1}, "tts": {"estimated_chars": 10}}
    return real_run.make_quote(settings, real_run.DeckSettings(), "v", flow="deck", job_id="j", digest="d", est=est, usage=real_run.Usage(tmp_path / "real"),
                               busy=False, notice="")  # fmt: skip


def test_saved_budget_wins_over_env_without_restart(tmp_path):
    app, _, settings = budget_app(tmp_path, usage_monthly_budget_krw=2000)
    path = tmp_path / "real" / "usage_budget.json"
    with TestClient(app) as c:
        before = c.get("/api/usage").json()["budget"]
        assert (before["krw"], before["source"], before["updated_at"], before["updated_by"]) == (2000, "env", None, None)
        assert not path.exists()  # 보기만 해서는 파일이 생기지 않는다
        r = c.post("/api/usage/budget", json={"krw": 50000})
        assert r.status_code == 200
        saved = json.loads(path.read_text(encoding="utf-8"))
        assert saved["krw"] == 50000 and saved["updated_by"] == "local" and datetime.fromisoformat(saved["updated_at"]).tzinfo
        body = c.get("/api/usage").json()
        assert body == r.json()  # 응답은 GET 과 같은 report
        assert body["budget"] == {"krw": 50000, "ratio": 0.022, "warn_ratio": 0.8, "exceeded": False, "source": "web",
                                  "updated_at": saved["updated_at"], "updated_by": "local"}  # fmt: skip
    assert usage_report.effective_budget(settings) == 50000



def test_saving_budget_keeps_the_video_counts(tmp_path):
    """저장 응답으로 화면을 바로 바꾸므로, 영상 수(편당 비용)도 GET 과 같아야 한다 (빠지면 저장 직후 0편으로 보인다)."""
    today = datetime.now(usage_report.KST).isoformat()
    add_job(tmp_path / "jobs", 1, created=today)
    add_job(tmp_path / "jobs", 2, created=today)
    app, _, _ = budget_app(tmp_path)
    with TestClient(app) as c:
        before = c.get("/api/usage").json()
        saved = c.post("/api/usage/budget", json={"krw": 50000}).json()
    assert before["total"]["videos"] == saved["total"]["videos"] == 2
    assert saved["days"] == before["days"] and saved["days"][0]["videos"] == 2

def test_saved_zero_means_no_limit_even_if_env_has_a_budget(tmp_path):
    app, _, settings = budget_app(tmp_path, usage_monthly_budget_krw=1000)
    now = datetime.now(usage_report.KST)
    assert usage_report.over_budget(settings, now) is True
    with TestClient(app) as c:
        b = c.post("/api/usage/budget", json={"krw": 0}).json()["budget"]
    assert (b["krw"], b["ratio"], b["exceeded"], b["source"]) == (0, None, False, "web")
    assert usage_report.over_budget(settings, now) is False


def test_broken_budget_file_falls_back_to_env(tmp_path):
    _, _, settings = budget_app(tmp_path, usage_monthly_budget_krw=1000)
    (tmp_path / "real").mkdir(exist_ok=True)
    for bad in ("broken", "[]", '{"krw": -1}', '{"krw": true}', '{"krw": "5"}', "{}"):
        (tmp_path / "real" / "usage_budget.json").write_text(bad, encoding="utf-8")
        assert usage_report.budget_state(settings) == {"krw": 1000, "source": "env", "updated_at": None, "updated_by": None}


def test_quote_is_refused_over_the_web_budget(tmp_path):
    from pydantic import SecretStr

    app, _, settings = budget_app(tmp_path, web_admin_token=SecretStr("t"))
    assert quote(settings, tmp_path).hash  # 예산이 없으면 견적이 나온다
    with TestClient(app) as c:
        assert c.post("/api/usage/budget", json={"krw": 1101}).json()["budget"]["exceeded"] is False
        assert quote(settings, tmp_path).hash
        assert c.post("/api/usage/budget", json={"krw": 1100}).json()["budget"]["exceeded"] is True
    with pytest.raises(ApiError) as e:
        quote(settings, tmp_path)
    assert e.value.code == "estimate_exceeded" and usage_report.EXCEEDED in e.value.extra["exceeded"]


@pytest.mark.parametrize("raw", [
    '{"krw": -1}', '{"krw": 1.5}', '{"krw": 5.0}', '{"krw": true}', '{"krw": "abc"}', '{"krw": "50000"}', '{"krw": null}', '{"krw": 1000000001}',
    '{"krw": 1, "x": 1}', '{"budget": 1}', "{}", "[1]", "5", "", "not json",
])  # fmt: skip
def test_bad_budget_body_is_refused_and_nothing_is_saved(tmp_path, raw):
    app, _, _ = budget_app(tmp_path)
    with TestClient(app) as c:
        r = c.post("/api/usage/budget", content=raw, headers={"Content-Type": "application/json"})
        assert r.status_code == 400 and r.json()["error"] == "bad_request"
    assert not (tmp_path / "real" / "usage_budget.json").exists()


def test_budget_request_limits(tmp_path):
    app, manager, _ = budget_app(tmp_path)
    with TestClient(app) as c:
        big = c.post("/api/usage/budget", content='{"krw": 1}' + " " * 1024, headers={"Content-Type": "application/json"})
        assert big.status_code == 413 and big.json()["error"] == "approve_body_too_large"
        assert c.post("/api/usage/budget", data={"krw": "1"}).json()["error"] == "bad_form"
        assert c.post("/api/usage/budget?month=2026-12", json={"krw": 1}).json()["error"] == "unsupported_param"
        assert not (tmp_path / "real" / "usage_budget.json").exists()
        manager.is_busy = lambda: True  # 영상을 만드는 중에도 예산은 바꿀 수 있다
        assert c.post("/api/usage/budget", json={"krw": 1_000_000_000}).json()["budget"]["krw"] == 1_000_000_000


def test_only_admin_can_set_budget_when_login_is_on(tmp_path):
    e = Env(tmp_path, cost_log_path=tmp_path / "cost.jsonl")
    path = tmp_path / "real" / "usage_budget.json"
    with e.client(ALICE) as c:
        r = c.post("/api/usage/budget", json={"krw": 5000})
        assert r.status_code == 403 and r.json()["error"] == "forbidden"
    with e.client() as c:
        r = c.post("/api/usage/budget", json={"krw": 5000})
        assert r.status_code == 401 and r.json()["error"] == "login_required"
    assert not path.exists()
    with e.client(ADMIN) as c:
        b = c.post("/api/usage/budget", json={"krw": 5000}).json()["budget"]
        assert (b["krw"], b["source"], b["updated_by"]) == (5000, "web", ADMIN)

"""사용량·비용 대시보드와 달 예산 상한 (LG CNS 요청: "어느 정도 누적으로 쓰고 있는지, 상한은 어느 정도인지").

- 비용은 tmp/cost_log.jsonl (media/cost_log.py, 외부 호출마다 한 줄) 의 요금표 추정치를 모은다. 글과 키는 그 파일에 없다.
  ElevenLabs 는 USAGE_TTS_USD_PER_CHAR 를 적으면 (캐시가 아닌) 글자 x 그 값으로 다시 센다 (0 이면 로그의 추정치 그대로).
- 날짜는 서울 시간 기준 (하루 카운터 real_run.Usage 와 같다). 원화는 USAGE_KRW_PER_USD 로 바꾼 값 (추정).
- 달 예산 USAGE_MONTHLY_BUDGET_KRW (0 = 없음): 이번 달 추정 비용이 넘으면 진짜 실행 견적(real_run.make_quote)과
  자동 모드 업로드 사전 확인이 estimate_exceeded(monthly_budget_exceeded) 로 거절한다 (호출 0회). 이미 돌고 있는 작업은 멈추지 않는다.
- 사용자별: 하루 카운터 파일(usage-YYYY-MM-DD.json)의 작업별 예약 글자와 소유자를 이번 달만큼 더한다 (로그인이 켜진 날만 소유자가 있다).
- 영상 수: 날짜별로 진짜 실행(mode real)으로 끝까지 만든(done) 작업 수 (job.json 의 created_at, 서울 날짜). 화면은 이 달 비용 ÷ 영상 수를 한 편당 평균으로 보여 준다.
- GET /api/usage?month=YYYY-MM : 로그인이 켜진 서버는 관리자만, 꺼진 서버는 누구나 (예전 화면처럼).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import Request

from api.uploads import ApiError

KST = timezone(timedelta(hours=9))
MONTH_RE = re.compile(r"^(20[0-9]{2})-(0[1-9]|1[0-2])$")
USAGE_FILE_RE = re.compile(r"^usage-([0-9]{4}-[0-9]{2})-([0-9]{2})\.json$")
EXCEEDED = "monthly_budget_exceeded"
PROVIDERS = ("elevenlabs", "anthropic", "openrouter")
TOP_USERS = 20


def month_of(now: datetime) -> str:
    return now.astimezone(KST).strftime("%Y-%m")


def _kst_day(ts: object) -> str | None:
    if not isinstance(ts, str):
        return None
    try:
        t = datetime.fromisoformat(ts)
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t.astimezone(KST).date().isoformat()


def _ok(status: object) -> bool:
    return status in (200, "200", "ok", "cache") or (isinstance(status, int) and 200 <= status < 300)


def _empty() -> dict:
    return {"calls": 0, "cached": 0, "failed": 0, "chars": 0, "input_tokens": 0, "output_tokens": 0, "usd": 0.0}


def collect(log_path: Path, month: str, *, tts_usd_per_char: float = 0.0) -> dict:
    """그 달의 줄만 모은다 → {"providers": {이름: {...}}, "days": {YYYY-MM-DD: usd}, "usd": 합계}. 파일이 없거나 깨진 줄은 건너뛴다."""
    providers: dict[str, dict] = {}
    days: dict[str, float] = {}
    try:
        lines = log_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict):
            continue
        day = _kst_day(e.get("ts"))
        if day is None or not day.startswith(month):
            continue
        name = e.get("provider") if isinstance(e.get("provider"), str) else "other"
        p = providers.setdefault(name if name in PROVIDERS else "other", _empty())
        p["calls"] += 1
        cached = e.get("cached") is True
        if cached:
            p["cached"] += 1
        if not _ok(e.get("status")):
            p["failed"] += 1
        chars = e.get("chars") if isinstance(e.get("chars"), int) and not cached else 0
        p["chars"] += chars
        for k in ("input_tokens", "output_tokens"):
            if isinstance(e.get(k), int):
                p[k] += e[k]
        usd = e.get("cost_usd_estimate") if isinstance(e.get("cost_usd_estimate"), int | float) else 0.0
        if name == "elevenlabs" and tts_usd_per_char > 0:
            usd = chars * tts_usd_per_char if _ok(e.get("status")) else 0.0
        if cached:
            usd = 0.0
        p["usd"] += usd
        days[day] = days.get(day, 0.0) + usd
    for p in providers.values():
        p["usd"] = round(p["usd"], 4)
    return {"providers": providers, "days": {k: round(v, 4) for k, v in sorted(days.items())}, "usd": round(sum(p["usd"] for p in providers.values()), 4)}


def user_chars(real_dir: Path, month: str) -> list[dict]:
    """그 달 하루 카운터 파일들의 사용자별 예약 글자 (많은 순, 상위 TOP_USERS)."""
    totals: dict[str, int] = {}
    try:
        names = sorted(p.name for p in real_dir.iterdir())
    except OSError:
        names = []
    for name in names:
        m = USAGE_FILE_RE.match(name)
        if not m or m.group(1) != month:
            continue
        try:
            data = json.loads((real_dir / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        jobs = data.get("jobs") if isinstance(data.get("jobs"), dict) else {}
        owners = data.get("owners") if isinstance(data.get("owners"), dict) else {}
        for job, chars in jobs.items():
            who = owners.get(job)
            if isinstance(who, str) and isinstance(chars, int) and chars > 0:
                totals[who] = totals.get(who, 0) + chars
    return [{"user": u, "chars": c} for u, c in sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_USERS]]


def video_counts(store, month: str) -> dict[str, int]:  # noqa: ANN001  (store: jobs.JobStore)
    """그 달 날짜별(서울) 영상 수: 진짜 실행(mode real)으로 끝까지 만든(done) 작업만, 만든 날(job.json created_at) 기준.
    가짜(mock) 실행·예시·실패·진행 중인 작업은 세지 않는다. 읽을 수 없는 작업은 건너뛴다."""
    counts: dict[str, int] = {}
    for job_id in store.all_ids():
        d = store.root / job_id
        if store.mode(d) != "real" or store.status(d).get("state") != "done":
            continue
        day = _kst_day(store.meta(d).get("created_at"))
        if day and day.startswith(month + "-"):
            counts[day] = counts.get(day, 0) + 1
    return dict(sorted(counts.items()))


def month_cost_krw(settings, now: datetime) -> float:  # noqa: ANN001  (settings: ApiSettings)
    data = collect(settings.resolved_cost_log(), month_of(now), tts_usd_per_char=settings.usage_tts_usd_per_char)
    return data["usd"] * settings.usage_krw_per_usd


def over_budget(settings, now: datetime) -> bool:  # noqa: ANN001
    """이번 달 추정 비용이 예산에 닿았는지. 예산이 0 이면 늘 False (파일도 읽지 않는다)."""
    budget = settings.usage_monthly_budget_krw
    return budget > 0 and month_cost_krw(settings, now) >= budget


def report(settings, usage, month: str, now: datetime, store=None) -> dict:  # noqa: ANN001  (usage: real_run.Usage, store: jobs.JobStore)
    data = collect(settings.resolved_cost_log(), month, tts_usd_per_char=settings.usage_tts_usd_per_char)
    videos = video_counts(store, month) if store is not None else {}
    rate = settings.usage_krw_per_usd
    krw = round(data["usd"] * rate)
    budget = settings.usage_monthly_budget_krw
    this_month = month == month_of(now)
    today = usage.day()
    return {
        "month": month,
        "current": this_month,
        "krw_per_usd": rate,
        "total": {"usd": data["usd"], "krw": krw, "videos": sum(videos.values())},
        "budget": {"krw": budget, "ratio": round(krw / budget, 4) if budget > 0 else None, "warn_ratio": settings.usage_warn_ratio,
                   "exceeded": bool(this_month and budget > 0 and krw >= budget)},  # fmt: skip
        "providers": {k: {**v, "krw": round(v["usd"] * rate)} for k, v in sorted(data["providers"].items())},
        "days": [{"day": d, "krw": round(data["days"].get(d, 0.0) * rate), "videos": videos.get(d, 0)}
                 for d in sorted(set(data["days"]) | set(videos))],  # fmt: skip
        "today": {"day": today, "chars": usage.used(today), "daily_chars": settings.real_daily_chars,
                  "user_daily_chars": settings.user_daily_chars} if this_month else None,  # fmt: skip
        "users": user_chars(settings.resolved_real_dir(), month),
        "estimated": True,
    }


def parse_month(query: str, now: datetime) -> str:
    """쿼리는 month=YYYY-MM 하나만 (없으면 이번 달). 다른 키·형식은 bad_request."""
    if not query:
        return month_of(now)
    m = re.fullmatch(r"month=([0-9]{4}-[0-9]{2})", query)
    if not m or not MONTH_RE.match(m.group(1)):
        raise ApiError("bad_request")
    return m.group(1)


def check_viewer(principal, gate_on: bool) -> None:  # noqa: ANN001
    if gate_on and (principal is None or not principal.is_admin):
        raise ApiError("forbidden")


def add_routes(app, *, settings, usage, store, who: Callable, gate_on: bool, clock: Callable[[], datetime]) -> None:  # noqa: ANN001
    @app.get("/api/usage")
    def get_usage(request: Request):
        check_viewer(who(request), gate_on)
        now = clock()
        return report(settings, usage, parse_month(request.url.query, now), now, store=store)

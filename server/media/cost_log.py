"""외부 API 호출 비용 로그 (Architecture 13장). tmp/cost_log.jsonl 에 호출마다 한 줄.

텍스트 본문과 API 키는 기록하지 않는다. 비용은 요금표 기반 추정치이며 항상 estimated=true.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

from core.config import REPO_ROOT

DEFAULT_LOG_PATH = REPO_ROOT / "tmp" / "cost_log.jsonl"


def log_call(
    *,
    provider: str,
    chars: int,
    cached: bool,
    status: int | str,
    cost_usd_estimate: float,
    path: Path | None = None,
) -> dict:
    entry = {
        "ts": datetime.now(UTC).isoformat(timespec="seconds"),
        "provider": provider,
        "chars": chars,
        "cached": cached,
        "status": status,
        "cost_usd_estimate": round(cost_usd_estimate, 6),
        "estimated": True,
    }
    target = path or DEFAULT_LOG_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def log_llm_call(
    *,
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    cached: bool,
    status: int | str,
    cost_usd_estimate: float | None,
    price_note: str | None = None,
    error_type: str | None = None,
    request_id: str | None = None,
    path: Path | None = None,
) -> dict:
    """LLM 호출 한 줄. 본문(프롬프트·응답)과 API 키는 기록하지 않는다.

    토큰 수는 응답의 usage 값. 달러는 요금표 기반 추정(estimated=true), 요금표에 없으면 null.
    """
    entry = {
        "ts": datetime.now(UTC).isoformat(timespec="seconds"),
        "provider": provider,
        "model": model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cached": cached,
        "status": status,
        "cost_usd_estimate": None if cost_usd_estimate is None else round(cost_usd_estimate, 6),
        "estimated": True,
    }
    if price_note:
        entry["price_note"] = price_note
    # 실패 진단용 짧은 식별자만. error.message 원문은 기록하지 않는다.
    if error_type:
        entry["error_type"] = error_type
    if request_id:
        entry["request_id"] = request_id
    target = path or DEFAULT_LOG_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry

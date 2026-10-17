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

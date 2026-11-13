"""오래된 작업 수동 정리 (등록한 예시 결과는 대상이 아니다): python -m api.cleanup [--keep N] [--days D] [--apply]  (기본은 목록만 보여 주는 dry-run, 자동 삭제 없음)."""

import argparse
import os
from datetime import UTC, datetime
from pathlib import Path

from api.jobs import KIND_EXAMPLE, JobStore
from api.settings import ApiSettings
from api.uploads import safe_rmtree

DEFAULT_KEEP = 50
DEFAULT_DAYS = 7


def select_stale(store: JobStore, *, keep: int, max_age_days: float, now: float | None = None) -> list[str]:
    """지울 후보 job_id. 최근 keep 개는 남기고, 그보다 오래된 것 중 max_age_days 를 넘긴 것만. 진행 중(pending/running)은 제외."""
    now = now if now is not None else datetime.now(UTC).timestamp()
    rows = []
    for job_id in store.all_ids():
        if store.kind(store.root / job_id) == KIND_EXAMPLE:  # 예시는 순위에도 후보에도 넣지 않는다
            continue
        try:
            rows.append((os.stat(store.root / job_id).st_mtime, job_id))
        except OSError:
            continue
    rows.sort(reverse=True)
    stale = []
    for rank, (mtime, job_id) in enumerate(rows):
        old = (now - mtime) / 86400 > max_age_days
        if rank >= keep and old and store.status(store.root / job_id).get("state") not in ("pending", "running"):
            stale.append(job_id)
    return stale


def cleanup_jobs(jobs_dir: Path, *, keep: int = DEFAULT_KEEP, max_age_days: float = DEFAULT_DAYS, apply: bool = False,
                 now: float | None = None) -> list[str]:  # fmt: skip
    store = JobStore(jobs_dir)
    stale = select_stale(store, keep=keep, max_age_days=max_age_days, now=now)
    if apply:
        for job_id in stale:
            safe_rmtree(store.root / job_id, store.root)
    return stale


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="api.cleanup", description="오래된 작업 폴더 정리 (--apply 가 없으면 지우지 않는다)")
    ap.add_argument("--keep", type=int, default=DEFAULT_KEEP, help=f"최근 N개는 남긴다 (기본 {DEFAULT_KEEP})")
    ap.add_argument("--days", type=float, default=DEFAULT_DAYS, help=f"이 일수보다 오래된 것만 (기본 {DEFAULT_DAYS})")
    ap.add_argument("--apply", action="store_true", help="실제로 지운다")
    args = ap.parse_args(argv)
    jobs_dir = ApiSettings().resolved_jobs_dir()
    stale = cleanup_jobs(jobs_dir, keep=args.keep, max_age_days=args.days, apply=args.apply)
    print(f"{'삭제' if args.apply else '삭제 대상(dry-run)'}: {len(stale)}개 ({jobs_dir})")
    for job_id in stale:
        print(f"  {job_id}")
    limit = ApiSettings().max_stored_jobs
    total = len(JobStore(jobs_dir).all_ids())
    if not stale and limit > 0 and total >= limit * 0.8:  # 지울 것이 없는데 상한에 가깝다: 기준을 줄여 다시 실행하게 안내 (자동 삭제는 하지 않는다)
        print(f"작업이 {total}개로 상한({limit}개)에 가까운데 지울 것이 없어요. --days 를 줄여서(예: --days 1) 다시 실행해 보세요.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""작업의 소유자를 지정한다 (서버에서만. 로그인이 켜진 뒤 소유자 없는 기존 작업은 관리자만 볼 수 있으므로 이 명령으로 지정한다).

  python -m api.assign_owner <작업 id> <이메일 | public>      # public: 로그인한 허용 사용자 누구나 영상을 볼 수 있다 (대본, 목차, PPT 는 여전히 소유자와 관리자만)
  python -m api.assign_owner <작업 id> --clear                # 소유자 지정을 지운다 (관리자만 보는 상태로)

job.json 의 owner 만 바꾼다. 작업 폴더의 다른 파일은 건드리지 않는다. 출력에는 작업 id 앞 8자와 지정한 값만 나온다.
"""

import argparse
import re
import sys

from api.auth import PUBLIC
from api.jobs import JobStore, write_json_atomic
from api.settings import ApiSettings
from api.uploads import JOB_ID_RE, ApiError

EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}$")


def assign(store: JobStore, job_id: str, owner: str | None) -> str:
    """owner: 이메일(소문자로 저장), 'public', None(지움). 바뀐 값을 돌려준다. 작업이 없으면 ApiError(job_not_found)."""
    d = store.job_dir(job_id)
    meta = dict(store.meta(d))
    if owner is None:
        meta.pop("owner", None)
        value = ""
    else:
        value = PUBLIC if owner.strip().lower() == PUBLIC else owner.strip().lower()
        if value != PUBLIC and not EMAIL_RE.match(value):
            raise ValueError("owner 는 이메일이거나 public 이어야 합니다")
        meta["owner"] = value
    write_json_atomic(d / "job.json", meta)
    return value


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="api.assign_owner", description="작업의 소유자(job.json 의 owner)를 지정한다")
    ap.add_argument("job_id", help="작업 id (32자)")
    ap.add_argument("owner", nargs="?", help="이메일 또는 public")
    ap.add_argument("--clear", action="store_true", help="소유자 지정을 지운다")
    a = ap.parse_args(argv)
    if bool(a.owner) == a.clear:
        ap.error("owner 와 --clear 중 하나만 주세요")
    if not JOB_ID_RE.match(a.job_id):
        print("작업 id 형식이 올바르지 않습니다 (소문자 16진수 32자)", file=sys.stderr)
        return 2
    try:
        value = assign(JobStore(ApiSettings().resolved_jobs_dir()), a.job_id, None if a.clear else a.owner)
    except ApiError:
        print("작업을 찾을 수 없습니다", file=sys.stderr)
        return 1
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    print(f"{a.job_id[:8]}: owner {'지움' if not value else value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

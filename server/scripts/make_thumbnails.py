"""이미 만들어진 작업의 둘러보기 썸네일(thumb.jpg)을 한꺼번에 만든다. 기본은 dry-run: 무엇을 만들지 세기만 하고 아무것도 쓰지 않는다.

  cd server && .venv/bin/python scripts/make_thumbnails.py            # 몇 개를 만들지 (dry-run)
  cd server && .venv/bin/python scripts/make_thumbnails.py --apply    # 실제로 만든다 (서버가 켜져 있어도 된다: 작업 폴더에 thumb.jpg 만 더한다)

끝난(done) 작업 중 thumb.jpg 가 없는 것만 대상이다. 작업 하나가 실패해도 나머지는 계속한다. 외부 서비스 호출은 없다 (렌더러의 ffmpeg 만 쓴다).
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api import thumbnail  # noqa: E402
from api.doc_flow import LECTURE_DIR  # noqa: E402
from api.jobs import FLOW_DOC, JobStore  # noqa: E402
from api.settings import ApiSettings  # noqa: E402
from api.uploads import ApiError  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="둘러보기 썸네일 한꺼번에 만들기 (기본 dry-run)")
    ap.add_argument("--apply", action="store_true", help="실제로 만든다 (없으면 dry-run)")
    ap.add_argument("--jobs-dir", type=Path, default=None, help="작업 폴더 (기본: 서버 설정의 JOBS_DIR)")
    args = ap.parse_args(argv)
    root = args.jobs_dir or ApiSettings().resolved_jobs_dir()
    store = JobStore(Path(root))
    todo, have, skipped = [], 0, 0
    for job_id in sorted(store.all_ids()):
        d = store.root / job_id
        if store.status(d).get("state") != "done":
            continue
        if thumbnail.thumb_file(d):
            have += 1
            continue
        try:
            video = store.lecture_file(d, 1, *([LECTURE_DIR] if store.flow(d) == FLOW_DOC else []))
        except ApiError:
            skipped += 1  # 영상 파일이 없다
            continue
        todo.append((job_id, d, video))
    print(f"이미 있음 {have}개, 만들 것 {len(todo)}개, 영상이 없어 건너뜀 {skipped}개" + ("" if args.apply else "  (dry-run: 아무것도 쓰지 않았습니다. 만들려면 --apply)"))
    if not args.apply:
        return 0
    ok = 0
    for job_id, d, video in todo:
        good = thumbnail.make_for_job(d, video)
        ok += good
        print(f"  {job_id[:8]}… {'만듦' if good else '실패 (건너뜀)'}")
    print(f"만든 것 {ok}개, 실패 {len(todo) - ok}개")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

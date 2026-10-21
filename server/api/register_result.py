"""예시 결과 등록 (서버에서만): python -m api.register_result <deck_to_video 의 --out 폴더> --name "표시 이름"

미리 만든 결과(진짜 음성)를 JOBS_DIR 아래에 kind: "example" 작업으로 복사한다. 웹에서는 호출할 수 없다 (라우트 없음).
참조가 아니라 복사하는 이유와 장단점: docs/Architecture.md 11-6. 필요한 파일만 복사한다:
status.json, deck_result.json, 정제한 4_lecture/lectures.json, 강의 mp4. (입력 PPTX, 대본, 씬 폴더는 가져오지 않는다.)
"""

import argparse
import os
import shutil
import unicodedata
import uuid
from pathlib import Path

from api.jobs import KIND_EXAMPLE, LECTURE_FILE_RE, JobStore, now_iso, read_json, write_json_atomic
from api.settings import ApiSettings
from api.uploads import JOB_ID_RE, display_name, safe_rmtree
from pipeline import deck_to_video as d2v

LECTURES_DIR = d2v.STAGE_DIRS["lecture"]


class RegisterError(Exception):
    """사람이 읽는 한 줄 메시지. 절대경로는 넣지 않는다 (폴더 이름만)."""


def _plain_file(path: Path) -> bool:
    return path.is_file() and not path.is_symlink()


def validate_result_dir(src: Path) -> tuple[dict, dict, list[dict]]:
    """결과 폴더 검증. (status, deck_result, lectures[{file, duration_sec}]) 를 돌려준다. 어긋나면 RegisterError."""
    if src.is_symlink() or not src.is_dir():
        raise RegisterError("결과 폴더가 아니거나 심볼릭 링크입니다")
    status_path, result_path = src / "status.json", src / "deck_result.json"
    if not _plain_file(status_path) or not _plain_file(result_path):
        raise RegisterError("status.json 또는 deck_result.json 이 없습니다 (deck_to_video 의 --out 폴더가 맞나요?)")
    status, result = read_json(status_path), read_json(result_path)
    if status is None or result is None:
        raise RegisterError("status.json 또는 deck_result.json 을 읽을 수 없습니다")
    if status.get("state") != "done":
        raise RegisterError(f"status.json 의 state 가 done 이 아닙니다 ({status.get('state')})")
    if result.get("calls", {}).get("tts", {}).get("mode") != "real":
        raise RegisterError("진짜 음성(tts real) 결과만 예시로 등록합니다")  # 라벨이 '진짜 음성'이라 mock 을 섞지 않는다
    lec_dir = src / LECTURES_DIR
    if lec_dir.is_symlink() or not lec_dir.is_dir():
        raise RegisterError(f"{LECTURES_DIR} 폴더가 없습니다")
    listing = read_json(lec_dir / "lectures.json") if _plain_file(lec_dir / "lectures.json") else None
    items = listing.get("lectures") if listing else None
    res_items = result.get("lectures")
    if not isinstance(items, list) or not items or not isinstance(res_items, list) or len(res_items) != len(items):
        raise RegisterError("lectures.json 과 deck_result.json 의 강의 목록이 없거나 개수가 다릅니다")
    out = []
    for i, (item, res_item) in enumerate(zip(items, res_items, strict=True), 1):
        name = item.get("file") if isinstance(item, dict) else None
        if not isinstance(name, str) or not LECTURE_FILE_RE.match(name):
            raise RegisterError(f"{i}번째 강의의 파일 이름이 올바르지 않습니다")
        if not isinstance(res_item, dict) or Path(str(res_item.get("file", ""))).name != name:
            raise RegisterError(f"{i}번째 강의가 deck_result.json 과 다릅니다")
        path = lec_dir / name
        if not _plain_file(path) or path.resolve().parent != lec_dir.resolve():
            raise RegisterError(f"{i}번째 강의 영상 파일이 없거나 폴더 밖/심볼릭 링크입니다")
        with path.open("rb") as f:
            head = f.read(12)
        if path.stat().st_size == 0 or head[4:8] != b"ftyp":
            raise RegisterError(f"{i}번째 강의 영상이 mp4 가 아닙니다")
        out.append({"file": name, "duration_sec": res_item.get("duration_sec")})
    return status, result, out


def find_example(store: JobStore, name: str) -> str | None:
    for job_id in store.all_ids():
        d = store.root / job_id
        if store.kind(d) == KIND_EXAMPLE and store.meta(d).get("display_name") == name:
            return job_id
    return None


def register(src: Path, name: str, jobs_dir: Path) -> tuple[str, int]:
    """결과를 jobs_dir 아래 예시 작업으로 복사한다. (job_id, 복사한 바이트 수). 같은 표시 이름이 이미 있으면 거절."""
    shown = display_name(name)
    if not name.strip() or any(c in name for c in "/\\") or any(unicodedata.category(c)[0] == "C" for c in name):
        raise RegisterError("--name 이 비었거나 경로·제어문자가 들어 있습니다")
    status, result, lectures = validate_result_dir(Path(src))
    store = JobStore(jobs_dir)
    store.root.mkdir(parents=True, exist_ok=True)
    if find_example(store, shown):
        raise RegisterError("같은 표시 이름의 예시가 이미 있습니다 (--remove 로 먼저 지우세요)")
    job_id = uuid.uuid4().hex
    stage = store.root / f".register-{job_id}"  # 점으로 시작해 JOB_ID_RE 에 안 맞으므로 목록·API 에 보이지 않는다
    stage.mkdir(mode=0o700)
    total = 0
    try:
        (stage / LECTURES_DIR).mkdir()
        for lec in lectures:
            shutil.copyfile(Path(src) / LECTURES_DIR / lec["file"], stage / LECTURES_DIR / lec["file"])
            total += (stage / LECTURES_DIR / lec["file"]).stat().st_size
        write_json_atomic(stage / LECTURES_DIR / "lectures.json", {"lectures": lectures})  # 절대경로가 든 원본은 가져오지 않는다
        write_json_atomic(stage / "status.json", status)
        write_json_atomic(stage / "deck_result.json", result)
        write_json_atomic(stage / "job.json", {"display_name": shown, "created_at": now_iso(), "kind": KIND_EXAMPLE})
        os.rename(stage, store.root / job_id)
    except BaseException:
        safe_rmtree(stage, store.root)
        raise
    return job_id, total


def remove(job_id: str, jobs_dir: Path) -> None:
    """예시 작업 하나를 지운다. 일반 업로드 작업은 지우지 않는다."""
    store = JobStore(jobs_dir)
    if not JOB_ID_RE.match(job_id):
        raise RegisterError("job_id 형식이 올바르지 않습니다")
    d = store.root / job_id
    if d.is_symlink() or not d.is_dir():
        raise RegisterError("해당 작업이 없습니다")
    if store.kind(d) != KIND_EXAMPLE:
        raise RegisterError("예시 결과가 아닌 작업은 여기서 지우지 않습니다 (api.cleanup 사용)")
    safe_rmtree(d, store.root)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="api.register_result", description="미리 만든 결과(진짜 음성)를 예시로 등록 (서버에서만)")
    ap.add_argument("result_dir", nargs="?", help="deck_to_video 의 --out 폴더")
    ap.add_argument("--name", help="화면에 보일 이름")
    ap.add_argument("--remove", metavar="JOB_ID", help="등록한 예시를 지운다 (이 옵션만 쓸 때는 다른 인자 없음)")
    args = ap.parse_args(argv)
    jobs_dir = ApiSettings().resolved_jobs_dir()
    try:
        if args.remove:
            if args.result_dir or args.name:
                ap.error("--remove 는 다른 인자와 함께 쓰지 않습니다")
            remove(args.remove, jobs_dir)
            print(f"삭제: {args.remove}")
            return 0
        if not args.result_dir or not args.name:
            ap.error("결과 폴더와 --name 이 필요합니다")
        job_id, size = register(Path(args.result_dir), args.name, jobs_dir)
    except RegisterError as e:
        print(f"등록 실패: {e}")
        return 1
    print(f"등록 완료: job_id={job_id}  이름={display_name(args.name)}  복사한 영상 {size / 1048576:.1f}MB")
    print(f"화면에서 보기: #job={job_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

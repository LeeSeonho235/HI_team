"""웹의 자막 선택. 파이프라인의 --subtitles off|file|burn 과 같은 값이고 기본은 off.

흐름 A 는 업로드 form 의 subtitles 필드로, 흐름 B 는 목차 확인의 승인(POST /approve)에 선택 JSON 본문 {"subtitles": ...}로 받는다.
쿼리는 지금처럼 모두 거절한다. 승인에 본문이 없거나 {} 이면 off.
off 면 아무것도 저장하지 않고 파이프라인에도 넘기지 않는다: job.json, 실행 인자, 결과가 자막 전과 같다.
고른 값은 job.json 의 subtitles 에 남기고(off 가 아닐 때만), mock 실행만 이 값을 읽는다.
진짜 실행(api/deck_real.py, real-approve)은 이 값을 읽지 않고 서버가 burn(REAL)으로 고정한다. 해시 입력에도 들어가 estimate 와 approve 가 같은 값을 본다.

만든 자막 파일(강의마다 lecture_N.srt·vtt)은 GET /api/jobs/{id}/lectures/{n}/subtitles.vtt|srt 로 받는다.
결과 응답에는 파일이 실제로 있을 때만 result.subtitles 와 lectures[i].subtitles{vtt_url, srt_url}을 더한다 (없으면 응답 키가 자막 전과 같다).
"""

import json
import re
from pathlib import Path

from fastapi import Depends, Request
from fastapi.responses import FileResponse

from api.uploads import ApiError
from media.subtitles import SUBTITLE_MODES
from pipeline import deck_to_video as d2v
from pipeline import outline_to_video as o2v

FIELD = "subtitles"
OFF = "off"
REAL = "burn"  # 진짜 실행(real-approve, 흐름 A·B)의 자막. 서버가 고정하고 요청에서 받지 않는다
APPROVE_MAX_BYTES = 1024
EXTS = ("vtt", "srt")
FILE_RE = re.compile(r"^lecture_[0-9]{1,3}\.(srt|vtt)$")  # lecture.write_subtitle_files 가 짓는 이름
MEDIA_TYPES = {"vtt": "text/vtt; charset=utf-8", "srt": "application/x-subrip; charset=utf-8"}
DECK_LECTURE_DIR = d2v.STAGE_DIRS["lecture"]
DOC_LECTURE_DIR = f"video/{o2v.STAGE_DIRS['lecture']}"  # doc_flow.LECTURE_DIR 과 같다 (doc_flow 가 이 모듈을 불러서 여기서 부르지 않는다)


def form_value(form) -> str:  # noqa: ANN001  (starlette FormData)
    """업로드 form 의 subtitles. 없으면 off. 두 번 보내면 unsupported_param, 파일이면 bad_form, 목록 밖 값이면 bad_subtitles."""
    values = form.getlist(FIELD)
    if not values:
        return OFF
    if len(values) > 1:
        raise ApiError("unsupported_param")
    value = values[0]
    if not isinstance(value, str):
        raise ApiError("bad_form")
    if value not in SUBTITLE_MODES:
        raise ApiError("bad_subtitles")
    return value


def meta(mode: str) -> dict:
    """job.json 에 더할 것. off 면 빈 dict."""
    return {FIELD: mode} if mode != OFF else {}


def run_kwargs(job_meta: dict, *, real: bool = False) -> dict:
    """실행에 더할 인자. mock 은 job.json 에 file·burn 이 있을 때만 {"subtitles": 값}, 아니면 빈 dict (자막 전과 같은 인자).
    real 이면 job.json 을 읽지 않고 항상 {"subtitles": REAL}: 진짜 실행의 자막은 서버가 burn 으로 고정한다."""
    if real:
        return {FIELD: REAL}
    mode = job_meta.get(FIELD)
    return {FIELD: mode} if mode in SUBTITLE_MODES and mode != OFF else {}


# ---------------------------------------------------------------- 흐름 B 승인의 선택 본문


async def _read_approve_body(request: Request) -> bytes:
    """승인 본문을 읽기만 한다. 상한을 넘으면 거기서 읽기를 멈추고 상한+1 바이트까지만 돌려준다 (거절하지 않는다).
    크기·형식 검사는 approve_value 가 속도 제한·쿼리·작업 확인 뒤에 한다."""
    raw = bytearray()
    async for part in request.stream():  # Content-Length 가 없거나 거짓이어도 읽는 도중에 끊는다
        raw += part
        if len(raw) > APPROVE_MAX_BYTES:
            return bytes(raw[: APPROVE_MAX_BYTES + 1])
    return bytes(raw)


# 동기 엔드포인트(approve)가 본문을 받는 자리: FastAPI 가 이 의존성을 먼저 await 하고 그 결과를 넘긴다
APPROVE_BODY = Depends(_read_approve_body)


def approve_value(raw: bytes, content_type: str | None) -> str:
    """승인 본문의 subtitles. 본문이 없으면 off (지금 화면과 같은 요청). 상한(1KB)을 넘으면 형식과 상관없이 approve_body_too_large.
    그 밖에는 JSON 객체여야 하고 키는 subtitles 만, {} 이면 off. JSON 이 아니면 bad_request, 다른 키(llm, tts ...)는 unsupported_param,
    목록 밖 값은 bad_subtitles."""
    if not raw:
        return OFF
    if len(raw) > APPROVE_MAX_BYTES:
        raise ApiError("approve_body_too_large")
    if not (content_type or "").lower().startswith("application/json"):
        raise ApiError("bad_request")
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ApiError("bad_request") from None
    if not isinstance(body, dict):
        raise ApiError("bad_request")
    if not set(body) <= {FIELD}:
        raise ApiError("unsupported_param")
    value = body.get(FIELD, OFF)
    if not isinstance(value, str) or value not in SUBTITLE_MODES:
        raise ApiError("bad_subtitles")
    return value


# ---------------------------------------------------------------- 만든 자막 파일 (받기 주소와 결과 필드)


def lectures_dir(job_dir: Path, is_doc: bool) -> Path:
    """강의 mp4·lectures.json·자막이 있는 폴더: 흐름 A 는 <작업>/4_lecture, 흐름 B 는 <작업>/video/3_lecture."""
    return job_dir / (DOC_LECTURE_DIR if is_doc else DECK_LECTURE_DIR)


def _lecture_entries(job_dir: Path, ldir: Path) -> list:
    """lectures.json 의 강의 항목들. 폴더가 링크이거나 작업 폴더 밖이면(중간 폴더 video/ 가 링크여도) 빈 목록."""
    if ldir.is_symlink() or not ldir.is_dir() or job_dir.resolve() not in ldir.resolve().parents:
        return []
    try:
        data = json.loads((ldir / "lectures.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = data.get("lectures") if isinstance(data, dict) else None
    return items if isinstance(items, list) else []


def _entry_files(ldir: Path, entry: object) -> dict[str, Path]:
    """강의 항목 하나의 자막 파일 중 실제로 있는 것 {vtt|srt: 경로}. 이름 형식이 틀리거나 링크이거나 폴더 밖이면 뺀다."""
    subs = entry.get(FIELD) if isinstance(entry, dict) else None
    if not isinstance(subs, dict):
        return {}
    out = {}
    for ext in EXTS:
        name = subs.get(ext)
        if not isinstance(name, str) or not FILE_RE.match(name) or not name.endswith(f".{ext}"):
            continue
        path = ldir / name
        if path.is_symlink() or not path.is_file() or path.resolve().parent != ldir.resolve():
            continue
        out[ext] = path
    return out


def subtitle_file(status: dict, job_dir: Path, is_doc: bool, n: str, ext: str) -> Path:
    """GET .../lectures/{n}/subtitles.{ext} 의 파일. 작업이 done 일 때만 (대본 수정 중에는 running 이라 잠긴다). 아니면 subtitles_not_found."""
    if status.get("state") != "done" or ext not in EXTS or not re.fullmatch(r"[0-9]{1,3}", n):
        raise ApiError("subtitles_not_found")
    ldir = lectures_dir(job_dir, is_doc)
    items = _lecture_entries(job_dir, ldir)
    if not 1 <= int(n) <= len(items):
        raise ApiError("subtitles_not_found")
    path = _entry_files(ldir, items[int(n) - 1]).get(ext)
    if path is None:
        raise ApiError("subtitles_not_found")
    return path


def file_response(path: Path, n: str, ext: str) -> FileResponse:
    """vtt 는 영상의 <track> 이 읽도록 inline, srt 는 내려받기. 이름은 lecture_N.확장자 (서버 경로는 내보내지 않는다)."""
    return FileResponse(path, media_type=MEDIA_TYPES[ext], content_disposition_type="inline" if ext == "vtt" else "attachment",
                        filename=f"lecture_{int(n)}.{ext}")  # fmt: skip


def add_to_result(result: dict | None, job_id: str, job_dir: Path, is_doc: bool, job_meta: dict) -> None:
    """결과 응답(result)에 자막 받기 주소를 더한다. vtt·srt 가 둘 다 실제로 있는 강의에만 lectures[i].subtitles 를 넣고,
    하나라도 있으면 result.subtitles(file | burn, job.json 기록. 기록이 없으면 file)를 넣는다. 없으면 result 를 건드리지 않는다."""
    if not result or not isinstance(result.get("lectures"), list):
        return
    ldir = lectures_dir(job_dir, is_doc)
    items = _lecture_entries(job_dir, ldir)
    found = False
    for lec in result["lectures"]:
        n = lec.get("n") if isinstance(lec, dict) else None
        if isinstance(n, int) and 1 <= n <= len(items) and set(_entry_files(ldir, items[n - 1])) == set(EXTS):
            lec[FIELD] = {f"{ext}_url": f"/api/jobs/{job_id}/lectures/{n}/subtitles.{ext}" for ext in EXTS}
            found = True
    if found:
        mode = job_meta.get(FIELD)
        result[FIELD] = mode if mode in SUBTITLE_MODES and mode != OFF else "file"

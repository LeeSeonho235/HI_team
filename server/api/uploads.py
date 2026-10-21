"""업로드 검증. 파일 이름은 저장에 쓰지 않는다 (항상 input.pptx). 실패는 짧은 오류 코드(ApiError)로."""

import re
import shutil
import unicodedata
import zipfile
from pathlib import Path
from typing import BinaryIO

JOB_ID_RE = re.compile(r"^[0-9a-f]{32}$")
SLIDE_RE = re.compile(r"^ppt/slides/slide\d+\.xml$")
MAX_ZIP_ENTRIES = 5000
DISPLAY_NAME_MAX = 80

ERROR_MESSAGES = {
    "bad_form": "multipart/form-data 로 file 필드 하나만 보내세요",
    "unsupported_param": "허용되지 않는 요청 값입니다 (llm, tts, voice 등은 받지 않습니다)",
    "missing_file": "file 필드가 없습니다",
    "bad_extension": ".pptx 파일만 올릴 수 있습니다",
    "file_too_large": "파일이 업로드 상한을 넘습니다",
    "not_a_pptx": "올바른 PPTX 파일이 아닙니다",
    "zip_too_large": "압축을 풀면 너무 큽니다",
    "too_many_slides": "슬라이드 수가 상한을 넘습니다",
    "busy": "다른 작업이 실행 중입니다. 끝난 뒤 다시 시도하세요",
    "rate_limited": "요청이 너무 잦습니다. 잠시 뒤 다시 시도하세요",
    "storage_full": "저장된 작업이 너무 많습니다. 관리자가 정리해야 합니다",
    "job_not_found": "작업을 찾을 수 없습니다",
    "lecture_not_found": "강의를 찾을 수 없습니다",
    "bad_request": "잘못된 요청입니다",
    "internal_error": "서버 오류",
}
STATUS_CODES = {
    "bad_form": 400, "unsupported_param": 400, "missing_file": 400, "bad_extension": 400, "not_a_pptx": 400,
    "file_too_large": 413, "zip_too_large": 413, "too_many_slides": 413, "busy": 429, "rate_limited": 429,
    "storage_full": 503, "job_not_found": 404, "lecture_not_found": 404, "bad_request": 400, "internal_error": 500,
}  # fmt: skip


class ApiError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code
        self.status = STATUS_CODES[code]


def display_name(raw: str | None) -> str:
    """표시용 이름: 경로 부분과 제어문자를 지우고 길이를 제한한다. 저장 경로에는 절대 쓰지 않는다."""
    name = re.split(r"[\\/]", raw or "")[-1]
    name = "".join(c for c in name if unicodedata.category(c)[0] != "C").strip()
    return name[:DISPLAY_NAME_MAX] or "upload.pptx"


def check_extension(filename: str | None) -> None:
    if not filename or not filename.lower().endswith(".pptx") or not display_name(filename).lower().removesuffix(".pptx"):
        raise ApiError("bad_extension")


def save_limited(src: BinaryIO, dest: Path, max_bytes: int) -> int:
    """src 를 dest 로 복사하되 max_bytes 를 넘으면 중단하고 file_too_large."""
    total = 0
    with dest.open("wb") as out:
        while block := src.read(1 << 20):
            total += len(block)
            if total > max_bytes:
                raise ApiError("file_too_large")
            out.write(block)
    return total


def validate_pptx(path: Path, *, max_unzipped_bytes: int, max_slides: int) -> int:
    """PK 시그니처, zip 구조, 해제 총 크기, 슬라이드 수를 확인한다. 슬라이드 수를 돌려준다."""
    with path.open("rb") as f:
        if f.read(4) != b"PK\x03\x04":
            raise ApiError("not_a_pptx")
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                raise ApiError("zip_too_large")
            names = {i.filename for i in infos}
            if "[Content_Types].xml" not in names or "ppt/presentation.xml" not in names:
                raise ApiError("not_a_pptx")
            if sum(i.file_size for i in infos) > max_unzipped_bytes:  # python 의 zipfile 은 선언된 크기까지만 읽는다
                raise ApiError("zip_too_large")
            slides = sum(1 for n in names if SLIDE_RE.match(n))
    except zipfile.BadZipFile:
        raise ApiError("not_a_pptx") from None
    if slides == 0:
        raise ApiError("not_a_pptx")
    if slides > max_slides:
        raise ApiError("too_many_slides")
    return slides


def safe_rmtree(path: Path, root: Path) -> None:
    """root 아래의 (심볼릭 링크가 아닌) 폴더만 지운다."""
    if path.is_symlink() or not path.is_dir():
        return
    if root.resolve() not in path.resolve().parents:
        return
    shutil.rmtree(path, ignore_errors=True)

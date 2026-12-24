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
    # 흐름 B (자료 → 목차 → 영상)
    "bad_topic": "주제는 100자 이내로 입력하세요",
    "missing_doc": "문서를 한 개 이상 올리세요",
    "bad_audience": "대상은 60자 이내로 입력하세요",
    "bad_minutes": "분량은 2~10 사이의 정수(분)입니다",
    "too_many_files": "자료 파일이 너무 많습니다",
    "bad_doc_extension": ".txt, .md, .pdf 파일만 올릴 수 있습니다",
    "pptx_in_doc": "PPT 파일은 문서로 올릴 수 없습니다. PPT로 만들기에서 올리세요",
    "not_a_pdf": "올바른 PDF 파일이 아닙니다",
    "sources_empty": "올린 문서에서 읽을 글을 찾지 못했습니다",
    "outline_failed": "목차를 만들지 못했어요. 잠시 뒤 다시 시도해 주세요",
    "pdf_scanned": "이 PDF는 글자가 그림으로만 들어 있어 읽지 못했어요. PPT 파일을 그대로 올리거나 'PDF 내보내기'로 다시 만들어 올려 주세요.",
    "read_failed": "글자를 읽는 중 문제가 생겼습니다. 잠시 뒤 다시 올려 주세요",
    "read_limit_exceeded": "오늘 읽을 수 있는 쪽 수를 넘었습니다. 내일 다시 올려 주세요",
    "not_in_review": "목차 확인을 기다리는 작업이 아닙니다",
    "outline_not_found": "목차를 찾을 수 없습니다",
    "pptx_not_found": "PPT 파일을 찾을 수 없습니다",
    "pptx_failed": "PPT 파일을 만들지 못했습니다",
    "bad_outline": "목차 형식이 올바르지 않습니다",
    "outline_empty": "비어 있는 칸이 있습니다. 내용을 쓰거나 항목을 지우세요",
    "outline_no_sections": "섹션이 하나 이상 있어야 합니다",
    "outline_empty_section": "핵심 내용이 없는 섹션이 있습니다",
    "outline_no_objectives": "학습 목표가 하나 이상 있어야 합니다",
    "outline_too_long": "글이 너무 깁니다",
    "outline_too_many": "항목이 너무 많습니다",
    "outline_changed": "그사이 목차가 바뀌었습니다. 목차를 다시 불러온 뒤 고치세요",
    "outline_too_large": "보낸 목차가 너무 큽니다",
    # 대본 수정 (씬 하나, 흐름 A만)
    "scene_out_of_range": "장면을 찾을 수 없습니다",
    "script_invalid": "대본이 규칙에 맞지 않습니다. 검사 결과를 확인하세요",
    "script_too_large": "보낸 대본이 너무 큽니다",
    "edit_busy": "이 작업의 장면을 이미 다시 만드는 중입니다",
    "not_done": "아직 영상을 만드는 중이라 고칠 수 없습니다",
    "real_edit_not_supported": "진짜 목소리로 만든 영상은 아직 고칠 수 없습니다",
    "flow_not_supported": "문서로 만든 영상은 아직 고칠 수 없습니다",
    "edit_chars_exceeded": "한 번에 다시 만들 수 있는 목소리로 읽을 글자 수를 넘었습니다. 대본을 줄이거나 나눠서 고치세요",
    "edit_count_exceeded": "이 영상은 진짜 목소리로 고칠 수 있는 횟수를 다 썼습니다",
    # AI 도우미 (api/scene_assist.py). 제공자·모델 이름은 쓰지 않는다
    "assist_not_configured": "도우미가 아직 설정되지 않았어요. 관리자에게 문의해 주세요.",
    "assist_unavailable": "도우미를 지금 쓸 수 없어요. 잠시 뒤에 다시 해 주세요.",
    "assist_prompt_invalid": "요청은 비어 있지 않게, 200자 이내로 써 주세요.",
    "assist_invalid": "도우미가 만든 내용이 규칙에 맞지 않았어요. 요청을 조금 바꿔서 다시 해 주세요.",
    "assist_limit_exceeded": "오늘 도우미를 쓸 수 있는 횟수를 다 썼어요. 내일 다시 해 주세요.",
    "assist_unsupported": "이 장면은 도우미로 바꿀 수 없어요. (그림이 들어간 장면)",
    "assist_image_type": "png, jpg, webp 사진만 올릴 수 있어요. 파일 종류를 확인해 주세요.",
    "assist_image_too_large": "사진이 너무 커요. 20MB 이하 사진을 올려 주세요.",
    "assist_image_pixels": "사진의 가로·세로 크기가 너무 커요. 더 작은 사진을 올려 주세요.",
    "assist_image_invalid": "사진을 열 수 없어요. 다른 사진으로 해 보세요.",
    "assist_no_photo": "이 장면에는 뺄 사진이 없어요.",
    "assist_too_long": "도우미 답이 너무 길어서 완성하지 못했어요. 한 번 더 시도해 주세요.",
    "assist_undo_none": "되돌릴 도우미 변경이 없어요.",
    "assist_undo_changed": "도우미가 바꾼 뒤에 직접 고친 내용이 있어요. 되돌리면 그 내용도 사라져요.",
    "proposal_not_found": "도우미 제안을 찾을 수 없어요. 다시 요청해 주세요.",
    "proposal_stale": "그 사이 장면이 바뀌었어요. 도우미에게 다시 요청해 주세요.",
    "assist_base_invalid": "고친 대본이 규칙에 맞지 않아 도우미에게 보낼 수 없어요. 대본 검사 결과를 먼저 확인해 주세요.",
    "assist_edit_invalid": "고친 내용이 장면 규칙에 맞지 않아요. 강조 표시(①②)는 그대로 두고, 글이 너무 길지 않은지 확인해 주세요.",
    # 문장 미리듣기 (api/scene_speak.py)
    "speak_too_long": "미리듣기 문장이 너무 깁니다",
    "speak_limit_exceeded": "이 영상에서 미리듣기로 만들 수 있는 목소리로 읽을 글자를 다 썼습니다",
    "speak_failed": "미리듣기 목소리를 만들지 못했습니다. 잠시 뒤 다시 시도하세요",
    # 읽는 법(발음) 수정 (api/pronunciation.py)
    "glossary_invalid": "읽는 법 형식이 올바르지 않습니다. 영어 낱말은 영어로 시작하고, 읽는 법은 비워 둘 수 없습니다",
    "glossary_too_large": "한 번에 보낸 낱말이 너무 많거나 큽니다",
    # 진짜 실행 (관리자만, 흐름 B와 끝난 mock PPT 작업)
    "real_disabled": "진짜 실행이 꺼져 있습니다",
    "admin_required": "관리자 확인이 필요합니다",
    "estimate_changed": "예상이 바뀌었습니다. 예상을 다시 받아 확인하세요",
    "estimate_exceeded": "예상이 상한을 넘어 실행하지 않았습니다",
    "real_not_configured": "서버에 진짜 실행 설정(키, 보이스)이 없습니다",
    "real_source_invalid": "이 작업으로는 진짜 실행을 시작할 수 없습니다 (끝난 mock PPT 작업에서 한 번만)",
    "scenes_gen_failed": "목차 글 일부가 화면에 들어가지 않습니다. 해당 항목을 줄이거나 나눠 다시 올려 주세요",
    "estimate_timeout": "예상을 계산하는 데 시간이 너무 오래 걸려 중단했습니다 (호출 0회). 잠시 뒤 다시 시도하세요",
    # 자막 선택 (api/subtitles.py)
    "bad_subtitles": "자막 값은 off, file, burn 중 하나여야 합니다",
    "bad_subtitle": "자막 크기(80~140%, 5% 단위)나 위치(크기에 따라 0~70px, 5px 단위)가 범위를 벗어났습니다 (그림 화면은 100% 이하·위치 0, 자막을 화면에 넣은 영상만)",
    "subtitles_not_found": "자막 파일을 찾을 수 없습니다",
    # 영어 자막 (api/translate.py)
    "bad_lang": "번역할 언어는 en 만 됩니다",
    "translate_failed": "자막을 번역하지 못했습니다. 잠시 뒤 다시 시도하세요",
    "translation_not_found": "번역한 자막이 아직 없습니다",
    # 화면 배치 (api/scene_layout.py)
    "bad_placement": "화면 배치 값이 올바르지 않습니다 (옮길 수 있는 상자만, 크기 40~160%, 화면 안)",
    "image_not_found": "이 장면에는 사진이 없습니다",
    "approve_body_too_large": "요청 내용이 너무 커요.",
    "bad_name": "영상 제목을 입력해 주세요 (80자까지)",
    "not_renamable": "이 영상은 제목을 바꿀 수 없습니다",
    "thumb_not_found": "썸네일이 없습니다",
    "preview_not_found": "미리보기 그림이 없습니다",
    "not_retryable": "이 작업은 이어서 다시 만들 수 없습니다 (멈춘 작업만 다시 시도할 수 있습니다)",
    "not_cancellable": "지금은 취소할 수 없는 작업입니다 (만드는 중인 작업만 취소할 수 있습니다)",
    "not_deletable": "지금은 지울 수 없는 작업입니다 (다 만든 영상과 대본 수정 중인 작업은 지울 수 없고, 멈추는 중이면 잠시 뒤 다시 시도해 주세요)",
    # 수강 (api/learning.py)
    "bad_learning": "수강 설정이나 기록 값이 올바르지 않습니다",
    "question_not_found": "확인 문제를 찾을 수 없습니다",
    "bad_viewers": "시청자 명단 값이 올바르지 않습니다 (이메일 형식인지 확인하세요)",
    "viewers_too_many": "시청자 명단은 200명까지 넣을 수 있습니다",
    # 로그인 (api/auth.py, AUTH_REQUIRED 가 켜졌을 때만)
    "login_required": "로그인이 필요합니다",
    "invalid_token": "로그인 정보가 올바르지 않거나 만료됐습니다. 다시 로그인하세요",
    "forbidden": "이 계정은 사용할 수 없거나 권한이 없습니다",
}
STATUS_CODES = {
    "bad_form": 400, "unsupported_param": 400, "missing_file": 400, "bad_extension": 400, "not_a_pptx": 400,
    "file_too_large": 413, "zip_too_large": 413, "too_many_slides": 413, "busy": 429, "rate_limited": 429,
    "storage_full": 503, "job_not_found": 404, "lecture_not_found": 404, "bad_request": 400, "internal_error": 500,
    "bad_topic": 400, "missing_doc": 400, "bad_audience": 400, "bad_minutes": 400, "too_many_files": 400, "bad_doc_extension": 400,
    "not_a_pdf": 400, "read_failed": 502, "outline_failed": 502, "read_limit_exceeded": 400, "pptx_in_doc": 400, "sources_empty": 400, "pdf_scanned": 400, "not_in_review": 409, "outline_not_found": 404, "pptx_not_found": 404, "pptx_failed": 502,
    "bad_outline": 400, "outline_empty": 400, "outline_no_sections": 400, "outline_empty_section": 400, "outline_no_objectives": 400, "outline_too_long": 400, "outline_too_many": 400, "outline_changed": 409,
    "outline_too_large": 413, "scene_out_of_range": 404, "script_invalid": 422, "script_too_large": 413, "edit_busy": 409,
    "not_done": 409, "real_edit_not_supported": 409, "flow_not_supported": 409,
    "edit_chars_exceeded": 400, "edit_count_exceeded": 400,
    "speak_too_long": 413, "speak_limit_exceeded": 400, "speak_failed": 502,
    "assist_not_configured": 503, "assist_unavailable": 502, "assist_prompt_invalid": 400, "assist_invalid": 422,
    "assist_limit_exceeded": 429, "assist_unsupported": 409, "assist_image_type": 400, "assist_image_too_large": 413,
    "assist_image_pixels": 413, "assist_image_invalid": 400, "assist_no_photo": 409, "assist_too_long": 502, "assist_undo_none": 409, "assist_undo_changed": 409, "proposal_not_found": 404, "proposal_stale": 409, "assist_base_invalid": 422, "assist_edit_invalid": 422,
    "glossary_invalid": 422, "glossary_too_large": 413,
    "real_disabled": 403, "admin_required": 401, "estimate_changed": 409, "estimate_exceeded": 400, "real_not_configured": 503,
    "real_source_invalid": 409, "estimate_timeout": 504, "scenes_gen_failed": 422,
    "bad_subtitles": 400,
    "bad_subtitle": 400,
    "subtitles_not_found": 404,
    "bad_lang": 400, "translate_failed": 502, "translation_not_found": 404,
    "bad_placement": 400, "image_not_found": 404,
    "approve_body_too_large": 413,
    "not_cancellable": 409, "not_deletable": 409, "not_retryable": 409, "thumb_not_found": 404, "preview_not_found": 404, "bad_name": 400, "not_renamable": 409,
    "bad_learning": 400, "question_not_found": 404, "bad_viewers": 400, "viewers_too_many": 400,
    "login_required": 401, "invalid_token": 401, "forbidden": 403,
}  # fmt: skip


class ApiError(Exception):
    def __init__(self, code: str, extra: dict | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.status = STATUS_CODES[code]
        self.extra = extra or {}  # 응답 본문에 더할 숫자·코드 (estimate_exceeded 의 예상 등)


def title_name(raw: str | None) -> str:
    """영상 제목(사용자가 고친 이름): display_name 과 같은 정리를 거치되 비면 빈 문자열 (기본 이름으로 바꾸지 않는다)."""
    name = re.split(r"[\\/]", raw or "")[-1]
    name = "".join(c for c in name if unicodedata.category(c)[0] != "C").strip()
    return name[:DISPLAY_NAME_MAX]


def display_name(raw: str | None) -> str:
    """표시용 이름: 경로 부분과 제어문자를 지우고 길이를 제한한다. 저장 경로에는 절대 쓰지 않는다."""
    name = re.split(r"[\\/]", raw or "")[-1]
    name = "".join(c for c in name if unicodedata.category(c)[0] != "C").strip()
    return name[:DISPLAY_NAME_MAX] or "upload.pptx"


def check_extension(filename: str | None) -> None:
    if not filename or not filename.lower().endswith(".pptx") or not display_name(filename).lower().removesuffix(".pptx"):
        raise ApiError("bad_extension")


def check_doc_extension(filename: str | None, allowed: tuple[str, ...]) -> str:
    """문서 파일의 확장자(소문자, 점 포함). PPTX 는 pptx_in_doc, 그 밖에 허용 목록 밖이거나 이름이 확장자뿐이면 bad_doc_extension."""
    name = display_name(filename).lower()
    if name.endswith(".pptx") and ".pptx" not in allowed:
        raise ApiError("pptx_in_doc")
    ext = next((e for e in allowed if name.endswith(e)), None)
    if not filename or ext is None or not name.removesuffix(ext):
        raise ApiError("bad_doc_extension")
    return ext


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


def validate_pdf(path: Path) -> None:
    with path.open("rb") as f:
        if f.read(5) != b"%PDF-":
            raise ApiError("not_a_pdf")


def safe_rmtree(path: Path, root: Path) -> None:
    """root 아래의 (심볼릭 링크가 아닌) 폴더만 지운다."""
    if path.is_symlink() or not path.is_dir():
        return
    if root.resolve() not in path.resolve().parents:
        return
    shutil.rmtree(path, ignore_errors=True)

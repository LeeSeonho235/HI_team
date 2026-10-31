"""웹의 자막 선택. 파이프라인의 --subtitles off|file|burn 과 같은 값이고 기본은 off.

흐름 A 는 업로드 form 의 subtitles 필드로 받는다 (쿼리는 지금처럼 모두 거절).
off 면 아무것도 저장하지 않고 파이프라인에도 넘기지 않는다: job.json, 실행 인자, 결과가 자막 전과 같다.
고른 값은 job.json 의 subtitles 에 남기고(off 가 아닐 때만), mock 실행만 이 값을 읽는다.
진짜 실행(api/deck_real.py, real-approve)은 이 값을 읽지 않는다 (자막 off 고정).
"""

from api.uploads import ApiError
from media.subtitles import SUBTITLE_MODES

FIELD = "subtitles"
OFF = "off"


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


def run_kwargs(job_meta: dict) -> dict:
    """mock 실행에 더할 인자. job.json 에 file·burn 이 있을 때만 {"subtitles": 값}, 아니면 빈 dict (자막 전과 같은 인자)."""
    mode = job_meta.get(FIELD)
    return {FIELD: mode} if mode in SUBTITLE_MODES and mode != OFF else {}

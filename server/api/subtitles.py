"""웹의 자막 선택. 파이프라인의 --subtitles off|file|burn 과 같은 값이고 기본은 off.

흐름 A 는 업로드 form 의 subtitles 필드로, 흐름 B 는 목차 확인의 승인(POST /approve)에 선택 JSON 본문 {"subtitles": ...}로 받는다.
쿼리는 지금처럼 모두 거절한다. 승인에 본문이 없거나 {} 이면 off.
off 면 아무것도 저장하지 않고 파이프라인에도 넘기지 않는다: job.json, 실행 인자, 결과가 자막 전과 같다.
고른 값은 job.json 의 subtitles 에 남기고(off 가 아닐 때만), mock 실행만 이 값을 읽는다.
진짜 실행(api/deck_real.py, real-approve)은 이 값을 읽지 않는다 (자막 off 고정).
"""

import json

from fastapi import Depends, Request

from api.uploads import ApiError
from media.subtitles import SUBTITLE_MODES

FIELD = "subtitles"
OFF = "off"
APPROVE_MAX_BYTES = 1024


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
    """mock 실행에 더할 인자. job.json 에 file·burn 이 있을 때만 {"subtitles": 값}, 아니면 빈 dict (자막 전과 같은 인자).
    real 이면 항상 빈 dict: 진짜 실행에는 자막을 넘기지 않는다."""
    mode = job_meta.get(FIELD)
    return {FIELD: mode} if not real and mode in SUBTITLE_MODES and mode != OFF else {}


# ---------------------------------------------------------------- 흐름 B 승인의 선택 본문


async def _read_approve_body(request: Request) -> bytes:
    """승인 본문을 읽기만 한다 (상한을 넘으면 읽는 도중에 bad_request). 검사는 approve_value 가 속도 제한·작업 확인 뒤에 한다."""
    raw = bytearray()
    async for part in request.stream():  # Content-Length 가 없거나 거짓이어도 읽는 도중에 끊는다
        raw += part
        if len(raw) > APPROVE_MAX_BYTES:
            raise ApiError("bad_request")
    return bytes(raw)


# 동기 엔드포인트(approve)가 본문을 받는 자리: FastAPI 가 이 의존성을 먼저 await 하고 그 결과를 넘긴다
APPROVE_BODY = Depends(_read_approve_body)


def approve_value(raw: bytes, content_type: str | None) -> str:
    """승인 본문의 subtitles. 본문이 없으면 off (지금 화면과 같은 요청). 있으면 JSON 객체여야 하고 키는 subtitles 만,
    {} 이면 off. JSON 이 아니면 bad_request, 다른 키(llm, tts ...)는 unsupported_param, 목록 밖 값은 bad_subtitles."""
    if not raw:
        return OFF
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

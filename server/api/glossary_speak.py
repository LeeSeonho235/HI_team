"""나만의 용어 사전: 읽는 법 미리 듣기 (POST /api/glossary/speak). 대본 수정의 문장 미리듣기(api/scene_speak.py)와 같은 규칙.

- 읽는 법 하나만 음성으로 만들어 바이트로 돌려준다 (mp3, mock 서버는 무음 wav). 용어 사전·작업 폴더는 바꾸지 않는다.
- 목소리·목소리 설정은 영상과 같다 (pipeline.scene.speech_request, 서버 기본 보이스 ELEVENLABS_DEFAULT_VOICE_ID).
- 진짜 음성은 자동 실행 서버(WEB_REAL_AUTO)에서만. 꺼져 있으면 mock (외부 호출 없음, 차감 없음) → 화면이 브라우저 음성으로 대신 읽는다.
- 진짜 음성: 같은 글이 TTS 캐시에 있으면 호출 없이 돌려주고 차감하지 않는다. 없으면 하루 카운터에 "glossary:say:<무작위>" 로
  예약한 뒤 부른다 (전체 하루 글자 REAL_DAILY_CHARS, 로그인이 켜졌으면 사용자별 하루 글자 USER_DAILY_CHARS 도 센다).
  요청을 보내기 전에 실패하면 환불, 보낸 뒤 실패는 환불하지 않는다 (문장 미리듣기와 같다). 하루 시작 횟수에는 세지 않는다 (":" 가 든 키).
- 요청 본문의 글은 응답·로그·기록 파일에 남기지 않는다 (기록은 글자 수만).
"""

import json
import logging
import uuid

from api import real_run
from api.jobs import JobManager
from api.scene_speak import MEDIA_TYPES, Spoken
from api.uploads import ApiError
from media.cues import CueMarkerError
from media.speech import PronunciationError
from pipeline.scene import audio_ext, speech_request
from providers.tts.elevenlabs import DEFAULT_MODEL, DEFAULT_OUTPUT_FORMAT, is_cached
from providers.tts.mock import MockTTS

MAX_TEXT_CHARS = 60  # 읽는 법 상한 (용어 사전의 읽는 법과 같다)
MAX_BODY_BYTES = MAX_TEXT_CHARS * 4 + 256
USAGE_PREFIX = "glossary:say:"  # 하루 카운터의 예약 키 (작업 ID 가 아니다)
log = logging.getLogger(__name__)


def parse_text(raw: bytes) -> str:
    """요청 본문 {"text": 문자열}. 다른 필드·빈 글·{ }는 bad_request, 너무 길면 speak_too_long."""
    if len(raw) > MAX_BODY_BYTES:
        raise ApiError("speak_too_long")
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ApiError("bad_request") from None
    if not isinstance(body, dict) or set(body) != {"text"} or not isinstance(body["text"], str):
        raise ApiError("bad_request")
    text = body["text"].strip()
    if not text or "{" in text or "}" in text:
        raise ApiError("bad_request")
    if len(text) > MAX_TEXT_CHARS:
        raise ApiError("speak_too_long")
    return text


def speak(text: str, owner: str | None, manager: JobManager, usage: real_run.Usage) -> Spoken:
    settings = manager.settings
    mode = "real" if settings.real_auto_enabled() else "mock"
    try:
        _, sp, opts = speech_request(text, mode)  # 공통 발음 사전만 (읽는 법은 이미 소리 나는 대로 적은 글)
    except (CueMarkerError, PronunciationError):
        raise ApiError("bad_request") from None
    speech = sp.text
    if mode == "mock":
        res = MockTTS().synthesize(speech, "mock", {})
        return Spoken(res.audio_bytes, MEDIA_TYPES[audio_ext(res.audio_bytes)], "mock", False)

    deck, voice = real_run.load_real_settings()  # 키·보이스가 없으면 real_not_configured (호출 0회)
    provider = (manager.tts_fn or real_run.make_real_tts)(deck)
    cached = is_cached(speech, voice, model_id=getattr(provider, "model_id", DEFAULT_MODEL),
                       output_format=getattr(provider, "output_format", DEFAULT_OUTPUT_FORMAT), settings=opts,
                       cache_dir=getattr(provider, "cache_dir", None))  # fmt: skip
    chars = 0 if cached else len(speech)
    hold = None
    if chars:
        day = usage.day()
        key = f"{USAGE_PREFIX}{uuid.uuid4().hex[:8]}"
        usage.reserve(key, chars, settings.real_daily_chars, day, owner=owner)  # 하루 상한을 넘으면 estimate_exceeded (호출 0회)
        hold = (key, day)
    tts = real_run.BudgetedTTS(provider, chars)
    try:
        res = tts.synthesize(speech, voice, opts)
        ext = audio_ext(res.audio_bytes)
    except Exception as e:  # noqa: BLE001  (provider·형식 오류 종류가 여러 가지다. 내용은 내보내지 않는다)
        if hold and not tts.started:
            usage.release(*hold)
        log.warning("용어 사전 미리 듣기 실패: %s", type(e).__name__)
        raise ApiError("speak_failed") from None
    return Spoken(res.audio_bytes, MEDIA_TYPES[ext], "real", not tts.started)

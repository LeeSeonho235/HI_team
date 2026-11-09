"""웹의 대본 수정: 고친 문장 하나 미리듣기 (POST /api/jobs/{id}/scenes/{n}/speak). 계약: docs/scene_edit/README.md

- 문장 하나만 음성으로 만들어 바이트로 돌려준다 (mp3, mock 작업은 무음 wav). 영상·작업 폴더의 음성은 바꾸지 않는다.
  미리듣기 음성은 영상에 쓰지 않는 임시 음성이라 "음성은 씬 단위" 규칙(docs/CLAUDE.md 2번)의 예외다. 영상용 음성은 [이대로 만들기]에서 씬 단위로 다시 만든다.
- 목소리·설정·발음 사전(용어집 포함)은 영상과 같다: 음성 글자와 TTS 옵션을 영상 씬 음성과 같은 함수(pipeline.scene.speech_request)로 만든다.
  앞뒤 문장(previous_text/next_text)은 넘기지 않는다 (과금·캐시를 확인한 뒤 정한다, docs/scene_edit/README.md).
- mock 작업: MockTTS (외부 호출 없음, 사용량 차감 없음).
- 진짜 음성 작업 (WEB_REAL_AUTO 가 켜진 서버만, 대본 수정과 같은 조건): 같은 글이 TTS 캐시에 있으면 호출 없이 돌려주고 차감하지 않는다.
  없으면 작업당 미리듣기 글자 상한(SPEAK_MAX_CHARS_PER_JOB, 0 이면 제한 없음)을 확인하고 하루 카운터에 "<작업>:say:<무작위>" 로 예약한 뒤 부른다.
  요청을 보내기 전에 실패하면 환불, 보낸 뒤 실패는 환불하지 않는다 (대본 수정과 같다). 작업당 수정 횟수(REAL_EDIT_MAX_COUNT)에는 세지 않는다.
- 요청 본문의 문장은 응답·로그·기록 파일에 남기지 않는다 (기록은 글자 수만).
"""

import json
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path

from api import real_run
from api import scene_edit as se
from api.jobs import JobManager, read_json, write_json_atomic
from api.uploads import ApiError
from media.cues import CueMarkerError
from media.speech import PronunciationError, job_lexicon
from pipeline.scene import audio_ext, speech_request
from providers.tts.elevenlabs import DEFAULT_MODEL, DEFAULT_OUTPUT_FORMAT, is_cached
from providers.tts.mock import MockTTS

MAX_TEXT_CHARS = 200  # 문장 하나 (대본 규칙은 50자 권장. 붙여 넣은 긴 글을 막는 상한)
MAX_BODY_BYTES = MAX_TEXT_CHARS * 4 + 256
USAGE_NAME = "speak_usage.json"  # 작업 폴더: 진짜 음성 미리듣기로 새로 부른 글자 합계 (작업당 상한용)
MEDIA_TYPES = {"mp3": "audio/mpeg", "wav": "audio/wav"}
_usage_lock = threading.Lock()


@dataclass
class Spoken:
    audio: bytes
    media_type: str
    mode: str  # mock | real
    cached: bool  # 진짜 음성이 캐시에서 나왔는지 (mock 은 늘 False)


def parse_text(raw: bytes) -> str:
    """요청 본문 {"text": 문자열}. 다른 필드·빈 문장·강조 표시({{e1}})는 bad_request, 너무 길면 speak_too_long."""
    if len(raw) > MAX_BODY_BYTES:
        raise ApiError("speak_too_long")
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ApiError("bad_request") from None
    if not isinstance(body, dict) or set(body) != {"text"} or not isinstance(body["text"], str):
        raise ApiError("bad_request")
    text = body["text"].strip()  # 안쪽 공백은 그대로 (영상 음성과 같은 글이면 같은 요청이 되게. 정리는 화면이 한다)
    if not text or "{{" in text or "}}" in text:
        raise ApiError("bad_request")
    if len(text) > MAX_TEXT_CHARS:
        raise ApiError("speak_too_long")
    return text


def _spent(job_dir: Path) -> int:
    v = (read_json(job_dir / USAGE_NAME) or {}).get("chars")
    return v if isinstance(v, int) and v >= 0 else 0


def _add_spent(job_dir: Path, chars: int) -> None:
    with _usage_lock:
        write_json_atomic(job_dir / USAGE_NAME, {"chars": _spent(job_dir) + chars})


def speak(job_id: str, n: str, text: str, manager: JobManager, usage: real_run.Usage) -> Spoken:
    store, settings = manager.store, manager.settings
    job_dir = store.job_dir(job_id)
    se.require_editable(store, job_dir, settings.real_auto_enabled())
    rd, cur, cur_in = se._scene_files(store, job_dir)
    se.pick(n, cur, cur_in)  # 없는 씬 번호는 scene_out_of_range
    voice = se.real_voice(store, job_dir)
    try:
        _, sp, opts = speech_request(text, "real" if voice else "mock", job_lexicon(rd.out))
    except (CueMarkerError, PronunciationError):
        raise ApiError("bad_request") from None
    speech = sp.text
    if not voice:
        res = MockTTS().synthesize(speech, "mock", {})
        return Spoken(res.audio_bytes, MEDIA_TYPES[audio_ext(res.audio_bytes)], "mock", False)

    deck, _ = real_run.load_real_settings()  # 키·보이스가 없으면 real_not_configured (호출 0회)
    provider = (manager.tts_fn or real_run.make_real_tts)(deck)
    cached = is_cached(speech, voice, model_id=getattr(provider, "model_id", DEFAULT_MODEL),
                       output_format=getattr(provider, "output_format", DEFAULT_OUTPUT_FORMAT), settings=opts,
                       cache_dir=getattr(provider, "cache_dir", None))  # fmt: skip
    chars = 0 if cached else len(speech)
    cap = settings.speak_max_chars_per_job
    if chars and cap > 0 and _spent(job_dir) + chars > cap:
        raise ApiError("speak_limit_exceeded")
    hold = None
    if chars:
        day = usage.day()
        key = f"{job_id}:say:{uuid.uuid4().hex[:8]}"  # 시작 횟수·수정 횟수에는 세지 않는다 (":" 가 든 키)
        usage.reserve(key, chars, settings.real_daily_chars, day)  # 하루 상한을 넘으면 estimate_exceeded (호출 0회)
        hold = (key, day)
    tts = real_run.BudgetedTTS(provider, chars)
    try:
        res = tts.synthesize(speech, voice, opts)
        ext = audio_ext(res.audio_bytes)
    except Exception as e:  # noqa: BLE001  (provider·형식 오류 종류가 여러 가지다. 내용은 내보내지 않는다)
        if hold and not tts.started:
            usage.release(*hold)
        if tts.started:
            _add_spent(job_dir, chars)
        se.log.warning("미리듣기 음성 실패: %s", type(e).__name__)
        raise ApiError("speak_failed") from None
    if tts.started:
        _add_spent(job_dir, chars)
    return Spoken(res.audio_bytes, MEDIA_TYPES[ext], "real", not tts.started)

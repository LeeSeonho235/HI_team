"""ElevenLabs 요청 옵션: 설정(Settings) -> synthesize(settings) dict.

설정을 하나도 안 바꾸면 빈 dict 가 나와 요청 본문과 캐시 키가 예전과 같다.
앞뒤 글 전달(previous_text, next_text)은 공식 문서(text-to-speech convert-with-timestamps, 확인 2026-10-24)의
요청 본문 필드다. previous_request_ids 는 응답 헤더의 request-id 가 필요해서 쓰지 않는다.
"""

from core.config import Settings

_VOICE_FIELDS = {
    "stability": "elevenlabs_stability",
    "similarity_boost": "elevenlabs_similarity_boost",
    "style": "elevenlabs_style",
    "speed": "elevenlabs_speed",
    "use_speaker_boost": "elevenlabs_use_speaker_boost",
}


def voice_settings(settings: Settings) -> dict:
    """값이 정해진 항목만 (None 은 뺀다)."""
    return {k: getattr(settings, attr) for k, attr in _VOICE_FIELDS.items() if getattr(settings, attr) is not None}


def context_texts(prev: str | None, nxt: str | None, chars: int) -> dict:
    """앞 씬 끝 chars 자, 뒤 씬 앞 chars 자. chars<=0 이면 {} (끔)."""
    if chars <= 0:
        return {}
    out: dict = {}
    if prev:
        out["previous_text"] = prev[-chars:]
    if nxt:
        out["next_text"] = nxt[:chars]
    return out


def tts_settings(settings: Settings, prev: str | None = None, nxt: str | None = None) -> dict:
    return {**voice_settings(settings), **context_texts(prev, nxt, settings.elevenlabs_context_chars)}


def fingerprint(settings: Settings, mode: str) -> str:
    """단계 캐시 키에 덧붙일 값. real 이 아니거나 설정이 기본이면 "" (키가 예전과 같다)."""
    if mode != "real":
        return ""
    parts = dict(voice_settings(settings))
    if settings.elevenlabs_context_chars > 0:
        parts["context_chars"] = settings.elevenlabs_context_chars
    if settings.elevenlabs_model_id != "eleven_multilingual_v2":
        parts["model_id"] = settings.elevenlabs_model_id
    return ",".join(f"{k}={parts[k]}" for k in sorted(parts))

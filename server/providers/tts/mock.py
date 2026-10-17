import io
import wave

from providers.base import CharTimestamp, TTSResult

# 한국어 분당 약 330자 (CLAUDE.md: 300~350자)
SEC_PER_CHAR = 0.18
_SAMPLE_RATE = 8000


def _silent_wav(duration_sec: float) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(_SAMPLE_RATE)
        w.writeframes(b"\x00\x00" * round(duration_sec * _SAMPLE_RATE))
    return buf.getvalue()


class MockTTS:
    """무음 WAV + 글자 수 기반 가짜 문자 타임스탬프. 결정적, 비용 0.

    큐 마커가 이미 제거된 텍스트를 받는다고 가정한다.
    """

    def synthesize(self, text: str, voice_id: str, settings: dict) -> TTSResult:
        stamps = [
            CharTimestamp(char=ch, start=i * SEC_PER_CHAR, end=(i + 1) * SEC_PER_CHAR)
            for i, ch in enumerate(text)
        ]
        duration = len(text) * SEC_PER_CHAR
        return TTSResult(
            audio_bytes=_silent_wav(duration),
            duration_sec=duration,
            char_timestamps=stamps,
            cost_usd=0.0,
        )

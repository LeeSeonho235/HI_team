"""ElevenLabs TTS (Architecture 11장). 공식 문서 확인 2026-10-17.

POST https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/with-timestamps
헤더 xi-api-key, 응답 {audio_base64, alignment, normalized_alignment}.

안전장치: 글자 수 상한 → 디스크 캐시 → (미스일 때만) 호출 → 비용 로그.
API 키는 어떤 예외·로그에도 넣지 않는다.
"""

import base64
import hashlib
import json
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

from pydantic import SecretStr

from core.config import REPO_ROOT, clean_base_url, get_settings
from media import cost_log
from providers.base import CharTimestamp, TTSResult

BASE_URL = "https://api.elevenlabs.io"
DEFAULT_MODEL = "eleven_multilingual_v2"
DEFAULT_OUTPUT_FORMAT = "mp3_44100_128"
DEFAULT_CACHE_DIR = REPO_ROOT / "tmp" / "tts_cache"

# 공식 요금 페이지 기준 USD/글자 (2026-10-17). 추정치. 모르는 모델은 비싼 쪽으로 가정.
PRICE_PER_CHAR = {
    "eleven_multilingual_v2": 0.00008,
    "eleven_v3": 0.00008,
    "eleven_flash_v2_5": 0.00004,
}
_FALLBACK_PRICE = 0.00008

_VOICE_SETTING_KEYS = ("stability", "similarity_boost", "style", "speed", "use_speaker_boost")
_CONTEXT_KEYS = ("previous_text", "next_text")  # 본문 최상위 필드 (캐시 키에도 들어간다)

# (url, headers, body) -> (status, response_bytes)
HttpPost = Callable[[str, dict, bytes], tuple[int, bytes]]


class TTSError(RuntimeError):
    """호출 실패 (키 값은 절대 포함하지 않는다)."""


class TTSLimitError(TTSError):
    """글자 수 상한 초과. 호출하지 않았다."""


class TTSConfigError(TTSError):
    """설정 누락 (예: API 키 없음)."""


def estimate_cost(chars: int, model_id: str) -> float:
    return chars * PRICE_PER_CHAR.get(model_id, _FALLBACK_PRICE)


def request_body(text: str, settings: dict, model_id: str) -> dict:
    body: dict = {"text": text, "model_id": settings.get("model_id", model_id)}
    vs = {k: settings[k] for k in _VOICE_SETTING_KEYS if k in settings}
    if vs:
        body["voice_settings"] = vs
    for k in _CONTEXT_KEYS:
        if settings.get(k):
            body[k] = settings[k]
    return body


def cache_key(voice_id: str, body: dict, output_format: str) -> str:
    payload = json.dumps({"voice": voice_id, "body": body, "fmt": output_format}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def is_cached(
    text: str, voice_id: str, *, model_id: str = DEFAULT_MODEL, output_format: str = DEFAULT_OUTPUT_FORMAT,
    settings: dict | None = None, cache_dir: Path | None = None,
) -> bool:
    """호출 없이(키 없이) 디스크 캐시 적중 여부만 본다. synthesize 와 같은 키."""
    key = cache_key(voice_id, request_body(text, settings or {}, model_id), output_format)
    d = cache_dir or DEFAULT_CACHE_DIR
    return (d / f"{key}.json").exists() and (d / f"{key}.mp3").exists()


def _urllib_post(url: str, headers: dict, body: bytes) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise TTSError(f"network error: {type(e).__name__}") from None


def _mp3_duration(audio: bytes, output_format: str) -> float | None:
    """mp3_<rate>_<kbps> 에서 비트레이트로 길이 추정. 알 수 없으면 None."""
    parts = output_format.split("_")
    if parts[0] == "mp3" and len(parts) == 3 and parts[2].isdigit():
        return len(audio) * 8 / (int(parts[2]) * 1000)
    return None


class ElevenLabsTTS:
    def __init__(
        self,
        api_key: SecretStr | str | None,
        *,
        max_chars: int = 500,
        model_id: str = DEFAULT_MODEL,
        output_format: str = DEFAULT_OUTPUT_FORMAT,
        cache_dir: Path | None = None,
        cost_log_path: Path | None = None,
        http_post: HttpPost | None = None,
        base_url: str | None = None,
    ) -> None:
        if isinstance(api_key, SecretStr):
            api_key = api_key.get_secret_value()
        if not api_key:
            raise TTSConfigError(
                "ElevenLabs API 키가 없습니다. 환경변수 ELEVENLABS_API_KEY 또는 루트 .env에 설정하세요."
            )
        self._api_key = api_key
        self.max_chars = max_chars
        self.model_id = model_id
        self.output_format = output_format
        self.cache_dir = cache_dir or DEFAULT_CACHE_DIR
        self.cost_log_path = cost_log_path
        self._post = http_post or _urllib_post
        try:  # 주소: 인자 > 설정(ELEVENLABS_BASE_URL) > 기본. 설정이 없으면 예전과 같은 주소다 (캐시 키에는 넣지 않는다: 같은 요청이면 같은 소리)
            self.base_url = clean_base_url(base_url if base_url is not None else get_settings().elevenlabs_base_url, BASE_URL)
        except ValueError as e:
            raise TTSConfigError(f"ELEVENLABS_BASE_URL: {e}") from None
        # 마지막 호출 정보 (CLI 출력용)
        self.last_cached: bool | None = None
        self.last_duration_estimated: bool = False

    def __repr__(self) -> str:
        return f"ElevenLabsTTS(model_id={self.model_id!r}, max_chars={self.max_chars})"

    # --- 내부 ---------------------------------------------------------------
    def _body(self, text: str, settings: dict) -> dict:
        return request_body(text, settings, self.model_id)

    def _cache_key(self, voice_id: str, body: dict) -> str:
        return cache_key(voice_id, body, self.output_format)

    def _scrub(self, text: str) -> str:
        return text.replace(self._api_key, "***")[:200]

    def _log(self, chars: int, cached: bool, status: int | str, model_id: str) -> None:
        cost = 0.0 if cached else estimate_cost(chars, model_id)
        cost_log.log_call(
            provider="elevenlabs",
            chars=chars,
            cached=cached,
            status=status,
            cost_usd_estimate=cost,
            path=self.cost_log_path,
        )

    # --- TTSProvider --------------------------------------------------------
    def synthesize(self, text: str, voice_id: str, settings: dict) -> TTSResult:
        chars = len(text)
        if chars > self.max_chars:
            raise TTSLimitError(
                f"글자 수 {chars}자가 상한 {self.max_chars}자를 넘어 호출하지 않았습니다 (TTS_MAX_CHARS로 변경)"
            )
        if chars == 0:
            raise TTSError("빈 텍스트는 호출하지 않습니다")

        body = self._body(text, settings)
        model_id = body["model_id"]
        key = self._cache_key(voice_id, body)
        meta_path = self.cache_dir / f"{key}.json"
        audio_path = self.cache_dir / f"{key}.mp3"

        if meta_path.exists() and audio_path.exists():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            stamps = (
                [CharTimestamp(c, s, e) for c, s, e in meta["char_timestamps"]]
                if meta["char_timestamps"] is not None
                else None
            )
            self.last_cached = True
            self.last_duration_estimated = meta["duration_estimated"]
            self._log(chars, True, "cache", model_id)
            return TTSResult(audio_path.read_bytes(), meta["duration_sec"], stamps, 0.0)

        url = f"{self.base_url}/v1/text-to-speech/{voice_id}/with-timestamps?output_format={self.output_format}"
        headers = {"xi-api-key": self._api_key, "Content-Type": "application/json"}
        try:
            status, raw = self._post(url, headers, json.dumps(body, ensure_ascii=False).encode("utf-8"))
        except TTSError:
            self._log(chars, False, "network_error", model_id)
            raise
        self._log(chars, False, status, model_id)
        if status != 200:
            raise TTSError(f"ElevenLabs 응답 오류 {status}: {self._scrub(raw.decode('utf-8', 'replace'))}")

        try:
            data = json.loads(raw)
            audio = base64.b64decode(data["audio_base64"])
        except (ValueError, KeyError, TypeError):
            raise TTSError("ElevenLabs 응답 형식이 예상과 다릅니다") from None

        # 원문 기준 alignment 만 사용 (큐는 원문 글자 위치 기준). 없으면 None.
        stamps = None
        al = data.get("alignment")
        if al:
            try:
                stamps = [
                    CharTimestamp(c, float(s), float(e))
                    for c, s, e in zip(
                        al["characters"],
                        al["character_start_times_seconds"],
                        al["character_end_times_seconds"],
                        strict=True,
                    )
                ]
            except (ValueError, KeyError, TypeError):
                stamps = None

        if stamps:
            duration, estimated = stamps[-1].end, False
        else:
            duration = _mp3_duration(audio, self.output_format)
            estimated = True
            if duration is None:
                duration = 0.0
        cost = estimate_cost(chars, model_id)

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        audio_path.write_bytes(audio)
        meta_path.write_text(
            json.dumps(
                {
                    "duration_sec": duration,
                    "duration_estimated": estimated,
                    "char_timestamps": [[s.char, s.start, s.end] for s in stamps] if stamps else None,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        self.last_cached = False
        self.last_duration_estimated = estimated
        return TTSResult(audio, duration, stamps, cost)

"""AI 도우미용 LLM provider (OpenRouter 경유). 기존 ClaudeLLM 은 건드리지 않고 같은 generate_json 모양만 맞춘다.

POST https://openrouter.ai/api/v1/chat/completions (OpenAI 호환 형식). 헤더 Authorization: Bearer <키>.
응답 {choices: [{message: {content}, finish_reason}], usage: {prompt_tokens, completion_tokens, cost?}}.
※ 요청·응답 형식은 외부 문서를 조회하지 않고 일반적인 형식으로 작성했다. 실제 호출 확인은 키를 넣은 뒤 사람이 한다.

안전장치: 입력 글자 수 상한 → (캐시 없음: 사용자 요청마다 다르다) 호출 → 비용 로그.
이미지는 기본으로 보내지 않는다 (allow_images=True 일 때만 jpeg·png 한 장 이상을 data URL 로 보낸다. 도우미 factory 만 켠다).
이미지 입력 토큰은 응답의 usage 에 이미 들어 있어 그대로 비용 로그에 남고, 로그에는 이미지가 있었다는 표시(price_note)만 덧붙인다.
- API 키는 어떤 예외·로그에도 넣지 않는다 (sk-or- 형태 문자열도 가린다).
- 잘림(finish_reason=length)은 오류. 다시 부르지 않는다.
- 오류 메시지는 서버 로그용이다. 사용자 화면에 나가는 문구는 api/scene_assist.py 가 따로 일반 문구로 바꾼다.
"""

import base64
import json
import re
from collections.abc import Callable
from pathlib import Path

from pydantic import SecretStr

from core.config import clean_base_url, get_settings
from media import cost_log
from providers.base import T
from providers.llm.claude import (
    LLMConfigError,
    LLMError,
    LLMLimitError,
    LLMResponseError,
    LLMTruncatedError,
    _strip_fence,
    _urllib_post,
)

BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "anthropic/claude-haiku-5.5"  # 추정한 이름. 실제 모델 ID 는 ASSIST_LLM_MODEL 로 확인해서 바꾼다
DEFAULT_TIMEOUT_S = 60.0

# 요금표를 모르는 모델은 응답의 usage.cost(있으면)를 쓰고, 없으면 null 로 기록한다
PRICE_PER_MTOK: dict[str, tuple[float, float]] = {}

MAX_IMAGES = 1
MAX_IMAGE_BYTES = 2 << 20  # 보내기 전에 서버가 줄인 작은 사진만 (원본 크기는 받지 않는다)
_IMAGE_TYPES = {".jpg": ("image/jpeg", b"\xff\xd8\xff"), ".jpeg": ("image/jpeg", b"\xff\xd8\xff"), ".png": ("image/png", b"\x89PNG\r\n\x1a\n")}

HttpPost = Callable[..., tuple[int, bytes]]
_KEY_LIKE = re.compile(r"sk-or-[A-Za-z0-9_\-]+")
_SAFE_TYPE = re.compile(r"[A-Za-z_]{1,40}")


class OpenRouterLLM:
    def __init__(
        self,
        api_key: SecretStr | str | None,
        *,
        model: str = DEFAULT_MODEL,
        max_tokens: int = 1500,
        max_input_chars: int = 6000,
        cost_log_path=None,
        http_post: HttpPost | None = None,
        allow_images: bool = False,
        base_url: str | None = None,
    ) -> None:
        if isinstance(api_key, SecretStr):
            api_key = api_key.get_secret_value()
        if not api_key or not api_key.strip():
            raise LLMConfigError("도우미 API 키가 없습니다 (OPENROUTER_API_KEY)")
        if not model or not model.strip():
            raise LLMConfigError("도우미 모델 이름이 비었습니다 (ASSIST_LLM_MODEL)")
        if max_tokens <= 0 or max_input_chars <= 0:
            raise LLMConfigError("max_tokens 와 max_input_chars 는 0보다 커야 합니다")
        self._api_key = api_key.strip()
        self.model = model.strip()
        self.max_tokens = max_tokens
        self.max_input_chars = max_input_chars
        self.cost_log_path = cost_log_path
        self.allow_images = allow_images
        self._post = http_post or _urllib_post
        try:  # 주소: 인자 > 설정(OPENROUTER_BASE_URL) > 기본. 설정이 없으면 예전과 같은 주소다
            self.base_url = clean_base_url(base_url if base_url is not None else get_settings().openrouter_base_url, BASE_URL)
        except ValueError as e:
            raise LLMConfigError(f"OPENROUTER_BASE_URL: {e}") from None
        self.last_cached: bool | None = False

    def __repr__(self) -> str:
        return f"OpenRouterLLM(model={self.model!r}, max_tokens={self.max_tokens})"

    def _scrub(self, text: str) -> str:
        return _KEY_LIKE.sub("sk-or-***", text.replace(self._api_key, "***"))[:200]

    def _log(self, usage: tuple[int, int], status: int | str, cost: float | None, error_type: str | None = None, with_image: bool = False) -> None:
        inp, out = usage
        if cost is None:
            price = PRICE_PER_MTOK.get(self.model)
            cost = None if price is None else (inp * price[0] + out * price[1]) / 1_000_000
        cost_log.log_llm_call(
            provider="openrouter", model=self.model, input_tokens=inp, output_tokens=out, cached=False,
            status=status, cost_usd_estimate=cost, error_type=error_type, path=self.cost_log_path,
            **({"price_note": "image_input"} if with_image else {}),
        )  # fmt: skip

    def _image_parts(self, images: list[str]) -> list[dict]:
        """경로 -> data URL 이미지 조각. 호출 전에 장수·확장자·시그니처·크기를 검사한다 (경로는 오류에 넣지 않는다)."""
        if len(images) > MAX_IMAGES:
            raise LLMConfigError(f"이미지 {len(images)}장이 상한 {MAX_IMAGES}장을 넘어 호출하지 않았습니다")
        parts = []
        for n, item in enumerate(images, 1):
            path = Path(item)
            try:
                raw = path.read_bytes()
            except (OSError, TypeError):
                raise LLMConfigError(f"이미지 {n}번을 읽을 수 없습니다") from None
            kind = _IMAGE_TYPES.get(path.suffix.lower())
            if kind is None or not raw.startswith(kind[1]):
                raise LLMConfigError(f"이미지 {n}번은 jpeg 또는 png 가 아닙니다")
            if len(raw) > MAX_IMAGE_BYTES:
                raise LLMConfigError(f"이미지 {n}번이 크기 상한 {MAX_IMAGE_BYTES}바이트를 넘어 호출하지 않았습니다")
            parts.append({"type": "image_url", "image_url": {"url": f"data:{kind[0]};base64,{base64.b64encode(raw).decode('ascii')}"}})
        return parts

    def generate_json(
        self,
        system: str,
        prompt: str,
        schema: type[T],
        images: list[str] | None = None,
        timeout: float | None = None,
    ) -> T:
        if images and not self.allow_images:
            raise LLMConfigError("이 provider 는 이미지를 보내지 않습니다")
        parts = self._image_parts(images) if images else []
        chars = len(system) + len(prompt)
        if chars > self.max_input_chars:
            raise LLMLimitError(f"입력 {chars}자가 상한 {self.max_input_chars}자를 넘어 호출하지 않았습니다 (ASSIST_MAX_INPUT_CHARS)")
        body = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": [*parts, {"type": "text", "text": prompt}] if parts else prompt}],
        }
        headers = {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}
        url, payload = f"{self.base_url}/chat/completions", json.dumps(body, ensure_ascii=False).encode("utf-8")
        try:
            status, raw = self._post(url, headers, payload, timeout=timeout or DEFAULT_TIMEOUT_S)
        except LLMError:
            self._log((0, 0), "network_error", None, with_image=bool(parts))
            raise
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            data = {}
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        tokens = (int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))
        raw_cost = usage.get("cost")
        cost = float(raw_cost) if isinstance(raw_cost, int | float) and not isinstance(raw_cost, bool) else None

        if status != 200:
            err = data.get("error") if isinstance(data.get("error"), dict) else {}
            raw_type = err.get("type") or err.get("code")
            error_type = raw_type if isinstance(raw_type, str) and _SAFE_TYPE.fullmatch(raw_type) else None
            self._log(tokens, status, cost, error_type, bool(parts))
            message = err.get("message") if isinstance(err.get("message"), str) else ""
            raise LLMError(f"도우미 응답 오류 {status} {self._scrub(message)}", status=status, error_type=error_type)
        self._log(tokens, status, cost, with_image=bool(parts))

        choices = data.get("choices")
        first = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else None
        if first is None:
            raise LLMResponseError("도우미 응답 형식이 예상과 다릅니다")
        if first.get("finish_reason") == "length":
            raise LLMTruncatedError(f"응답이 max_tokens({self.max_tokens})에서 잘렸습니다. 다시 부르지 않습니다 (ASSIST_MAX_TOKENS)")
        message = first.get("message")
        text = message.get("content") if isinstance(message, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise LLMResponseError("도우미 응답이 비어 있습니다")
        try:
            return schema.model_validate(json.loads(_strip_fence(text)))
        except ValueError:  # ValidationError 도 ValueError 의 하위 클래스다
            raise LLMResponseError(f"응답이 {schema.__name__} 형식의 JSON이 아닙니다") from None

"""Claude LLM (Architecture 11-2장). 공식 문서 확인 2026-10-17.

POST https://api.anthropic.com/v1/messages
헤더 x-api-key, anthropic-version: 2023-06-01, content-type: application/json.
응답 {content: [{type: "text", text}, ...], usage: {input_tokens, output_tokens}, stop_reason}.

안전장치: 모델 표 확인 → 입력 글자 수 상한 → 디스크 캐시 → (미스일 때만) 호출 → 비용 로그.
- thinking 은 max_tokens 에 포함되므로 모델별 표(THINKING_BY_MODEL)대로 끈다.
  표에 없는 모델(thinking 을 끌 수 없는 Opus/Fable 포함)은 호출하지 않고 설정 오류.
- 잘림(stop_reason=max_tokens)은 오류. max_tokens 를 올려 다시 부르지 않는다.
- 구조화 출력 기능은 쓰지 않는다. JSON 은 프롬프트로 요청하고 스키마로 직접 검증한다.
- API 키는 어떤 예외·로그에도 넣지 않는다.
"""

import hashlib
import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

from pydantic import SecretStr, ValidationError

from core.config import REPO_ROOT
from media import cost_log
from providers.base import T

BASE_URL = "https://api.anthropic.com"
API_VERSION = "2023-06-01"
DEFAULT_MODEL = "claude-haiku-5-5"
DEFAULT_CACHE_DIR = REPO_ROOT / "tmp" / "llm_cache"

# 모델별 thinking 설정 (공식 문서 확인 2026-10-17). thinking 토큰은 max_tokens 를 쓰므로 끈다.
# Haiku 5.5 는 disabled 를 받고, Sonnet 5.5 는 disabled 가 400 이라 between_tools 를 써야 한다.
# Opus 5.5 / Fable 5.1 은 thinking 을 끌 수 없어 지원하지 않는다.
THINKING_BY_MODEL: dict[str, dict] = {
    "claude-haiku-5-5": {"type": "disabled"},
    "claude-sonnet-5-5": {"type": "between_tools"},
}
SUPPORTED_MODELS = tuple(THINKING_BY_MODEL)

# 공식 모델 페이지 기준 USD / 백만 토큰 (입력, 출력). 추정치.
# Haiku 는 "From $0.10 / $0.50" 로 표기돼 최저가일 수 있음 → 실제 청구는 더 높을 수 있다.
PRICE_PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.0, 10.0),
}
PRICE_NOTES: dict[str, str] = {"claude-haiku-5-5": "from-price, lower bound"}

# (url, headers, body) -> (status, response_bytes)
HttpPost = Callable[[str, dict, bytes], tuple[int, bytes]]


class LLMError(RuntimeError):
    """호출 실패 (키 값은 절대 포함하지 않는다).

    API 오류면 status / error_type / request_id 를 가진다. 셋 다 짧은 식별자라 파일에 남겨도 안전하다.
    메시지 원문(error.message)은 예외 문자열에만 있고 파일에는 쓰지 않는다.
    """

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        error_type: str | None = None,
        request_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.error_type = error_type
        self.request_id = request_id


class LLMConfigError(LLMError):
    """설정 오류 (키 없음, 지원하지 않는 모델). 호출하지 않았다."""


class LLMLimitError(LLMError):
    """입력 글자 수 상한 초과. 호출하지 않았다."""


class LLMTruncatedError(LLMError):
    """stop_reason=max_tokens. 재호출하지 않는다."""


class LLMResponseError(LLMError):
    """응답은 왔지만 JSON 이 아니거나 스키마에 맞지 않음."""


def estimate_cost(input_tokens: int, output_tokens: int, model: str) -> float | None:
    price = PRICE_PER_MTOK.get(model)
    if price is None:
        return None
    return (input_tokens * price[0] + output_tokens * price[1]) / 1_000_000


def _urllib_post(url: str, headers: dict, body: bytes) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise LLMError(f"network error: {type(e).__name__}") from None


_KEY_LIKE = re.compile(r"sk-ant-[A-Za-z0-9_\-]+")
_SAFE_TYPE = re.compile(r"[a-z_]{1,40}")
_SAFE_REQUEST_ID = re.compile(r"req_[A-Za-z0-9]{1,64}")
_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)


def _strip_fence(text: str) -> str:
    m = _FENCE.match(text)
    return m.group(1) if m else text.strip()


class ClaudeLLM:
    def __init__(
        self,
        api_key: SecretStr | str | None,
        *,
        model: str = DEFAULT_MODEL,
        max_tokens: int = 600,
        max_input_chars: int = 4000,
        cache_dir: Path | None = None,
        cost_log_path: Path | None = None,
        http_post: HttpPost | None = None,
    ) -> None:
        if model not in THINKING_BY_MODEL:
            raise LLMConfigError(
                f"지원하지 않는 모델 {model!r}. thinking 을 끌 수 있는 모델만 쓸 수 있습니다: "
                + ", ".join(SUPPORTED_MODELS)
            )
        if isinstance(api_key, SecretStr):
            api_key = api_key.get_secret_value()
        if not api_key:
            raise LLMConfigError(
                "Anthropic API 키가 없습니다. 환경변수 ANTHROPIC_API_KEY 또는 루트 .env에 설정하세요."
            )
        if max_tokens <= 0 or max_input_chars <= 0:
            raise LLMConfigError("max_tokens 와 max_input_chars 는 0보다 커야 합니다")
        self._api_key = api_key
        self.model = model
        self.max_tokens = max_tokens
        self.max_input_chars = max_input_chars
        self.cache_dir = cache_dir or DEFAULT_CACHE_DIR
        self.cost_log_path = cost_log_path
        self._post = http_post or _urllib_post
        self.last_cached: bool | None = None

    def __repr__(self) -> str:
        return f"ClaudeLLM(model={self.model!r}, max_tokens={self.max_tokens})"

    # --- 내부 ---------------------------------------------------------------
    def _body(self, system: str, prompt: str) -> dict:
        return {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "thinking": dict(THINKING_BY_MODEL[self.model]),
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
        }

    @staticmethod
    def _cache_key(body: dict, schema_name: str) -> str:
        payload = json.dumps({"body": body, "schema": schema_name}, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _scrub(self, text: str) -> str:
        """키와 키 형태(sk-ant-...) 문자열을 가리고 앞 200자만 남긴다."""
        return _KEY_LIKE.sub("sk-ant-***", text.replace(self._api_key, "***"))[:200]

    def _log(
        self,
        usage: tuple[int, int],
        cached: bool,
        status: int | str,
        error_type: str | None = None,
        request_id: str | None = None,
    ) -> None:
        inp, out = usage
        cost = 0.0 if cached else estimate_cost(inp, out, self.model)
        cost_log.log_llm_call(
            provider="anthropic",
            model=self.model,
            input_tokens=inp,
            output_tokens=out,
            cached=cached,
            status=status,
            cost_usd_estimate=cost,
            price_note=PRICE_NOTES.get(self.model),
            error_type=error_type,
            request_id=request_id,
            path=self.cost_log_path,
        )

    def _validate(self, text: str, schema: type[T]) -> T:
        try:
            return schema.model_validate(json.loads(_strip_fence(text)))
        except (ValueError, ValidationError):
            raise LLMResponseError(f"응답이 {schema.__name__} 형식의 JSON이 아닙니다") from None

    # --- LLMProvider --------------------------------------------------------
    def generate_json(
        self,
        system: str,
        prompt: str,
        schema: type[T],
        images: list[str] | None = None,
    ) -> T:
        if images:
            raise LLMError("ClaudeLLM 은 아직 이미지 입력을 지원하지 않습니다")
        chars = len(system) + len(prompt)
        if chars > self.max_input_chars:
            raise LLMLimitError(
                f"입력 {chars}자가 상한 {self.max_input_chars}자를 넘어 호출하지 않았습니다 "
                "(LLM_MAX_INPUT_CHARS로 변경)"
            )

        body = self._body(system, prompt)
        key = self._cache_key(body, schema.__name__)
        cache_path = self.cache_dir / f"{key}.json"
        if cache_path.exists():
            try:
                cached_text = json.loads(cache_path.read_text(encoding="utf-8"))["text"]
                result = self._validate(cached_text, schema)
            except (ValueError, KeyError, TypeError, LLMResponseError):
                result = None  # 깨진 캐시는 무시하고 다시 호출
            if result is not None:
                self.last_cached = True
                self._log((0, 0), True, "cache")
                return result

        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": API_VERSION,
            "content-type": "application/json",
        }
        try:
            status, raw = self._post(
                f"{BASE_URL}/v1/messages", headers, json.dumps(body, ensure_ascii=False).encode("utf-8")
            )
        except LLMError:
            self._log((0, 0), False, "network_error")
            raise
        self.last_cached = False

        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            data = {}

        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        tokens = (int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0))

        if status != 200:
            err = data.get("error") if isinstance(data.get("error"), dict) else {}
            raw_type, raw_id = err.get("type"), data.get("request_id")
            error_type = raw_type if isinstance(raw_type, str) and _SAFE_TYPE.fullmatch(raw_type) else None
            request_id = raw_id if isinstance(raw_id, str) and _SAFE_REQUEST_ID.fullmatch(raw_id) else None
            self._log(tokens, False, status, error_type, request_id)
            message = err.get("message") if isinstance(err.get("message"), str) else ""
            detail = self._scrub(f"{error_type or 'unknown'}: {message}")
            raise LLMError(
                f"Claude 응답 오류 {status} {detail}",
                status=status,
                error_type=error_type,
                request_id=request_id,
            )
        self._log(tokens, False, status)

        stop = data.get("stop_reason")
        if stop == "max_tokens":
            raise LLMTruncatedError(
                f"응답이 max_tokens({self.max_tokens})에서 잘렸습니다. 자동으로 다시 호출하지 않습니다 "
                "(LLM_MAX_TOKENS를 직접 조정하세요)"
            )
        if stop != "end_turn":
            raise LLMError(f"예상하지 못한 stop_reason: {stop!r}")

        blocks = data.get("content")
        if not isinstance(blocks, list):
            raise LLMResponseError("Claude 응답 형식이 예상과 다릅니다")
        text = "".join(
            b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"
        )
        result = self._validate(text, schema)

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps({"text": text}, ensure_ascii=False), encoding="utf-8")
        return result

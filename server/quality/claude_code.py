"""Claude Code CLI(`claude -p`)를 LLMProvider 로 쓴다. API 키를 쓰지 않는다 (Claude Code 로그인 사용량).

같은 환경을 위해:
- 시스템 프롬프트를 --system-prompt 로 통째로 바꾸고, 도구·설정·MCP 를 모두 끈다.
- 빈 임시 폴더에서 실행해 CLAUDE.md, 메모리가 끼어들지 않게 한다.
- ANTHROPIC_API_KEY 를 환경에서 지운다 (있으면 CLI 가 API 과금으로 바뀔 수 있다).
- thinking 을 끈다 (파이프라인 ClaudeLLM 과 같은 조건). MAX_THINKING_TOKENS=0 만으로는 안 꺼져(실측 6~12천 토큰)
  --effort low 를 기본으로 준다 (실측 thinking 0, 씬당 약 28초 -> 2초).
- CLI 는 본 호출 말고 작은 보조 호출(다른 모델)을 함께 하므로, 실제 모델은 요청한 모델이 modelUsage 에 있는지로 확인한다.
API 와 다른 점: max_tokens 를 정할 수 없고, CLI 가 붙이는 요청 형식이 다르다. eval.md 에 적는다.
"""

import json
import os
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from providers.base import T
from providers.llm.claude import LLMError, LLMResponseError, _strip_fence

MODELS = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5"}
DEFAULT_MODEL = "haiku"
EFFORTS = ("low", "medium", "high", "xhigh", "max")
DEFAULT_EFFORT = "low"
CALL_TIMEOUT_S = 300

# (argv, stdin, env, cwd) -> (종료 코드, stdout). 테스트는 가짜를 넣는다 (실제 호출 금지).
Runner = Callable[[list[str], str, dict, Path], tuple[int, str]]


def _subprocess_runner(argv: list[str], stdin: str, env: dict, cwd: Path) -> tuple[int, str]:
    try:
        p = subprocess.run(argv, input=stdin, env=env, cwd=cwd, capture_output=True, text=True, timeout=CALL_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        raise LLMError(f"claude CLI 가 {CALL_TIMEOUT_S}초 안에 끝나지 않았습니다") from None
    except FileNotFoundError:
        raise LLMError("claude CLI 를 찾을 수 없습니다 (Claude Code 설치·로그인 필요)") from None
    return p.returncode, p.stdout


def resolve_model(name: str) -> str:
    """haiku / sonnet / opus 또는 전체 모델 id. 별칭은 CLI 쪽 별칭(예: opus -> 이전 세대)을 피하려고 전체 id 로 바꾼다."""
    return MODELS.get(name, name)


@dataclass
class CallRecord:
    seconds: float
    ok: bool
    resolved_model: str | None = None  # 요청한 모델이 응답했으면 그 id, 아니면 modelUsage 의 모델들
    aux_models: list[str] = field(default_factory=list)  # CLI 가 따로 부른 보조 모델 (대본과 무관)
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    cost_usd_equiv: float | None = None  # CLI 가 알려 주는 정가 환산. 구독 사용이라 청구액이 아니다
    error: str | None = None


@dataclass
class ClaudeCodeLLM:
    model: str = DEFAULT_MODEL
    effort: str = DEFAULT_EFFORT
    runner: Runner = _subprocess_runner
    calls: list[CallRecord] = field(default_factory=list)

    @property
    def model_id(self) -> str:
        return resolve_model(self.model)

    def argv(self, system: str) -> list[str]:
        return [
            "claude", "-p",
            "--model", self.model_id,
            "--effort", self.effort,
            "--system-prompt", system,
            "--tools", "",
            "--output-format", "json",
            "--no-session-persistence",
            "--setting-sources", "",
            "--strict-mcp-config",
        ]  # fmt: skip

    @staticmethod
    def env() -> dict:
        env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
        env["MAX_THINKING_TOKENS"] = "0"
        return env

    def generate_json(self, system: str, prompt: str, schema: type[T], images: list[str] | None = None) -> T:
        if images:
            raise LLMError("ClaudeCodeLLM 은 이미지 입력을 지원하지 않습니다")
        t0 = time.monotonic()
        rec = CallRecord(seconds=0.0, ok=False)
        self.calls.append(rec)
        try:
            with tempfile.TemporaryDirectory(prefix="cc_llm_") as d:
                code, out = self.runner(self.argv(system), prompt, self.env(), Path(d))
            try:
                data = json.loads(out)
            except ValueError:
                raise LLMError(f"claude CLI 출력이 JSON 이 아닙니다 (종료 코드 {code})") from None
            usage = data.get("modelUsage") or {}
            rec.resolved_model = self.model_id if self.model_id in usage else (", ".join(usage) or None)
            rec.aux_models = [m for m in usage if m != self.model_id] if self.model_id in usage else []
            u = data.get("usage") or {}  # 본 호출의 토큰
            rec.input_tokens = int(u.get("input_tokens") or 0) + int(u.get("cache_creation_input_tokens") or 0) + int(
                u.get("cache_read_input_tokens") or 0
            )
            rec.output_tokens = int(u.get("output_tokens") or 0)
            rec.thinking_tokens = int((u.get("output_tokens_details") or {}).get("thinking_tokens") or 0)
            rec.cost_usd_equiv = data.get("total_cost_usd")
            if code != 0 or data.get("is_error"):
                raise LLMError(f"claude CLI 오류: {str(data.get('result'))[:200]}")
            try:
                result = schema.model_validate(json.loads(_strip_fence(str(data.get("result") or ""))))
            except ValueError:
                raise LLMResponseError(f"응답이 {schema.__name__} 형식의 JSON이 아닙니다") from None
            rec.ok = True
            return result
        except LLMError as e:
            rec.error = type(e).__name__
            raise
        finally:
            rec.seconds = round(time.monotonic() - t0, 2)

    def records(self) -> list[dict]:
        return [asdict(c) for c in self.calls]

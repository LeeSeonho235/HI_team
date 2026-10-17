"""외부 AI 인터페이스 (Architecture.md 11장)."""

from dataclasses import dataclass
from typing import Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class CharTimestamp:
    char: str
    start: float  # 초
    end: float


@dataclass(frozen=True)
class TTSResult:
    audio_bytes: bytes
    duration_sec: float
    char_timestamps: list[CharTimestamp] | None
    cost_usd: float


class LLMProvider(Protocol):
    def generate_json(
        self,
        system: str,
        prompt: str,
        schema: type[T],
        images: list[str] | None = None,
    ) -> T: ...


class TTSProvider(Protocol):
    def synthesize(self, text: str, voice_id: str, settings: dict) -> TTSResult: ...

from dataclasses import dataclass, field

from pydantic import BaseModel

from providers.base import T


@dataclass
class LLMCall:
    system: str
    prompt: str
    schema: type[BaseModel]
    images: list[str] | None


@dataclass
class MockLLM:
    """네트워크 호출 없음. 스키마 클래스별로 등록한 응답을 돌려준다."""

    responses: dict[type[BaseModel], BaseModel] = field(default_factory=dict)
    calls: list[LLMCall] = field(default_factory=list)

    def generate_json(
        self,
        system: str,
        prompt: str,
        schema: type[T],
        images: list[str] | None = None,
    ) -> T:
        self.calls.append(LLMCall(system, prompt, schema, images))
        try:
            return self.responses[schema]  # type: ignore[return-value]
        except KeyError:
            raise LookupError(f"MockLLM: no response registered for {schema.__name__}") from None

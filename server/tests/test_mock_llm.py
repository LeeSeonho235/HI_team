import pytest
from pydantic import BaseModel

from providers.llm.mock import MockLLM


class Out(BaseModel):
    title: str


class Other(BaseModel):
    n: int


def test_returns_registered_response_and_records_call():
    llm = MockLLM(responses={Out: Out(title="hi")})
    assert llm.generate_json("sys", "p", Out, images=["a.png"]) == Out(title="hi")
    assert llm.calls[0].images == ["a.png"]


def test_raises_when_unregistered():
    with pytest.raises(LookupError):
        MockLLM().generate_json("sys", "p", Other)

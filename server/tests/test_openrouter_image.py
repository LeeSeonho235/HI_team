"""OpenRouterLLM 의 사진 입력 (도우미 factory 만 켠다). 가짜 http_post 만 쓴다. 실제 호출 없음."""

import json

import pytest
from pydantic import BaseModel

from core.config import Settings
from providers.factory import get_assist_llm
from providers.llm.claude import LLMConfigError
from providers.llm.openrouter import OpenRouterLLM

KEY = "sk-" + "or-" + "TESTONLYFAKE1234567890"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


class Out(BaseModel):
    a: int


def make(tmp_path, seen, **kw):
    def post(url, headers, payload, timeout=None):
        seen.append(json.loads(payload))
        body = {"choices": [{"message": {"content": '{"a": 1}'}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 900, "completion_tokens": 20}}
        return 200, json.dumps(body).encode()

    return OpenRouterLLM(KEY, model="m/x", cost_log_path=tmp_path / "cost.jsonl", http_post=post, **kw)


def test_images_are_refused_unless_enabled(tmp_path):
    seen = []
    f = tmp_path / "a.png"
    f.write_bytes(PNG)
    with pytest.raises(LLMConfigError):
        make(tmp_path, seen).generate_json("s", "u", Out, images=[str(f)])
    assert seen == []  # 호출하지 않았다


def test_image_is_sent_as_data_url_and_cost_log_marks_it(tmp_path):
    seen = []
    f = tmp_path / "a.png"
    f.write_bytes(PNG)
    assert make(tmp_path, seen, allow_images=True).generate_json("s", "u", Out, images=[str(f)]).a == 1
    content = seen[0]["messages"][1]["content"]
    assert content[0]["type"] == "image_url" and content[0]["image_url"]["url"].startswith("data:image/png;base64,")
    assert content[1] == {"type": "text", "text": "u"}
    entry = json.loads((tmp_path / "cost.jsonl").read_text())
    assert entry["input_tokens"] == 900 and entry["price_note"] == "image_input"  # 이미지 입력 토큰이 그대로 기록된다
    assert KEY not in json.dumps(entry) and "base64" not in json.dumps(entry)


def test_text_only_call_is_unchanged_even_when_enabled(tmp_path):
    seen = []
    make(tmp_path, seen, allow_images=True).generate_json("s", "u", Out)
    assert seen[0]["messages"][1] == {"role": "user", "content": "u"}
    assert json.loads((tmp_path / "cost.jsonl").read_text()).get("price_note") is None


@pytest.mark.parametrize("name,data", [("a.gif", PNG), ("a.png", b"GIF89a" + b"0" * 10), ("a.png", PNG + b"0" * (3 << 20)), ("missing.png", None)])
def test_bad_images_do_not_call(tmp_path, name, data):
    seen = []
    f = tmp_path / name
    if data is not None:
        f.write_bytes(data)
    with pytest.raises(LLMConfigError):
        make(tmp_path, seen, allow_images=True).generate_json("s", "u", Out, images=[str(f)])
    assert seen == []
    g = tmp_path / "ok.png"
    g.write_bytes(PNG)
    with pytest.raises(LLMConfigError):
        make(tmp_path, seen, allow_images=True).generate_json("s", "u", Out, images=[str(g), str(g)])  # 한 장만


def test_factory_enables_images_for_the_assist_llm():
    assert get_assist_llm(Settings(_env_file=None, openrouter_api_key=KEY)).allow_images is True

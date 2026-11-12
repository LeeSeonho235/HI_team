"""ClaudeLLM 이미지 입력 테스트. 실제 네트워크 호출 없음 (http_post 가짜 + 소켓 차단)."""

import base64
import json
import socket
import urllib.request

import pytest
from pydantic import BaseModel

from providers.llm.claude import ClaudeLLM, LLMConfigError

FAKE_KEY = "sk-ant-FAKE-SECRET-KEY-12345"
JPEG = b"\xff\xd8\xff\xe0" + b"jpegdata"
PNG = b"\x89PNG\r\n\x1a\n" + b"pngdata"


class Out(BaseModel):
    text: str


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("테스트에서 실제 네트워크 접근 시도")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)


RESPONSE = json.dumps({"content": [{"type": "text", "text": '{"text": "읽은 글"}'}], "stop_reason": "end_turn",
                       "usage": {"input_tokens": 10, "output_tokens": 5}}).encode()


class FakeHttp:
    def __init__(self):
        self.calls: list[tuple[dict, bytes, dict]] = []

    def __call__(self, url, headers, body, **kw):
        self.calls.append((json.loads(body), body, kw))
        return 200, RESPONSE


def make(tmp_path, **kw):
    http = FakeHttp()
    return ClaudeLLM(FAKE_KEY, cache_dir=tmp_path / "cache", cost_log_path=tmp_path / "cost.jsonl", http_post=http, **kw), http


def img(tmp_path, name, data):
    p = tmp_path / name
    p.write_bytes(data)
    return str(p)


def test_no_images_body_is_byte_identical(tmp_path):
    llm, http = make(tmp_path)
    llm.generate_json("시스템", "프롬프트", Out)
    expected = {"model": "claude-haiku-5-5", "max_tokens": 600, "thinking": {"type": "disabled"}, "system": "시스템",
                "messages": [{"role": "user", "content": "프롬프트"}]}
    assert http.calls[0][1] == json.dumps(expected, ensure_ascii=False).encode("utf-8")
    assert http.calls[0][2] == {}  # timeout 을 주지 않으면 예전처럼 3인자 호출
    llm.generate_json("시스템", "프롬프트", Out, images=[])  # 빈 목록도 이미지 없음
    assert len(http.calls) == 1  # 같은 요청이라 캐시 적중


def test_one_image_request_shape(tmp_path):
    llm, http = make(tmp_path)
    assert llm.generate_json("s", "옮겨 적어라", Out, images=[img(tmp_path, "a.jpg", JPEG)]).text == "읽은 글"
    content = http.calls[0][0]["messages"][0]["content"]
    assert content == [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(JPEG).decode()}},
        {"type": "text", "text": "옮겨 적어라"},
    ]


def test_png_media_type(tmp_path):
    llm, http = make(tmp_path)
    llm.generate_json("s", "p", Out, images=[img(tmp_path, "a.PNG", PNG)])
    assert http.calls[0][0]["messages"][0]["content"][0]["source"]["media_type"] == "image/png"


def test_too_many_images_rejected_without_call(tmp_path):
    llm, http = make(tmp_path, max_images=2)
    paths = [img(tmp_path, f"{i}.jpg", JPEG) for i in range(3)]
    with pytest.raises(LLMConfigError, match="상한"):
        llm.generate_json("s", "p", Out, images=paths)
    assert http.calls == []


def test_default_image_limit_is_20(tmp_path):
    llm, http = make(tmp_path)
    path = img(tmp_path, "a.jpg", JPEG)
    with pytest.raises(LLMConfigError):
        llm.generate_json("s", "p", Out, images=[path] * 21)
    llm.generate_json("s", "p", Out, images=[path] * 20)
    assert len(http.calls) == 1


def test_image_too_big_rejected(tmp_path):
    llm, http = make(tmp_path, max_image_bytes=10)
    with pytest.raises(LLMConfigError, match="크기"):
        llm.generate_json("s", "p", Out, images=[img(tmp_path, "a.jpg", JPEG)])
    assert http.calls == []


@pytest.mark.parametrize(
    ("name", "data"),
    [("a.gif", b"GIF89a-data"), ("a.webp", b"RIFF....WEBP"), ("a.pdf", b"%PDF-1.4"), ("a.jpg", PNG), ("a.png", JPEG), ("a.jpg", b"not an image"), ("a", JPEG)],
)
def test_non_jpeg_png_rejected(tmp_path, name, data):
    llm, http = make(tmp_path)
    with pytest.raises(LLMConfigError, match="jpeg 또는 png"):
        llm.generate_json("s", "p", Out, images=[img(tmp_path, name, data)])
    assert http.calls == []


def test_missing_file_rejected_without_path_in_message(tmp_path):
    llm, http = make(tmp_path)
    with pytest.raises(LLMConfigError) as e:
        llm.generate_json("s", "p", Out, images=[str(tmp_path / "secret-name.jpg")])
    assert "secret-name" not in str(e.value) and http.calls == []


def test_cache_key_uses_image_hash(tmp_path):
    llm, http = make(tmp_path)
    a, b = img(tmp_path, "a.jpg", JPEG), img(tmp_path, "b.jpg", JPEG + b"x")
    llm.generate_json("s", "p", Out, images=[a])
    llm.generate_json("s", "p", Out, images=[a])  # 같은 이미지는 캐시 적중
    assert len(http.calls) == 1 and llm.last_cached is True
    llm.generate_json("s", "p", Out, images=[b])  # 다른 이미지는 다시 호출
    assert len(http.calls) == 2
    body = http.calls[0][0]
    key = llm._cache_key(llm._body("s", "p", [a]), "Out")
    assert (llm.cache_dir / f"{key}.json").exists()
    data = base64.b64encode(JPEG).decode()
    seen = json.dumps(body)
    assert data in seen  # 요청에는 실제 바이트가 가지만
    for f in llm.cache_dir.iterdir():  # 캐시 파일은 응답 글만 담는다
        assert data not in f.read_text(encoding="utf-8")
    assert llm._cache_key(llm._body("s", "p", [a]), "Out") == key


def test_per_call_timeout_passed(tmp_path):
    llm, http = make(tmp_path)
    llm.generate_json("s", "p", Out, images=[img(tmp_path, "a.jpg", JPEG)], timeout=180)
    assert http.calls[0][2] == {"timeout": 180}


def test_default_timeout_is_60(monkeypatch):
    seen = {}

    class R:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"{}"

    def fake(req, timeout):
        seen["t"] = timeout
        return R()

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    from providers.llm.claude import _urllib_post

    _urllib_post("https://x", {}, b"{}")
    assert seen["t"] == 60
    _urllib_post("https://x", {}, b"{}", timeout=120)
    assert seen["t"] == 120

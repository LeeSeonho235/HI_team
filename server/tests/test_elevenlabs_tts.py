"""ElevenLabsTTS 테스트. 실제 네트워크 호출 없음 (http_post 가짜 + 소켓 차단)."""

import base64
import importlib.util
import json
import socket
import sys
import urllib.request
from pathlib import Path

import pytest
from pydantic import SecretStr

from core.config import REPO_ROOT, Settings
from media.cues import compute_cues, parse_markers
from providers.factory import get_tts
from providers.tts.elevenlabs import (
    ElevenLabsTTS,
    TTSConfigError,
    TTSError,
    TTSLimitError,
)
from providers.tts.mock import MockTTS

FAKE_KEY = "sk-FAKE-SECRET-KEY-12345"
VOICE = "voice123"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("테스트에서 실제 네트워크 접근 시도")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)


def _response(text: str, alignment: bool = True, audio: bytes = b"\x00" * 16000) -> bytes:
    data: dict = {"audio_base64": base64.b64encode(audio).decode(), "alignment": None}
    if alignment:
        data["alignment"] = {
            "characters": list(text),
            "character_start_times_seconds": [i * 0.1 for i in range(len(text))],
            "character_end_times_seconds": [(i + 1) * 0.1 for i in range(len(text))],
        }
    return json.dumps(data).encode()


class FakeHttp:
    def __init__(self, status=200, alignment=True, body=None):
        self.calls: list[tuple[str, dict, dict]] = []
        self.status, self.alignment, self.body = status, alignment, body

    def __call__(self, url, headers, body):
        payload = json.loads(body)
        self.calls.append((url, headers, payload))
        if self.body is not None:
            return self.status, self.body
        return self.status, _response(payload["text"], self.alignment)


def make(tmp_path, http=None, **kw):
    http = http or FakeHttp()
    tts = ElevenLabsTTS(
        FAKE_KEY,
        cache_dir=tmp_path / "cache",
        cost_log_path=tmp_path / "cost_log.jsonl",
        http_post=http,
        **kw,
    )
    return tts, http


def log_lines(tmp_path):
    p = tmp_path / "cost_log.jsonl"
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def test_request_shape_and_result(tmp_path):
    tts, http = make(tmp_path)
    r = tts.synthesize("안녕하세요", VOICE, {"stability": 0.4, "ignored": 1})
    url, headers, body = http.calls[0]
    assert url == (
        "https://api.elevenlabs.io/v1/text-to-speech/voice123/with-timestamps"
        "?output_format=mp3_44100_128"
    )
    assert headers["xi-api-key"] == FAKE_KEY
    assert body == {
        "text": "안녕하세요",
        "model_id": "eleven_multilingual_v2",
        "voice_settings": {"stability": 0.4},
    }
    assert len(r.char_timestamps) == 5
    assert r.char_timestamps[0].char == "안"
    assert r.duration_sec == pytest.approx(0.5)
    assert r.cost_usd == pytest.approx(5 * 0.00008)
    assert r.audio_bytes == b"\x00" * 16000


def test_alignment_null_gives_none_and_estimated_duration(tmp_path):
    tts, _ = make(tmp_path, FakeHttp(alignment=False))
    r = tts.synthesize("안녕", VOICE, {})
    assert r.char_timestamps is None
    # 16000바이트, 128kbps -> 1.0초
    assert r.duration_sec == pytest.approx(1.0)
    assert tts.last_duration_estimated is True


def test_limit_exceeded_makes_no_call(tmp_path):
    tts, http = make(tmp_path, max_chars=10)
    with pytest.raises(TTSLimitError):
        tts.synthesize("가" * 11, VOICE, {})
    assert http.calls == []
    assert log_lines(tmp_path) == []
    tts.synthesize("가" * 10, VOICE, {})  # 경계값은 허용
    assert len(http.calls) == 1


def test_default_limit_is_500(tmp_path):
    tts, http = make(tmp_path)
    with pytest.raises(TTSLimitError):
        tts.synthesize("a" * 501, VOICE, {})
    assert Settings(_env_file=None).tts_max_chars == 500


def test_cache_reuse_and_miss_conditions(tmp_path):
    tts, http = make(tmp_path)
    first = tts.synthesize("안녕", VOICE, {"stability": 0.5})
    assert tts.last_cached is False
    second = tts.synthesize("안녕", VOICE, {"stability": 0.5})
    assert tts.last_cached is True
    assert len(http.calls) == 1
    assert second.audio_bytes == first.audio_bytes
    assert second.char_timestamps == first.char_timestamps
    assert second.duration_sec == first.duration_sec
    assert second.cost_usd == 0.0

    tts.synthesize("안녕!", VOICE, {"stability": 0.5})  # 텍스트 다름
    tts.synthesize("안녕", "other", {"stability": 0.5})  # 보이스 다름
    tts.synthesize("안녕", VOICE, {"stability": 0.9})  # 설정 다름
    assert len(http.calls) == 4


def test_cache_survives_new_instance(tmp_path):
    make(tmp_path)[0].synthesize("안녕", VOICE, {})
    tts2, http2 = make(tmp_path)
    tts2.synthesize("안녕", VOICE, {})
    assert http2.calls == []


def test_cost_log_lines(tmp_path):
    tts, _ = make(tmp_path)
    tts.synthesize("안녕", VOICE, {})
    tts.synthesize("안녕", VOICE, {})
    real, cached = log_lines(tmp_path)
    assert real["chars"] == 2 and real["cached"] is False and real["status"] == 200
    assert real["estimated"] is True and real["cost_usd_estimate"] == pytest.approx(0.00016)
    assert cached["cached"] is True and cached["cost_usd_estimate"] == 0
    assert "ts" in real
    assert "안녕" not in (tmp_path / "cost_log.jsonl").read_text(encoding="utf-8")


def test_http_error_is_logged_and_raised(tmp_path):
    tts, _ = make(tmp_path, FakeHttp(status=401, body=b'{"detail":"bad key"}'))
    with pytest.raises(TTSError, match="401"):
        tts.synthesize("안녕", VOICE, {})
    assert log_lines(tmp_path)[0]["status"] == 401
    assert not (tmp_path / "cache").exists() or not list((tmp_path / "cache").iterdir())


def test_malformed_response(tmp_path):
    tts, _ = make(tmp_path, FakeHttp(body=b"not json"))
    with pytest.raises(TTSError):
        tts.synthesize("안녕", VOICE, {})


# --- 키 비노출 --------------------------------------------------------------
def test_key_never_leaks(tmp_path, capsys):
    echo = f'{{"detail":"invalid key {FAKE_KEY}"}}'.encode()
    tts, _ = make(tmp_path, FakeHttp(status=401, body=echo))
    with pytest.raises(TTSError) as ei:
        tts.synthesize("안녕", VOICE, {})
    assert FAKE_KEY not in str(ei.value)
    assert FAKE_KEY not in repr(ei.value)
    assert FAKE_KEY not in repr(tts)
    assert FAKE_KEY not in (tmp_path / "cost_log.jsonl").read_text(encoding="utf-8")
    out = capsys.readouterr()
    assert FAKE_KEY not in out.out + out.err

    s = Settings(_env_file=None, elevenlabs_api_key=SecretStr(FAKE_KEY))
    assert FAKE_KEY not in repr(s) and FAKE_KEY not in str(s)
    assert FAKE_KEY not in s.model_dump_json()


def test_network_error_has_no_key(tmp_path):
    def failing(url, headers, body):
        raise TTSError("network error: URLError")

    tts, _ = make(tmp_path, failing)
    with pytest.raises(TTSError) as ei:
        tts.synthesize("안녕", VOICE, {})
    assert FAKE_KEY not in str(ei.value)
    assert log_lines(tmp_path)[0]["status"] == "network_error"


def test_missing_key_raises_config_error_without_value():
    with pytest.raises(TTSConfigError):
        ElevenLabsTTS(None)
    with pytest.raises(TTSConfigError):
        ElevenLabsTTS(SecretStr(""))


# --- 설정 / 키 읽기 ---------------------------------------------------------
def test_settings_env_file_points_to_repo_root():
    path = Settings.model_config["env_file"]
    assert Path(path) == REPO_ROOT / ".env"
    assert (REPO_ROOT / "docs").is_dir()  # REPO_ROOT 가 실제 저장소 루트


def test_key_from_dotenv_file(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text(f"ELEVENLABS_API_KEY={FAKE_KEY}\n", encoding="utf-8")
    s = Settings(_env_file=env)
    assert s.elevenlabs_api_key.get_secret_value() == FAKE_KEY


def test_key_from_environment_overrides_dotenv(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("ELEVENLABS_API_KEY=from-file\n", encoding="utf-8")
    monkeypatch.setenv("ELEVENLABS_API_KEY", FAKE_KEY)
    s = Settings(_env_file=env)
    assert s.elevenlabs_api_key.get_secret_value() == FAKE_KEY


def test_no_key_anywhere_is_none():
    assert Settings(_env_file=None).elevenlabs_api_key is None


# --- factory ----------------------------------------------------------------
def test_factory_mock_default_ignores_key():
    s = Settings(_env_file=None, elevenlabs_api_key=SecretStr(FAKE_KEY))
    assert isinstance(get_tts(s), MockTTS)


def test_factory_real_builds_elevenlabs_with_limits():
    s = Settings(
        _env_file=None,
        provider_mode="real",
        elevenlabs_api_key=SecretStr(FAKE_KEY),
        tts_max_chars=123,
    )
    tts = get_tts(s)
    assert isinstance(tts, ElevenLabsTTS)
    assert tts.max_chars == 123


# --- 큐 연동 / CLI ----------------------------------------------------------
def test_result_feeds_cue_computation(tmp_path):
    tts, _ = make(tmp_path)
    parsed = parse_markers("{{e1}}안녕하세요")
    r = tts.synthesize(parsed.clean_text, VOICE, {})
    cues = compute_cues(parsed, r.char_timestamps)
    assert cues.cues == [{"t": 0.0, "target": "e1", "action": "highlight"}]


def _load_cli():
    path = REPO_ROOT / "server" / "scripts" / "try_tts.py"
    spec = importlib.util.spec_from_file_location("try_tts", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["try_tts"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_cli_output_with_fake_http(tmp_path, monkeypatch, capsys):
    cli = _load_cli()
    http = FakeHttp()
    monkeypatch.setattr(sys, "argv", ["try_tts.py", "안녕하세요. 테스트입니다."])
    monkeypatch.setattr(
        cli,
        "get_settings",
        lambda: Settings(_env_file=None, elevenlabs_api_key=SecretStr(FAKE_KEY)),
    )
    monkeypatch.setattr(cli, "REPO_ROOT", tmp_path)
    real_cls = cli.ElevenLabsTTS
    monkeypatch.setattr(
        cli,
        "ElevenLabsTTS",
        lambda key, **kw: real_cls(
            key,
            cache_dir=tmp_path / "c",
            cost_log_path=tmp_path / "log.jsonl",
            http_post=http,
            **kw,
        ),
    )
    assert cli.main() == 0
    out = capsys.readouterr().out
    assert "글자 수: 14" in out
    assert "타임스탬프 수신: 예" in out
    assert "같음 (14 / 14)" in out
    assert "큐 시험: 생성됨" in out
    assert "비용(추정)" in out
    assert "실제 호출" in out
    assert FAKE_KEY not in out
    assert len(http.calls) == 1


def test_cli_reports_mismatch(tmp_path, monkeypatch, capsys):
    cli = _load_cli()

    def odd_http(url, headers, body):
        text = json.loads(body)["text"]
        return 200, _response(text.replace(" ", ""))  # 공백이 빠진 alignment

    monkeypatch.setattr(sys, "argv", ["try_tts.py", "안녕 하세요"])
    monkeypatch.setattr(
        cli, "get_settings", lambda: Settings(_env_file=None, elevenlabs_api_key=SecretStr(FAKE_KEY))
    )
    monkeypatch.setattr(cli, "REPO_ROOT", tmp_path)
    real_cls = cli.ElevenLabsTTS
    monkeypatch.setattr(
        cli,
        "ElevenLabsTTS",
        lambda key, **kw: real_cls(
            key, cache_dir=tmp_path / "c", cost_log_path=tmp_path / "log.jsonl", http_post=odd_http, **kw
        ),
    )
    assert cli.main() == 0
    out = capsys.readouterr().out
    assert "다름 (5 / 6)" in out
    assert "처음 어긋나는 위치: 2" in out
    assert "큐 시험: 만들어지지 않음" in out


def test_cli_without_key_makes_no_call(monkeypatch, capsys):
    cli = _load_cli()
    monkeypatch.setattr(sys, "argv", ["try_tts.py", "안녕"])
    monkeypatch.setattr(cli, "get_settings", lambda: Settings(_env_file=None))
    assert cli.main() == 1
    assert "API 키가 없습니다" in capsys.readouterr().out

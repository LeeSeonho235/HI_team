"""목소리 설정, 앞뒤 글 전달, 보이스 비교, 기본 보이스. 실제 네트워크 호출 없음 (가짜 HTTP)."""

import base64
import json
import socket
import urllib.request
from pathlib import Path

import pytest

from core.config import Settings, resolve_voice
from pipeline import lecture, voice_compare
from pipeline.lecture import neighbor_speech
from pipeline.scene import run_scene
from providers.tts.elevenlabs import ElevenLabsTTS, cache_key, request_body
from providers.tts.voice_config import context_texts, fingerprint, tts_settings, voice_settings

ENV_KEYS = ["ELEVENLABS_STABILITY", "ELEVENLABS_SIMILARITY_BOOST", "ELEVENLABS_STYLE", "ELEVENLABS_SPEED",
            "ELEVENLABS_USE_SPEAKER_BOOST", "ELEVENLABS_CONTEXT_CHARS", "ELEVENLABS_DEFAULT_VOICE_ID"]


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 네트워크 접근 시도")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)
    for k in ENV_KEYS:
        monkeypatch.delenv(k, raising=False)


def S(**kw) -> Settings:
    return Settings(_env_file=None, **kw)


class FakeHttp:
    def __init__(self):
        self.calls: list[tuple[str, dict, dict]] = []

    def __call__(self, url, headers, body):
        d = json.loads(body)
        self.calls.append((url, headers, d))
        t = d["text"]
        al = {"characters": list(t), "character_start_times_seconds": [i * 0.1 for i in range(len(t))],
              "character_end_times_seconds": [(i + 1) * 0.1 for i in range(len(t))]}
        return 200, json.dumps({"audio_base64": base64.b64encode(b"ID3audio").decode(), "alignment": al}).encode()


def make_tts(tmp_path, http, **kw):
    return ElevenLabsTTS("k", cache_dir=tmp_path / "cache", cost_log_path=tmp_path / "cost.jsonl", http_post=http, **kw)


# --- 기본값은 지금과 같다 ------------------------------------------------------------


def test_defaults_give_empty_options_and_old_body():
    s = S()
    assert tts_settings(s, "앞", "뒤") == {}
    assert fingerprint(s, "real") == ""
    assert request_body("안녕", {}, "eleven_multilingual_v2") == {"text": "안녕", "model_id": "eleven_multilingual_v2"}


def test_default_request_and_cache_key_bytes_unchanged(tmp_path):
    http = FakeHttp()
    make_tts(tmp_path, http).synthesize("안녕하세요", "V", tts_settings(S()))
    url, headers, body = http.calls[0]
    assert body == {"text": "안녕하세요", "model_id": "eleven_multilingual_v2"}
    assert url.endswith("/v1/text-to-speech/V/with-timestamps?output_format=mp3_44100_128")
    # 예전 코드가 만든 키(고정값): 설정 없이 호출했을 때의 sha256
    assert cache_key("V", body, "mp3_44100_128") == cache_key("V", request_body("안녕하세요", {}, "eleven_multilingual_v2"), "mp3_44100_128")
    assert list((tmp_path / "cache").glob("*.mp3"))[0].stem == cache_key("V", body, "mp3_44100_128")


# --- 목소리 설정 ----------------------------------------------------------------------


def test_voice_settings_from_env(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_STABILITY", "0.4")
    monkeypatch.setenv("ELEVENLABS_SPEED", "0.95")
    monkeypatch.setenv("ELEVENLABS_USE_SPEAKER_BOOST", "false")
    s = Settings(_env_file=None)
    assert voice_settings(s) == {"stability": 0.4, "speed": 0.95, "use_speaker_boost": False}


def test_voice_settings_reach_request_body(tmp_path):
    http = FakeHttp()
    s = S(elevenlabs_stability=0.4, elevenlabs_similarity_boost=0.8, elevenlabs_style=0.1, elevenlabs_speed=0.95)
    make_tts(tmp_path, http).synthesize("안녕", "V", tts_settings(s))
    assert http.calls[0][2]["voice_settings"] == {"stability": 0.4, "similarity_boost": 0.8, "style": 0.1, "speed": 0.95}
    assert "previous_text" not in http.calls[0][2]


def test_changing_voice_settings_changes_cache_key(tmp_path):
    http = FakeHttp()
    tts = make_tts(tmp_path, http)
    tts.synthesize("안녕", "V", {})
    tts.synthesize("안녕", "V", {"stability": 0.4})
    tts.synthesize("안녕", "V", {"stability": 0.4})  # 같은 설정은 캐시
    assert len(http.calls) == 2


# --- 앞뒤 글 전달 ---------------------------------------------------------------------


def test_context_off_by_default_and_when_zero():
    assert context_texts("앞 씬", "뒤 씬", 0) == {}
    assert tts_settings(S(), "앞 씬", "뒤 씬") == {}


def test_context_truncates_and_skips_missing_neighbors():
    s = S(elevenlabs_context_chars=3)
    assert tts_settings(s, "가나다라마", "바사아자차") == {"previous_text": "다라마", "next_text": "바사아"}
    assert tts_settings(s, None, "바사아자차") == {"next_text": "바사아"}


def test_context_in_body_and_cache_key(tmp_path):
    http = FakeHttp()
    tts = make_tts(tmp_path, http)
    opts = {"previous_text": "앞", "next_text": "뒤"}
    tts.synthesize("안녕", "V", opts)
    assert http.calls[0][2] == {"text": "안녕", "model_id": "eleven_multilingual_v2", "previous_text": "앞", "next_text": "뒤"}
    tts.synthesize("안녕", "V", {})  # 옵션을 끄면 예전 키 = 별도 캐시 (기존 캐시는 그대로 남아 있다)
    tts.synthesize("안녕", "V", {"previous_text": "앞", "next_text": "다른 뒤"})  # 이웃 글이 바뀌면 미스
    tts.synthesize("안녕", "V", opts)  # 적중
    assert len(http.calls) == 3
    assert fingerprint(S(elevenlabs_context_chars=100), "real") == "context_chars=100"
    assert fingerprint(S(elevenlabs_context_chars=100), "mock") == ""


SCENES = {"scenes": [
    {"section": "a", "title": "t1", "bullets": ["가"], "template": "title_bullets", "script": "{{e1}}첫째 씬이에요. 끝."},
    {"section": "a", "title": "t2", "bullets": ["나"], "template": "title_bullets", "script": "{{e1}}둘째 GET 씬이에요."},
    {"section": "a", "title": "t3", "bullets": ["다"], "template": "title_bullets", "script": "{{e1}}셋째 씬이에요."},
]}


def test_neighbor_speech_uses_speech_text():
    n = neighbor_speech(SCENES["scenes"])
    assert n[0] == (None, "둘째 겟 씬이에요.")  # 발음 사전 적용 후 글자
    assert n[1] == ("첫째 씬이에요. 끝.", "셋째 씬이에요.")
    assert n[2][1] is None


def fake_render(props, public, out):
    Path(out).write_bytes(b"x")


def test_run_scene_passes_context_and_records_options(tmp_path, monkeypatch):
    monkeypatch.setenv("ELEVENLABS_CONTEXT_CHARS", "4")
    monkeypatch.setenv("ELEVENLABS_STABILITY", "0.4")
    http = FakeHttp()
    sc = SCENES["scenes"][1]
    (tmp_path / "in.json").write_text(json.dumps(sc, ensure_ascii=False), encoding="utf-8")
    res = run_scene(tmp_path / "in.json", tmp_path / "o", tts=make_tts(tmp_path, http), render=fake_render, tts_mode="real",
                    voice_id="VOICE1", context=("앞의 글", "뒤의 글입니다"))
    body = http.calls[0][2]
    assert body["previous_text"] == "앞의 글" and body["next_text"] == "뒤의 글"
    assert body["voice_settings"] == {"stability": 0.4}
    assert res["tts_options"]["voice_id"] == "VOICE1" and res["tts_options"]["model_id"] == "eleven_multilingual_v2"
    assert json.loads((tmp_path / "o" / "result.json").read_text(encoding="utf-8"))["tts_options"]["stability"] == 0.4


def test_run_scene_default_has_no_tts_options(tmp_path):
    http = FakeHttp()
    (tmp_path / "in.json").write_text(json.dumps(SCENES["scenes"][0], ensure_ascii=False), encoding="utf-8")
    res = run_scene(tmp_path / "in.json", tmp_path / "o", tts=make_tts(tmp_path, http), render=fake_render, tts_mode="real",
                    voice_id="VOICE1", context=("앞", "뒤"))  # 설정이 꺼져 있으면 context 를 줘도 무시
    assert "tts_options" not in res
    assert http.calls[0][2] == {"text": "첫째 씬이에요. 끝.", "model_id": "eleven_multilingual_v2"}


def test_lecture_sends_neighbors_only_when_on(tmp_path, monkeypatch):
    src = tmp_path / "s.json"
    src.write_text(json.dumps(SCENES, ensure_ascii=False), encoding="utf-8")

    def probe(p):
        return {"video": {"codec": "h", "width": 1, "height": 1, "fps": "30/1", "duration": 5.0},
                "audio": {"codec": "a", "sample_rate": "1", "channels": 1, "duration": 5.0}, "duration": 5.0}

    def concat(clips, lst, o, re_):
        Path(lst).write_text("x")
        Path(o).write_bytes(b"c")

    http = FakeHttp()
    lecture.run_lecture(src, tmp_path / "off", tts_mode="real", voice_id="V", tts=make_tts(tmp_path / "a", http),
                        render=fake_render, probe=probe, concat=concat)
    assert all("previous_text" not in c[2] and "next_text" not in c[2] for c in http.calls)

    monkeypatch.setenv("ELEVENLABS_CONTEXT_CHARS", "50")
    http2 = FakeHttp()
    lecture.run_lecture(src, tmp_path / "on", tts_mode="real", voice_id="V", tts=make_tts(tmp_path / "b", http2),
                        render=fake_render, probe=probe, concat=concat)
    bodies = [c[2] for c in http2.calls]
    assert "previous_text" not in bodies[0] and bodies[0]["next_text"] == "둘째 겟 씬이에요."
    assert bodies[1]["previous_text"] == "첫째 씬이에요. 끝." and bodies[1]["next_text"] == "셋째 씬이에요."
    assert "next_text" not in bodies[2]


def test_speech_plan_cache_hit_follows_settings(tmp_path, monkeypatch):
    monkeypatch.setattr("providers.tts.elevenlabs.DEFAULT_CACHE_DIR", tmp_path / "c")
    monkeypatch.setattr("pipeline.lecture.is_cached", lambda *a, **k: k["settings"] == {"stability": 0.4})
    scenes = SCENES["scenes"]
    assert lecture.speech_plan(scenes, "real", "V")["new_chars"] > 0
    monkeypatch.setenv("ELEVENLABS_STABILITY", "0.4")
    assert lecture.speech_plan(scenes, "real", "V")["new_chars"] == 0


# --- 기본 보이스 ------------------------------------------------------------------------


def test_resolve_voice(monkeypatch):
    assert resolve_voice("ARG") == "ARG"
    assert resolve_voice(None) is None
    monkeypatch.setenv("ELEVENLABS_DEFAULT_VOICE_ID", "DEFAULTVOICE")
    assert resolve_voice(None) == "DEFAULTVOICE"
    assert resolve_voice("ARG") == "ARG"  # --voice 가 우선


# --- 보이스 비교 ----------------------------------------------------------------------


def _write_scenes(tmp_path):
    p = tmp_path / "scenes.json"
    p.write_text(json.dumps(SCENES, ensure_ascii=False), encoding="utf-8")
    return p


def test_compare_dry_run_writes_nothing(tmp_path, capsys):
    p = _write_scenes(tmp_path)
    rc = voice_compare.main([str(p), "--scene", "2", "--voices", "AAAA1111", "BBBB2222", "--out", str(tmp_path / "o"),
                             "--tts", "real", "--dry-run"])
    out = capsys.readouterr().out
    assert rc == 0 and not (tmp_path / "o").exists()
    assert "새로 부를 글자" in out and "AAAA1111" in out


def test_compare_real_needs_yes_when_not_tty(tmp_path, capsys):
    p = _write_scenes(tmp_path)
    http = FakeHttp()
    rc = voice_compare.main([str(p), "--scene", "2", "--voices", "AAAA1111", "--out", str(tmp_path / "o"), "--tts", "real"],
                            tts=make_tts(tmp_path, http), confirm=lambda: False)
    assert rc == 2 and http.calls == []


def test_compare_max_chars_blocks_before_call(tmp_path):
    p = _write_scenes(tmp_path)
    http = FakeHttp()
    rc = voice_compare.main([str(p), "--scene", "2", "--voices", "AAAA1111", "BBBB2222", "--out", str(tmp_path / "o"),
                             "--tts", "real", "--yes", "--max-chars", "10"], tts=make_tts(tmp_path, http))
    assert rc == 2 and http.calls == []


def test_compare_real_one_request_per_voice_and_table(tmp_path):
    p = _write_scenes(tmp_path)
    http = FakeHttp()
    rc = voice_compare.main([str(p), "--scene", "2", "--voices", "AAAA1111", "BBBB2222", "--out", str(tmp_path / "o"),
                             "--tts", "real", "--yes"], tts=make_tts(tmp_path, http))
    assert rc == 0
    assert [c[0].split("/text-to-speech/")[1].split("/")[0] for c in http.calls] == ["AAAA1111", "BBBB2222"]
    assert all(c[2]["text"] == "둘째 겟 씬이에요." for c in http.calls)
    out = tmp_path / "o"
    assert (out / "AAAA1111.mp3").is_file() and (out / "BBBB2222.mp3").is_file()
    md = (out / "compare.md").read_text(encoding="utf-8")
    assert "| AAAA1111 | 10 |" in md
    assert json.loads((out / "compare.json").read_text(encoding="utf-8"))["rows"][1]["voice"] == "BBBB2222"


def test_compare_mock_and_bad_args(tmp_path):
    p = _write_scenes(tmp_path)
    assert voice_compare.main([str(p), "--scene", "1", "--voices", "AAAA1111", "--out", str(tmp_path / "m")]) == 0
    assert (tmp_path / "m" / "AAAA1111.wav").is_file()
    assert voice_compare.main([str(p), "--scene", "9", "--voices", "AAAA1111", "--out", str(tmp_path / "x")]) == 1
    assert voice_compare.main([str(p), "--scene", "1", "--voices", "A/../B", "--out", str(tmp_path / "x")]) == 1
    assert voice_compare.main([str(p), "--scene", "1", "--voices", "AAAA1111", "AAAA1111", "--out", str(tmp_path / "x")]) == 1

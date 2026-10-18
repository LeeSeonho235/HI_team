import base64
import json
import socket
import subprocess
import urllib.request
from pathlib import Path

import pytest
from pydantic import SecretStr

from pipeline import scene
from pipeline.scene import RenderError, SceneInputError, run_scene
from providers.base import TTSResult
from providers.tts.elevenlabs import ElevenLabsTTS, TTSLimitError
from providers.tts.mock import SEC_PER_CHAR, MockTTS

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "scene_example.json"


class FakeRender:
    def __init__(self):
        self.calls = []

    def __call__(self, props_path, public_dir, out_mp4):
        self.calls.append(
            {"props": json.loads(props_path.read_text(encoding="utf-8")), "public": public_dir, "out": out_mp4}
        )


class SpyTTS(MockTTS):
    def __init__(self):
        self.texts = []

    def synthesize(self, text, voice_id, settings):
        self.texts.append(text)
        return super().synthesize(text, voice_id, settings)


class NoStampTTS(MockTTS):
    def synthesize(self, text, voice_id, settings):
        r = super().synthesize(text, voice_id, settings)
        return TTSResult(r.audio_bytes, r.duration_sec, None, 0.0)


def _write(tmp_path, **overrides):
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    data.update(overrides)
    p = tmp_path / "in.json"
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return p


def test_sample_length_and_markers():
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    from media.cues import parse_markers

    parsed = parse_markers(data["script"])
    assert [m.id for m in parsed.markers] == ["e1", "e2", "e3"]
    assert 55 <= len(parsed.clean_text) <= 75
    duration = len(parsed.clean_text) * SEC_PER_CHAR + scene.PADDING_SEC
    assert 8 <= duration <= 15
    for sentence in parsed.clean_text.split("."):
        assert len(sentence.strip()) <= 50


def test_props_built_from_script(tmp_path):
    render = FakeRender()
    tts = SpyTTS()
    result = run_scene(SAMPLE, tmp_path / "out", tts=tts, render=render)

    assert "{{" not in tts.texts[0] and tts.texts == [result["clean_text"]]
    props = render.calls[0]["props"]
    assert set(props) == {"template", "title", "bullets", "audioSrc", "durationInSeconds", "cues"}
    assert props["template"] == "title_bullets"
    assert props["audioSrc"] == "audio/scene.wav"
    assert (render.calls[0]["public"] / props["audioSrc"]).is_file()
    assert props["durationInSeconds"] == pytest.approx(len(result["clean_text"]) * SEC_PER_CHAR + 0.8)
    assert 8 <= props["durationInSeconds"] <= 15

    assert [c["target"] for c in props["cues"]] == ["e1", "e2", "e3"]
    from media.cues import parse_markers

    markers = parse_markers(json.loads(SAMPLE.read_text(encoding="utf-8"))["script"]).markers
    for c, m in zip(props["cues"], markers):
        assert c["t"] == pytest.approx(m.char_index * SEC_PER_CHAR)
        assert c["action"] == "highlight"
        assert c["t"] < props["durationInSeconds"]

    saved = json.loads((tmp_path / "out" / "result.json").read_text(encoding="utf-8"))
    assert saved["cues"] == props["cues"] and saved["reason"] is None
    assert saved["duration_sec"] == props["durationInSeconds"]
    assert json.loads((tmp_path / "out" / "props.json").read_text(encoding="utf-8")) == props


def test_cue_failure_renders_without_cues(tmp_path):
    render = FakeRender()
    result = run_scene(SAMPLE, tmp_path / "out", tts=NoStampTTS(), render=render)
    assert render.calls[0]["props"]["cues"] == []
    assert result["cues"] == [] and result["reason"]
    saved = json.loads((tmp_path / "out" / "result.json").read_text(encoding="utf-8"))
    assert saved["reason"] == result["reason"]


def test_cue_beyond_duration_dropped(tmp_path):
    class ShortTTS(MockTTS):
        def synthesize(self, text, voice_id, settings):
            r = super().synthesize(text, voice_id, settings)
            return TTSResult(r.audio_bytes, 1.0, r.char_timestamps, 0.0)

    render = FakeRender()
    result = run_scene(SAMPLE, tmp_path / "out", tts=ShortTTS(), render=render)
    assert all(c["t"] < 1.8 for c in result["cues"])
    assert any("영상 길이" in w for w in result["warnings"])


@pytest.mark.parametrize("bullets", [["a"], ["a", "b"], ["a", "b", "c"], ["a", "b", "c", "d"]])
def test_one_to_four_bullets_render(tmp_path, bullets):
    render = FakeRender()
    run_scene(_write(tmp_path, bullets=bullets), tmp_path / "out", render=render)
    assert render.calls[0]["props"]["bullets"] == bullets


@pytest.mark.parametrize(
    ("overrides", "needle"),
    [
        ({"bullets": []}, "1~4개"),
        ({"bullets": list("abcde")}, "1~4개"),
        ({"bullets": "abc"}, "목록"),
        ({"template": "poster"}, "template"),
        ({"template": "steps", "bullets": ["a", "b"]}, "아직 렌더러에 구현되지 않았습니다"),
        ({"image": {"path": "media/a.png"}}, "image"),
    ],
)
def test_invalid_scene_shape_never_renders(tmp_path, overrides, needle):
    render = FakeRender()
    with pytest.raises(SceneInputError, match=needle):
        run_scene(_write(tmp_path, **overrides), tmp_path / "out", render=render)
    assert render.calls == []


def test_render_failure_includes_raw_output(tmp_path, monkeypatch):
    def fake_run(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 1, stdout="OUT-TEXT", stderr="ERR-TEXT boom")

    monkeypatch.setattr(scene.subprocess, "run", fake_run)
    with pytest.raises(RenderError) as ei:
        run_scene(SAMPLE, tmp_path / "out")
    assert "OUT-TEXT" in str(ei.value) and "ERR-TEXT boom" in str(ei.value)


def test_remotion_command_uses_public_dir(tmp_path, monkeypatch):
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"], seen["cwd"] = cmd, kw["cwd"]
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(scene.subprocess, "run", fake_run)
    run_scene(SAMPLE, tmp_path / "out")
    assert seen["cwd"] == scene.RENDERER_DIR
    assert f"--public-dir={(tmp_path / 'out' / 'public').resolve()}" in seen["cmd"]
    assert f"--output={(tmp_path / 'out' / 'clip.mp4').resolve()}" in seen["cmd"]


def test_missing_font_is_clear_error(tmp_path, monkeypatch):
    monkeypatch.setattr(scene, "RENDERER_DIR", tmp_path / "no-renderer")
    with pytest.raises(RenderError, match="폰트"):
        scene.prepare_public_dir(tmp_path / "pub", b"")


def test_broken_font_link_is_clear_error(tmp_path, monkeypatch):
    fake = tmp_path / "renderer"
    (fake / "public" / "fonts").mkdir(parents=True)  # 디렉터리만 있고 폰트 파일은 없음
    monkeypatch.setattr(scene, "RENDERER_DIR", fake)
    with pytest.raises(RenderError, match="Pretendard-Regular"):
        scene.prepare_public_dir(tmp_path / "pub", b"")


def test_font_link_resolves(tmp_path):
    pub = scene.prepare_public_dir(tmp_path / "pub", b"RIFF")
    assert (pub / "fonts" / "Pretendard-Bold.woff2").is_file()


# --- real(ElevenLabs) 경로: 가짜 http_post 만 사용, 실제 호출 없음 -----------------------
FAKE_KEY = "sk-FAKE-SECRET-KEY-98765"
MP3 = b"ID3" + b"\x00" * 2000


@pytest.fixture
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("테스트에서 실제 네트워크 접근 시도")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)


class FakeHttp:
    def __init__(self, alignment="ok", per_char=0.1):
        self.calls = []
        self.urls = []
        self.alignment, self.per_char = alignment, per_char

    def __call__(self, url, headers, body):
        self.urls.append(url)
        text = json.loads(body)["text"]
        self.calls.append(text)
        data = {"audio_base64": base64.b64encode(MP3).decode(), "alignment": None}
        chars = list(text)
        if self.alignment == "drop_one":  # 중간 글자 하나 빠진 응답
            chars = chars[:10] + chars[11:]
        if self.alignment != "none":
            n = len(chars)
            data["alignment"] = {
                "characters": chars,
                "character_start_times_seconds": [i * self.per_char for i in range(n)],
                "character_end_times_seconds": [(i + 1) * self.per_char for i in range(n)],
            }
        return 200, json.dumps(data).encode()


def _real(tmp_path, http, max_chars=500):
    return ElevenLabsTTS(
        SecretStr(FAKE_KEY),
        max_chars=max_chars,
        cache_dir=tmp_path / "cache",
        cost_log_path=tmp_path / "cost.jsonl",
        http_post=http,
    )


def _run_real(tmp_path, http, out="out", input_path=SAMPLE, voice_id="test-voice", **kw):
    render = FakeRender()
    result = run_scene(
        input_path,
        tmp_path / out,
        tts=_real(tmp_path, http, **kw),
        render=render,
        tts_mode="real",
        voice_id=voice_id,
    )
    return result, render


def test_real_path_mp3_and_measured_duration(tmp_path, no_network):
    http = FakeHttp()
    result, render = _run_real(tmp_path, http)
    props = render.calls[0]["props"]
    assert props["audioSrc"] == "audio/scene.mp3"
    assert (render.calls[0]["public"] / "audio" / "scene.mp3").read_bytes() == MP3
    assert not (render.calls[0]["public"] / "audio" / "scene.wav").exists()
    n = len(result["clean_text"])
    assert props["durationInSeconds"] == pytest.approx(n * 0.1 + 0.8)
    assert [c["target"] for c in props["cues"]] == ["e1", "e2", "e3"]
    assert result["tts_mode"] == "real" and result["audio_duration_source"] == "measured"
    assert result["cache_hit"] is False and result["char_count"] == n
    assert http.calls == [result["clean_text"]] and "{{" not in http.calls[0]


def test_real_without_timestamps_is_estimated_with_warning(tmp_path, no_network):
    result, render = _run_real(tmp_path, FakeHttp(alignment="none"))
    assert result["audio_duration_source"] == "estimated"
    assert any("추정" in w for w in result["warnings"])
    assert result["cues"] == [] and render.calls[0]["props"]["cues"] == []
    saved = json.loads((tmp_path / "out" / "result.json").read_text(encoding="utf-8"))
    assert saved["audio_duration_source"] == "estimated"


def test_real_char_mismatch_no_cues_and_reports_position(tmp_path, no_network):
    result, render = _run_real(tmp_path, FakeHttp(alignment="drop_one"))
    assert render.calls[0]["props"]["cues"] == [] and result["reason"]
    diag = [w for w in result["warnings"] if "처음 어긋난 위치 10" in w]
    assert len(diag) == 1
    clean = result["clean_text"]
    assert repr(clean[5:15]) in diag[0]
    assert result["audio_duration_source"] == "measured"


def test_no_text_fragment_in_result_when_ok(tmp_path, no_network):
    result, _ = _run_real(tmp_path, FakeHttp())
    assert not any(result["clean_text"][5:15] in w for w in result["warnings"])
    result, _ = run_scene(SAMPLE, tmp_path / "m", render=FakeRender()), None
    assert result["warnings"] == []


def test_second_run_uses_cache(tmp_path, no_network):
    http = FakeHttp()
    first, _ = _run_real(tmp_path, http, out="a")
    second, render = _run_real(tmp_path, http, out="b")
    assert len(http.calls) == 1
    assert first["cache_hit"] is False and second["cache_hit"] is True
    assert render.calls[0]["props"]["cues"] == first["cues"]
    assert second["audio_duration_source"] == "measured"


def test_char_limit_blocks_call(tmp_path, no_network):
    http = FakeHttp()
    long_script = "가" * 501
    with pytest.raises(TTSLimitError, match="상한"):
        _run_real(tmp_path, http, input_path=_write(tmp_path, script=long_script))
    assert http.calls == []
    assert not (tmp_path / "out" / "clip.mp4").exists()


def test_real_path_never_leaks_key(tmp_path, no_network, capsys):
    http = FakeHttp()
    _run_real(tmp_path, http)
    blob = "".join(p.read_text(encoding="utf-8", errors="ignore") for p in tmp_path.rglob("*.json*"))
    assert FAKE_KEY not in blob
    assert FAKE_KEY not in capsys.readouterr().out


def test_cli_default_is_mock_and_real_goes_through_factory(tmp_path, monkeypatch, no_network, capsys):
    monkeypatch.setattr(scene, "remotion_render", FakeRender())
    monkeypatch.setattr(scene, "run_scene", lambda *a, **k: seen.update(k) or {"duration_sec": 1, "cues": []})
    seen = {}
    assert scene.main([str(SAMPLE), "--out", str(tmp_path / "o")]) == 0
    assert seen["tts_mode"] == "mock"
    monkeypatch.undo()

    http = FakeHttp()
    captured = {}

    def fake_get_tts(settings):
        captured["mode"] = settings.provider_mode
        return _real(tmp_path, http)

    monkeypatch.setattr(scene, "get_tts", fake_get_tts)
    monkeypatch.setattr(scene, "remotion_render", FakeRender())
    monkeypatch.setattr(scene, "run_scene", scene.run_scene)
    # remotion_render 는 run_scene 기본 인자로 이미 묶여 있으므로 subprocess 를 막는다
    monkeypatch.setattr(scene.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "", ""))
    assert scene.main([str(SAMPLE), "--out", str(tmp_path / "r"), "--tts", "real", "--voice", "v1"]) == 0
    assert captured["mode"] == "real" and len(http.calls) == 1
    saved = json.loads((tmp_path / "r" / "result.json").read_text(encoding="utf-8"))
    assert saved["tts_mode"] == "real" and saved["audio_file"] == "audio/scene.mp3"


def test_cli_limit_error_exit_1_without_call(tmp_path, monkeypatch, no_network, capsys):
    http = FakeHttp()
    monkeypatch.setattr(scene, "get_tts", lambda settings: _real(tmp_path, http, max_chars=10))
    assert scene.main([str(SAMPLE), "--out", str(tmp_path / "r"), "--tts", "real", "--voice", "v1"]) == 1
    err = capsys.readouterr().err
    assert "상한" in err and FAKE_KEY not in err and http.calls == []


def test_unknown_audio_format_is_clear_error():
    with pytest.raises(RenderError, match="오디오 형식"):
        scene.audio_ext(b"OggS....")


# --- 보이스 ID ---------------------------------------------------------------
NEED_VOICE = "real 모드에서는 --voice로 실제 보이스 ID를 지정하세요"


@pytest.mark.parametrize("voice_in_json", ["mock", "", "   "])
def test_real_without_real_voice_errors_before_any_call(tmp_path, no_network, voice_in_json):
    http = FakeHttp()
    with pytest.raises(SceneInputError) as ei:
        _run_real(tmp_path, http, input_path=_write(tmp_path, voice_id=voice_in_json), voice_id=None)
    assert str(ei.value) == NEED_VOICE
    assert http.calls == []
    assert not (tmp_path / "cost.jsonl").exists()


def test_voice_option_is_used_in_request_and_overrides_json(tmp_path, no_network):
    http = FakeHttp()
    render = FakeRender()
    run_scene(
        _write(tmp_path, voice_id="json-voice"),
        tmp_path / "out",
        tts=_real(tmp_path, http),
        render=render,
        tts_mode="real",
        voice_id="cli-voice",
    )
    assert "/text-to-speech/cli-voice/" in http.urls[0]


def test_real_uses_json_voice_when_no_option(tmp_path, no_network):
    http = FakeHttp()
    _run_real(tmp_path, http, input_path=_write(tmp_path, voice_id="json-voice"), voice_id=None)
    assert "/text-to-speech/json-voice/" in http.urls[0]


def test_mock_ignores_voice_requirement(tmp_path):
    result = run_scene(SAMPLE, tmp_path / "out", render=FakeRender())  # voice_id "mock", mock 모드
    assert result["tts_mode"] == "mock"


def test_cli_real_without_voice_exit_1_and_no_factory(tmp_path, monkeypatch, no_network, capsys):
    def boom(settings):
        raise AssertionError("get_tts 가 호출되면 안 됨")

    monkeypatch.setattr(scene, "get_tts", boom)
    assert scene.main([str(SAMPLE), "--out", str(tmp_path / "r"), "--tts", "real"]) == 1
    assert NEED_VOICE in capsys.readouterr().err


def test_cli_voice_option_reaches_request(tmp_path, monkeypatch, no_network):
    http = FakeHttp()
    monkeypatch.setattr(scene, "get_tts", lambda settings: _real(tmp_path, http))
    monkeypatch.setattr(
        scene.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "", "")
    )
    assert scene.main([str(SAMPLE), "--out", str(tmp_path / "r"), "--tts", "real", "--voice", "v-42"]) == 0
    assert "/text-to-speech/v-42/" in http.urls[0]

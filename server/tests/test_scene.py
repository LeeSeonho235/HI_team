import json
import subprocess
from pathlib import Path

import pytest

from pipeline import scene
from pipeline.scene import RenderError, SceneInputError, run_scene
from providers.base import TTSResult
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
    assert set(props) == {"title", "bullets", "audioSrc", "durationInSeconds", "cues"}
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


@pytest.mark.parametrize("bullets", [["a", "b"], ["a", "b", "c", "d"], []])
def test_bullets_must_be_three(tmp_path, bullets):
    render = FakeRender()
    with pytest.raises(SceneInputError, match="3개"):
        run_scene(_write(tmp_path, bullets=bullets), tmp_path / "out", render=render)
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

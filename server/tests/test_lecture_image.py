"""lecture.py 의 그림 처리: scenes/NN/media 복사, 렌더 전 사전 검사, 렌더 캐시 지문. 실제 호출 없음 (가짜 렌더·ffprobe·ffmpeg)."""

import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image

from media.images import sha8
from pipeline import lecture
from pipeline.lecture import run_lecture
from pipeline.scene import RenderError, SceneInputError
from providers.tts.mock import MockTTS

from tests.test_lecture import Fakes

SCRIPT_IMG = "{{e1}}이 그림을 보면 흐름이 보여요. 이어서 {{e2}}캡션 하나를 볼게요. 마지막은 {{e3}}캡션 둘이에요."
SCRIPT_PLAIN = "{{e1}}하나부터 볼게요. 이어서 {{e2}}둘을 볼게요. 마지막은 {{e3}}셋이에요. 천천히 짚어 볼게요."


def png(path, color=(200, 30, 60), size=(64, 48)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def image_scene(**kw):
    base = {"section": "A", "title": "그림", "template": "image_focus", "bullets": ["캡션 하나", "캡션 둘"],
            "image": {"path": "media/fig.png"}, "script": SCRIPT_IMG, "voice_id": "mock"}  # fmt: skip
    return {**base, **kw}


def plain_scene(**kw):
    return {**{"section": "A", "title": "일반", "bullets": ["하나", "둘", "셋"], "script": SCRIPT_PLAIN, "voice_id": "mock"}, **kw}


def write_lecture(tmp_path, scenes, with_file=True):
    if with_file:
        png(tmp_path / "media" / "fig.png")
    p = tmp_path / "scenes.json"
    p.write_text(json.dumps({"scenes": scenes}, ensure_ascii=False), encoding="utf-8")
    return p


def go(tmp_path, scenes, fakes=None, with_file=True, **kw):
    fakes = fakes or Fakes()
    p = write_lecture(tmp_path, scenes, with_file)
    res = run_lecture(p, tmp_path / "out", tts=MockTTS(), render=fakes.render, probe=fakes.probe, concat=fakes.concat, **kw)
    return res, fakes


# ---------------------------------------------------------------- 씬 폴더별 복사


def test_image_is_copied_into_scene_folder_with_relative_path(tmp_path):
    res, fakes = go(tmp_path, [plain_scene(), image_scene()])
    sdir = tmp_path / "out" / "scenes" / "02"
    assert (sdir / "media" / "fig.png").read_bytes() == (tmp_path / "media" / "fig.png").read_bytes()
    in_json = json.loads((sdir / "in.json").read_text(encoding="utf-8"))
    assert in_json["image"] == {"path": "media/fig.png"}  # in.json 기준 상대경로, '..' 없음
    assert not (tmp_path / "out" / "scenes" / "01" / "media").exists()  # 그림 없는 씬엔 만들지 않는다
    blob = (tmp_path / "media" / "fig.png").read_bytes()
    assert (sdir / "public" / "images" / f"img_{sha8(blob)}.png").read_bytes() == blob
    assert len(fakes.renders) == 2 and len(res["lectures"]) == 1


def test_two_scenes_may_use_the_same_picture(tmp_path):
    go(tmp_path, [image_scene(), image_scene(title="또 그림")])
    for n in ("01", "02"):
        assert (tmp_path / "out" / "scenes" / n / "media" / "fig.png").is_file()


def test_lecture_json_has_no_absolute_paths(tmp_path):
    go(tmp_path, [plain_scene(), image_scene()])
    for f in (tmp_path / "out" / "scenes" / "02" / "in.json", tmp_path / "out" / "scenes" / "02" / "props.json",
              tmp_path / "out" / "scenes" / "02" / "result.json"):  # fmt: skip
        raw = f.read_text(encoding="utf-8")
        assert str(tmp_path) not in raw


# ---------------------------------------------------------------- 렌더 전에 막는 것


def test_missing_image_file_stops_before_any_render(tmp_path):
    fakes = Fakes()
    with pytest.raises(SceneInputError, match="씬 2: .*찾을 수 없"):
        go(tmp_path, [plain_scene(), image_scene()], fakes, with_file=False)
    assert fakes.renders == [] and not (tmp_path / "out" / "scenes" / "01" / "clip.mp4").exists()


def test_bad_image_path_stops_before_any_render(tmp_path):
    fakes = Fakes()
    with pytest.raises(SceneInputError, match="씬 2"):
        go(tmp_path, [plain_scene(), image_scene(image={"path": "../fig.png"})], fakes)
    assert fakes.renders == []


def test_unrenderable_template_stops_before_any_render_or_tts(tmp_path):
    fakes = Fakes()

    class Gate:
        supports = frozenset({"title_bullets"})

        def __call__(self, *a):
            fakes.render(*a)

    class SpyTTS(MockTTS):
        calls = 0

        def synthesize(self, *a):
            SpyTTS.calls += 1
            return super().synthesize(*a)

    p = write_lecture(tmp_path, [plain_scene(), image_scene()])
    with pytest.raises(RenderError, match="씬 2: image_focus"):
        run_lecture(p, tmp_path / "out", tts=SpyTTS(), render=Gate(), probe=fakes.probe, concat=fakes.concat)
    assert fakes.renders == [] and SpyTTS.calls == 0  # 씬 1 도 렌더·TTS 하지 않는다


def test_validate_lecture_input_passes_image_scene():
    scenes = lecture.validate_lecture_input({"scenes": [image_scene()]})
    assert scenes[0]["image"] == {"path": "media/fig.png"}
    with pytest.raises(SceneInputError, match="씬 1"):
        lecture.validate_lecture_input({"scenes": [image_scene(image=None)]})


# ---------------------------------------------------------------- 렌더 캐시 지문


def _fp_setup(tmp_path, image_bytes=None, image_name="img_aaaaaaaa.png", props="{\"a\": 1}"):
    pub = tmp_path / "public"
    (pub / "audio").mkdir(parents=True, exist_ok=True)
    (pub / "audio" / "scene.wav").write_bytes(b"RIFFaudio")
    if image_bytes is not None:
        (pub / "images").mkdir(exist_ok=True)
        (pub / "images" / image_name).write_bytes(image_bytes)
    pp = tmp_path / "props.json"
    pp.write_text(props)
    return pp, pub


class CountingRender:
    def __init__(self):
        self.n = 0

    def __call__(self, props_path, public_dir, out_mp4):
        self.n += 1
        out_mp4.write_text("mp4")


def test_fingerprint_changes_when_only_image_bytes_change(tmp_path):
    render = CountingRender()
    wrapper, hits = lecture.cached_renderer(render)
    out = tmp_path / "clip.mp4"
    pp, pub = _fp_setup(tmp_path, b"image-v1")
    wrapper(pp, pub, out)
    wrapper(pp, pub, out)
    assert render.n == 1 and hits[out] is True  # 같은 바이트 -> 캐시 적중
    (pub / "images" / "img_aaaaaaaa.png").write_bytes(b"image-v2")  # props·파일명은 그대로, 바이트만 다름
    wrapper(pp, pub, out)
    assert render.n == 2 and hits[out] is False


def test_fingerprint_changes_when_image_is_added_or_removed(tmp_path):
    render = CountingRender()
    wrapper, _ = lecture.cached_renderer(render)
    out = tmp_path / "clip.mp4"
    pp, pub = _fp_setup(tmp_path)
    wrapper(pp, pub, out)
    _fp_setup(tmp_path, b"img")
    wrapper(pp, pub, out)
    assert render.n == 2


def test_fingerprint_without_images_equals_the_old_formula(tmp_path):
    """그림이 없는 씬은 그림 지원을 넣기 전과 같은 지문이다 (기존 클립 캐시가 이 변경 때문에 깨지지 않는다)."""
    render = CountingRender()
    wrapper, _ = lecture.cached_renderer(render)
    out = tmp_path / "clip.mp4"
    pp, pub = _fp_setup(tmp_path)
    wrapper(pp, pub, out)
    h = hashlib.sha256(lecture._renderer_source_hash().encode())
    h.update(pp.read_bytes())
    h.update(b"RIFFaudio")
    assert out.with_suffix(".fingerprint").read_text() == h.hexdigest()


def test_wrapper_forwards_supports():
    class R:
        supports = frozenset({"x"})

        def __call__(self, *a):
            pass

    assert lecture.cached_renderer(R())[0].supports == frozenset({"x"})
    assert lecture.cached_renderer(CountingRender())[0].supports is None


def test_second_run_hits_render_cache_with_image(tmp_path):
    # 가짜 렌더러를 캐시 래퍼로 감싼 실제 흐름: 같은 입력으로 두 번 돌리면 두 번째는 렌더하지 않는다
    scenes = [plain_scene(), image_scene()]
    fakes1 = Fakes()
    go(tmp_path, scenes, fakes1)
    fakes2 = Fakes()
    res, _ = go(tmp_path, scenes, fakes2)
    assert len(fakes1.renders) == 2 and len(fakes2.renders) == 0
    png(tmp_path / "media" / "fig.png", color=(1, 2, 3))  # 그림만 바뀜
    fakes3 = Fakes()
    go(tmp_path, scenes, fakes3, with_file=False)
    assert len(fakes3.renders) == 1  # 그림 씬만 다시 렌더

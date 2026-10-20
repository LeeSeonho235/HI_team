"""scene.py 의 그림(image_focus) 처리 + 렌더러 지원 템플릿 게이트 + label. 실제 호출 없음 (가짜 렌더러·MockTTS, 생성한 단색 png 만 사용)."""

import json
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from media.images import sha8
from media.templates import RENDERABLE, TEMPLATES
from pipeline import scene
from pipeline.scene import RenderError, SceneInputError, check_renderable, run_scene
from providers.tts.mock import MockTTS

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "scene_example.json"
SCRIPT = "{{e1}}이 그림을 보면 흐름이 보여요. 이어서 {{e2}}캡션 하나를 볼게요. 마지막은 {{e3}}캡션 둘이에요."


class FakeRender:
    def __init__(self, supports=None):
        self.calls = []
        if supports is not None:
            self.supports = supports

    def __call__(self, props_path, public_dir, out_mp4):
        self.calls.append({"props": json.loads(props_path.read_text(encoding="utf-8")), "public": public_dir, "out": out_mp4})


class SpyTTS(MockTTS):
    def __init__(self):
        self.texts = []

    def synthesize(self, text, voice_id, settings):
        self.texts.append(text)
        return super().synthesize(text, voice_id, settings)


def png(path, size=(64, 48), color=(200, 30, 60), fmt="PNG"):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, format=fmt)
    return path


def write_scene(tmp_path, with_file=True, **overrides):
    if with_file:
        png(tmp_path / "media" / "fig.png")
    data = {"title": "그림 제목", "template": "image_focus", "bullets": ["캡션 하나", "캡션 둘"],
            "image": {"path": "media/fig.png"}, "script": SCRIPT, "voice_id": "mock"}  # fmt: skip
    data.update(overrides)
    p = tmp_path / "in.json"
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return p


# ---------------------------------------------------------------- props / public


def test_image_props_and_public_file(tmp_path):
    render = FakeRender()
    result = run_scene(write_scene(tmp_path), tmp_path / "out", render=render)
    blob = (tmp_path / "media" / "fig.png").read_bytes()
    name = f"img_{sha8(blob)}.png"
    props = render.calls[0]["props"]
    assert props["template"] == "image_focus" and props["bullets"] == ["캡션 하나", "캡션 둘"]
    assert props["image"] == {"src": f"images/{name}", "width": 64, "height": 48}
    assert (tmp_path / "out" / "public" / "images" / name).read_bytes() == blob
    assert result["image"] == {"file": f"images/{name}", "width": 64, "height": 48}
    saved = (tmp_path / "out" / "props.json").read_text(encoding="utf-8")
    assert str(tmp_path) not in saved and "/tmp/" not in saved  # 절대경로 없음
    assert list(props) == ["template", "title", "bullets", "image", "audioSrc", "durationInSeconds", "cues"]


def test_size_comes_from_bytes_not_from_input_json(tmp_path):
    p = write_scene(tmp_path, image={"path": "media/fig.png", "width": 9999, "height": 1})
    render = FakeRender()
    run_scene(p, tmp_path / "out", render=render)
    assert (render.calls[0]["props"]["image"]["width"], render.calls[0]["props"]["image"]["height"]) == (64, 48)


def test_image_cues_target_e1_first(tmp_path):
    render = FakeRender()
    result = run_scene(write_scene(tmp_path), tmp_path / "out", render=render)
    assert [c["target"] for c in result["cues"]] == ["e1", "e2", "e3"]
    assert result["cues"] == sorted(result["cues"], key=lambda c: c["t"])


def test_picture_only_scene(tmp_path):
    p = write_scene(tmp_path, bullets=[], script="{{e1}}이 그림을 보면 구조가 보여요. 천천히 하나씩 짚어 볼게요.")
    render = FakeRender()
    result = run_scene(p, tmp_path / "out", render=render)
    assert render.calls[0]["props"]["bullets"] == [] and [c["target"] for c in result["cues"]] == ["e1"]


def test_same_bytes_give_same_public_name(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for d in (a, b):
        d.mkdir()
    ra, rb = FakeRender(), FakeRender()
    run_scene(write_scene(a), a / "out", render=ra)
    run_scene(write_scene(b), b / "out", render=rb)
    assert ra.calls[0]["props"]["image"] == rb.calls[0]["props"]["image"]


def test_public_images_are_cleared_between_runs(tmp_path):
    out = tmp_path / "out"
    render = FakeRender()
    run_scene(write_scene(tmp_path), out, render=render)
    first = {f.name for f in (out / "public" / "images").iterdir()}
    png(tmp_path / "media" / "fig.png", color=(1, 2, 3))  # 같은 경로, 다른 바이트
    run_scene(write_scene(tmp_path, with_file=False), out, render=render)
    second = {f.name for f in (out / "public" / "images").iterdir()}
    assert len(first) == len(second) == 1 and first != second  # 이전 그림이 남지 않는다
    run_scene(write_scene(tmp_path, template="title_bullets", image=None, bullets=["a"], script="{{e1}}하나. 천천히 가요 정말로요."),
              out, render=render)
    assert not (out / "public" / "images").exists()


def test_scene_without_image_keeps_old_props_and_no_images_dir(tmp_path):
    render = FakeRender()
    run_scene(SAMPLE, tmp_path / "out", render=render)
    assert list(render.calls[0]["props"]) == ["template", "title", "bullets", "audioSrc", "durationInSeconds", "cues"]
    assert not (tmp_path / "out" / "public" / "images").exists()
    assert "image" not in json.loads((tmp_path / "out" / "result.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 거절 사례


@pytest.mark.parametrize(
    ("overrides", "needle"),
    [
        ({"image": None}, "image 가 필요합니다"),  # 그림이 필요한데 없는 image_focus
        ({"template": "title_bullets"}, "image 를 쓸 수 없습니다"),  # 그림이 있는데 title_bullets
        ({"bullets": ["a", "b", "c", "d"]}, "0~3개"),
        ({"image": {"path": "/etc/fig.png"}}, "절대경로"),
        ({"image": {"path": "../fig.png"}}, r"\.\."),
        ({"image": {"path": "media/fig.bmp"}}, "확장자"),
        ({"image": "media/fig.png"}, "객체"),
    ],
)
def test_invalid_image_scene_never_synthesizes_or_renders(tmp_path, overrides, needle):
    render, tts = FakeRender(), SpyTTS()
    with pytest.raises(SceneInputError, match=needle):
        run_scene(write_scene(tmp_path, **overrides), tmp_path / "out", tts=tts, render=render)
    assert render.calls == [] and tts.texts == []


def test_missing_image_file(tmp_path):
    render, tts = FakeRender(), SpyTTS()
    with pytest.raises(SceneInputError, match="찾을 수 없"):
        run_scene(write_scene(tmp_path, with_file=False), tmp_path / "out", tts=tts, render=render)
    assert render.calls == [] and tts.texts == []


def test_format_must_match_extension(tmp_path):
    png(tmp_path / "media" / "fig.png", fmt="JPEG")  # jpeg 바이트에 png 확장자
    render, tts = FakeRender(), SpyTTS()
    with pytest.raises(SceneInputError, match="다릅니다"):
        run_scene(write_scene(tmp_path, with_file=False), tmp_path / "out", tts=tts, render=render)
    assert tts.texts == []


def test_symlink_escape_is_rejected(tmp_path):
    base = tmp_path / "base"
    png(tmp_path / "outside" / "fig.png")
    (base / "media").mkdir(parents=True)
    (base / "media" / "fig.png").symlink_to(tmp_path / "outside" / "fig.png")
    with pytest.raises(SceneInputError, match="밖"):
        run_scene(write_scene(base, with_file=False), base / "out", render=FakeRender())


# ---------------------------------------------------------------- 렌더러 지원 템플릿 게이트 (RENDERABLE 은 계약의 8개 전부, 게이트 동작은 supports 를 좁혀서 확인)


def test_validate_input_checks_contract_not_renderer_support():  # 렌더 가능 여부와 무관하게 계약만 본다
    scene.validate_input({"title": "t", "script": "s", "template": "steps", "bullets": ["a", "b"]})  # 검증은 통과
    scene.validate_input({"title": "t", "script": "s", "template": "section_title", "bullets": []})


@pytest.mark.parametrize("template", ["steps", "cards"])
def test_gate_blocks_unrenderable_template_before_tts_and_render(tmp_path, template):
    render, tts = FakeRender(supports=frozenset({"title_bullets"})), SpyTTS()
    p = write_scene(tmp_path, with_file=False, template=template, image=None, bullets=["a", "b"],
                    script="{{e1}}하나를 봐요. 이어서 {{e2}}둘을 봐요 정말로요.")  # fmt: skip
    with pytest.raises(RenderError, match="아직 렌더러에 구현되지 않았습니다"):
        run_scene(p, tmp_path / "out", tts=tts, render=render)
    assert tts.texts == [] and render.calls == []
    assert not (tmp_path / "out" / "props.json").exists()


def test_gate_blocks_image_focus_when_renderer_lacks_it(tmp_path):
    render, tts = FakeRender(supports=frozenset({"title_bullets"})), SpyTTS()
    with pytest.raises(RenderError, match="image_focus"):
        run_scene(write_scene(tmp_path), tmp_path / "out", tts=tts, render=render)
    assert tts.texts == [] and render.calls == []


def test_fake_renderer_without_supports_accepts_any_template(tmp_path):
    render = FakeRender()
    assert not hasattr(render, "supports")
    p = write_scene(tmp_path, with_file=False, template="steps", image=None, bullets=["a", "b"],
                    script="{{e1}}하나를 봐요. 이어서 {{e2}}둘을 봐요 정말로요.")  # fmt: skip
    run_scene(p, tmp_path / "out", render=render)
    assert render.calls[0]["props"]["template"] == "steps"


def test_real_renderer_gates_before_tts_when_supports_is_narrowed(tmp_path, monkeypatch):
    assert scene.remotion_render.supports is RENDERABLE
    monkeypatch.setattr(scene.remotion_render, "supports", frozenset({"title_bullets", "image_focus"}))  # 렌더러가 덜 구현된 상황

    def no_subprocess(*a, **k):
        raise AssertionError("렌더러를 실행하면 안 된다")

    monkeypatch.setattr(scene.subprocess, "run", no_subprocess)
    tts = SpyTTS()
    p = write_scene(tmp_path, with_file=False, template="section_title", image=None, bullets=[], script="제목을 볼게요 정말로요.")
    with pytest.raises(RenderError, match="section_title"):
        run_scene(p, tmp_path / "out", tts=tts)  # render 기본값 = 실제 remotion_render
    assert tts.texts == []


def test_check_renderable_helper():
    check_renderable(object(), "steps")  # 선언 없음 -> 통과
    check_renderable(FakeRender(supports=frozenset({"a"})), "a")
    with pytest.raises(RenderError):
        check_renderable(FakeRender(supports=frozenset({"a"})), "b")


def test_remotion_render_passes_composition_id(tmp_path, monkeypatch):
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(scene.subprocess, "run", fake_run)
    run_scene(SAMPLE, tmp_path / "out")
    assert scene.COMPOSITION_ID == "Scene" and "Scene" in seen["cmd"]
    assert seen["cmd"][:5] == ["npx", "remotion", "render", "src/index.ts", "Scene"]


def test_every_contract_template_is_renderable():
    assert RENDERABLE == set(TEMPLATES)
    assert scene.remotion_render.supports == RENDERABLE
    for t in TEMPLATES:
        check_renderable(scene.remotion_render, t)  # 8개 모두 통과


def test_narrowed_supports_blocks_the_rest(monkeypatch):
    narrowed = frozenset({"title_bullets", "image_focus"})
    monkeypatch.setattr(scene.remotion_render, "supports", narrowed)
    for t in set(TEMPLATES) - narrowed:
        with pytest.raises(RenderError):
            check_renderable(scene.remotion_render, t)


# ---------------------------------------------------------------- label


def test_label_is_passed_to_props_after_title(tmp_path):
    render = FakeRender()
    p = write_scene(tmp_path, with_file=False, template="section_title", image=None, bullets=[], label="SECTION 2 · 하위 계층",
                    script="이번에는 하위 계층 이야기를 해볼게요.")  # fmt: skip
    run_scene(p, tmp_path / "out", render=render)
    assert list(render.calls[0]["props"])[:3] == ["template", "title", "label"]
    assert render.calls[0]["props"]["label"] == "SECTION 2 · 하위 계층"


def test_no_label_means_no_label_key(tmp_path):
    render = FakeRender()
    run_scene(SAMPLE, tmp_path / "out", render=render)
    assert "label" not in render.calls[0]["props"]
    p = write_scene(tmp_path, with_file=False, template="section_title", image=None, bullets=[], label=None, script="제목을 볼게요 정말로요.")
    run_scene(p, tmp_path / "out2", render=render)
    assert "label" not in render.calls[1]["props"]  # null 은 없는 것과 같다


@pytest.mark.parametrize("label", ["", "   ", 3, ["a"], "가" * 41])
def test_invalid_label_is_rejected_before_tts(tmp_path, label):
    render, tts = FakeRender(), SpyTTS()
    p = write_scene(tmp_path, with_file=False, template="section_title", image=None, bullets=[], label=label, script="제목을 볼게요 정말로요.")
    with pytest.raises(SceneInputError, match="label"):
        run_scene(p, tmp_path / "out", tts=tts, render=render)
    assert render.calls == [] and tts.texts == []


# ---------------------------------------------------------------- prepare_public_dir


def test_prepare_public_dir_writes_images(tmp_path):
    pub = scene.prepare_public_dir(tmp_path / "pub", b"RIFF", (("img_ab.png", b"x"), ("img_cd.png", b"y")))
    assert sorted(f.name for f in (pub / "images").iterdir()) == ["img_ab.png", "img_cd.png"]
    pub = scene.prepare_public_dir(tmp_path / "pub", b"RIFF")
    assert not (pub / "images").exists()

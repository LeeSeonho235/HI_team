"""자막 크기 (scenes.json 의 "subtitle": {"scale": 퍼센트}): 규칙, 씬 렌더 props, edit_scene 의 자막 크기 수정.

가짜 렌더러와 MockTTS, 진짜 음성 결과는 가짜 HTTP 를 꽂은 ElevenLabsTTS(진짜 캐시 코드)만 쓴다. 실제 API 호출 없음 (네트워크 함수는 autouse 로 막는다).
"""

import json
import shutil
from pathlib import Path

import pytest
from test_deck_to_video import GOOD
from test_edit_scene import CountingRender, make_result, snapshot
from test_edit_scene_real import FakeHttp, make_real_result, make_tts

from media.subtitles import (
    MAX_LINE_CHARS,
    check_subtitle,
    subtitle_lift_max,
    subtitle_scene_value,
    SubtitleStyleError,
    check_subtitle_style,
    scene_subtitle_scale,
    scene_subtitles,
    subtitle_max_line,
    subtitle_render_style,
)
from pipeline.edit_scene import EditError, apply_scene_edit
from pipeline.scene import SceneInputError, run_scene

pytestmark = pytest.mark.skipif(not GOOD.exists(), reason="samples/ missing")

OLD = "잠깐 숨을 고르고 이어 갈게요."
NEW = "잠시 쉬었다가 다음 내용으로 넘어갈게요."
SCENE = 3  # title_bullets


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 네트워크 호출 시도")

    monkeypatch.setattr("providers.llm.claude._urllib_post", boom)
    monkeypatch.setattr("providers.tts.elevenlabs._urllib_post", boom)


# ---------------------------------------------------------------- 규칙 (media/subtitles.py)


@pytest.mark.parametrize("scale", range(80, 145, 5))
def test_scale_range_and_step_are_accepted(scale):
    assert check_subtitle_style({"scale": scale}, "title_bullets") == scale


@pytest.mark.parametrize("style", [{"scale": 75}, {"scale": 145}, {"scale": 82}, {"scale": 0}, {"scale": -100}])
def test_scale_out_of_range_is_refused(style):
    with pytest.raises(SubtitleStyleError) as e:
        check_subtitle_style(style, "title_bullets")
    assert e.value.code == "subtitle_out_of_range"


@pytest.mark.parametrize("style", [None, {}, [], "120", {"scale": "120"}, {"scale": 1.2}, {"scale": 120.0}, {"scale": True},
                                   {"scale": None}, {"scale": 120, "lift": "20"}, {"scale": 120, "lift": 2.5}, {"position": "top"}])  # fmt: skip
def test_bad_shape_is_refused(style):
    with pytest.raises(SubtitleStyleError) as e:
        check_subtitle(style, "title_bullets")  # 크기·위치 모두 검사
    assert e.value.code == "subtitle_invalid"


def test_image_focus_is_100_or_less():
    assert check_subtitle_style({"scale": 80}, "image_focus") == 80
    assert check_subtitle_style({"scale": 100}, "image_focus") == 100
    with pytest.raises(SubtitleStyleError) as e:
        check_subtitle_style({"scale": 105}, "image_focus")
    assert e.value.code == "subtitle_out_of_range"
    assert check_subtitle_style({"scale": 140}, "slide_image") == 140  # slide_image 는 그림이 띠 위로 줄어든다 (렌더러)


def test_scene_scale_defaults_to_100_without_key():
    assert scene_subtitle_scale({"template": "cards"}) == 100
    assert scene_subtitle_scale({"template": "cards", "subtitle": {"scale": 120}}) == 120
    with pytest.raises(SubtitleStyleError):
        scene_subtitle_scale({"template": "image_focus", "subtitle": {"scale": 120}})


@pytest.mark.parametrize(("scale", "chars"), [(80, 34), (95, 34), (100, 34), (105, 32), (120, 28), (135, 25), (140, 24)])
def test_max_line_is_floor_34_over_scale(scale, chars):
    assert subtitle_max_line(scale) == chars


def test_render_style_is_none_at_default():
    assert subtitle_render_style(100) is None
    assert subtitle_render_style(120) == {"scale": 1.2}
    assert subtitle_render_style(80) == {"scale": 0.8}


def _timed(text: str) -> list[list[float]]:
    return [[i * 0.1, (i + 1) * 0.1] for i in range(len(text))]


def test_scene_subtitles_default_max_line_is_unchanged():
    text = "머신러닝은 데이터에서 규칙을 스스로 찾아내는 방법이에요. 그래서 먼저 목적을 정해요."  # 첫 문장 30자: 34자면 한 자막, 24자면 둘
    base = scene_subtitles(text, [], _timed(text), 10.0, 12.0)
    assert scene_subtitles(text, [], _timed(text), 10.0, 12.0, max_line=MAX_LINE_CHARS) == base
    small = scene_subtitles(text, [], _timed(text), 10.0, 12.0, max_line=subtitle_max_line(140))
    assert all(len(line) <= 24 for c in small.cues for line in c["lines"])
    assert all(len(c["lines"]) == 1 for c in small.cues)
    assert len(small.cues) > len(base.cues)
    assert small.cues[0]["start"] == base.cues[0]["start"] and small.cues[-1]["end"] == base.cues[-1]["end"]


def test_run_scene_refuses_bad_style_before_tts(tmp_path):
    calls = []

    class Tts:
        def synthesize(self, *a):
            calls.append(a)
            raise AssertionError("TTS 를 부르면 안 된다")

    data = {"template": "title_bullets", "title": "제목", "script": "안녕하세요{{e1}} 반가워요.", "bullets": ["첫째"],
            "burnSubtitles": True, "subtitle": {"scale": 200}}  # fmt: skip
    (tmp_path / "in.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    r = CountingRender()
    with pytest.raises(SceneInputError):
        run_scene(tmp_path / "in.json", tmp_path / "out", tts=Tts(), render=r)
    assert calls == [] and r.scenes == []


# ---------------------------------------------------------------- edit_scene (자막 크기 수정)


@pytest.fixture(scope="module")
def built_burn(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("burn") / "run"
    make_result(out, subtitles="burn")
    return out


@pytest.fixture
def burn(built_burn, tmp_path) -> Path:
    out = tmp_path / "run"
    shutil.copytree(built_burn, out, symlinks=True)
    return out


def scene_with(out: Path, template: str) -> int:
    """그 템플릿인 첫 씬 번호 (1부터)."""
    found = [n for n, s in enumerate(scenes_of(out), 1) if s.get("template") == template]
    assert found, f"샘플 덱에 {template} 씬이 없다"
    return found[0]


def scenes_of(out: Path) -> list[dict]:
    return json.loads((out / "3_script/scenes.json").read_text(encoding="utf-8"))["scenes"]


def props_of(out: Path, n: int) -> dict:
    return json.loads((out / f"4_lecture/scenes/{n:02d}/props.json").read_text(encoding="utf-8"))


def audio_bytes(out: Path) -> dict[str, bytes]:
    """씬마다 음성 파일 (scene.wav, public 폴더의 audio/scene.*) 바이트."""
    return {str(p.relative_to(out)): p.read_bytes() for p in sorted((out / "4_lecture/scenes").rglob("scene.*"))
            if p.is_file() and p.suffix != ".mp4"}  # fmt: skip


def subtitle_files(out: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted((out / "4_lecture").glob("lecture_*.*")) if p.suffix in (".vtt", ".srt")}


def run_edit(out: Path, scene: int, changes: dict, render: CountingRender | None = None, **kw) -> dict:
    r = render or CountingRender()
    return apply_scene_edit(out, scene, changes, render=r, probe=r.probe, concat=r.concat, say=lambda m: None, **kw)


def test_subtitle_only_renders_that_scene_and_keeps_audio(burn):
    before_scenes, before_audio, before_files = scenes_of(burn), audio_bytes(burn), subtitle_files(burn)
    assert before_files and before_audio
    r = CountingRender()
    entry = run_edit(burn, SCENE, {"subtitle": {"scale": 120}}, r)
    assert r.scenes == [SCENE] and entry["rendered_scenes"] == [SCENE] and entry["changed"] is True and entry["state"] == "done"
    assert entry["kind"] == "subtitle" and entry["subtitle"] == {"before": 100, "after": 120}
    assert "tts_mode" not in entry and entry["before_chars"] == entry["after_chars"]
    after_scenes = scenes_of(burn)
    assert after_scenes[SCENE - 1] == {**before_scenes[SCENE - 1], "subtitle": {"scale": 120}}
    assert [s for i, s in enumerate(after_scenes) if i != SCENE - 1] == [s for i, s in enumerate(before_scenes) if i != SCENE - 1]
    assert audio_bytes(burn) == before_audio  # 음성은 다시 만들지 않는다 (같은 글자 -> 같은 음성)
    assert subtitle_files(burn) == before_files  # 강의 vtt/srt 는 34자 그대로
    props = props_of(burn, SCENE)
    assert props["subtitleStyle"] == {"scale": 1.2}
    assert all(len(line) <= 28 for c in props["subtitles"] for line in c["lines"])
    assert all("subtitleStyle" not in props_of(burn, n) for n in range(1, len(after_scenes) + 1) if n != SCENE)
    hist = json.loads((burn / "edits/history.json").read_text(encoding="utf-8"))
    assert hist["edits"][-1]["kind"] == "subtitle" and hist["edits"][-1]["subtitle"] == {"before": 100, "after": 120}


def test_subtitle_only_makes_no_new_tts_text(burn, monkeypatch):
    """mock: 씬마다 MockTTS 가 불리지만 음성 글자는 처음과 같다 (진짜 음성이면 모두 캐시 적중, 아래 진짜 음성 테스트)."""
    from providers.tts.mock import MockTTS

    texts: list[str] = []
    orig = MockTTS.synthesize
    monkeypatch.setattr(MockTTS, "synthesize", lambda self, text, *a, **k: texts.append(text) or orig(self, text, *a, **k))
    run_edit(burn, SCENE, {"subtitle": {"scale": 140}})
    first = list(texts)
    texts.clear()
    run_edit(burn, SCENE, {"subtitle": {"scale": 80}})
    assert texts == first and len(first) == len(scenes_of(burn))


def test_script_and_subtitle_together_match_script_only(built_burn, tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    shutil.copytree(built_burn, a, symlinks=True)
    shutil.copytree(built_burn, b, symlinks=True)
    new = scenes_of(a)[SCENE - 1]["script"].replace(OLD, NEW)
    assert new != scenes_of(a)[SCENE - 1]["script"]
    ra, rb = CountingRender(), CountingRender()
    ea = run_edit(a, SCENE, {"script": new}, ra)
    eb = run_edit(b, SCENE, {"script": new, "subtitle": {"scale": 120}}, rb)
    assert ra.scenes == rb.scenes == [SCENE]
    assert eb["kind"] == "script" and eb["subtitle"] == {"before": 100, "after": 120}
    assert {k: v for k, v in eb.items() if k not in ("subtitle", "at", "finished_at", "scenes_sha_after")} == \
        {k: v for k, v in ea.items() if k not in ("at", "finished_at", "scenes_sha_after")}  # fmt: skip
    assert scenes_of(b)[SCENE - 1] == {**scenes_of(a)[SCENE - 1], "subtitle": {"scale": 120}}
    assert audio_bytes(a) == audio_bytes(b) and subtitle_files(a) == subtitle_files(b)
    pa, pb = props_of(a, SCENE), props_of(b, SCENE)
    assert "subtitleStyle" not in pa and pb["subtitleStyle"] == {"scale": 1.2}
    assert {k: v for k, v in pa.items() if k != "subtitles"} == {k: v for k, v in pb.items() if k not in ("subtitles", "subtitleStyle")}


def test_script_only_edit_has_no_subtitle_traces(burn):
    new = scenes_of(burn)[SCENE - 1]["script"].replace(OLD, NEW)
    entry = run_edit(burn, SCENE, {"script": new})
    assert "subtitle" not in entry and entry["kind"] == "script"
    assert "subtitle" not in scenes_of(burn)[SCENE - 1] and "subtitleStyle" not in props_of(burn, SCENE)


def test_back_to_default_restores_scene_and_props_bytes(burn):
    scenes_before = (burn / "3_script/scenes.json").read_bytes()
    props_before = (burn / f"4_lecture/scenes/{SCENE:02d}/props.json").read_bytes()
    in_before = (burn / f"4_lecture/scenes/{SCENE:02d}/in.json").read_bytes()
    run_edit(burn, SCENE, {"subtitle": {"scale": 120}})
    assert (burn / f"4_lecture/scenes/{SCENE:02d}/props.json").read_bytes() != props_before
    r = CountingRender()
    entry = run_edit(burn, SCENE, {"subtitle": {"scale": 100}}, r)
    assert r.scenes == [SCENE] and entry["subtitle"] == {"before": 120, "after": 100}
    assert (burn / "3_script/scenes.json").read_bytes() == scenes_before  # 100 이면 "subtitle" 키를 지운다
    assert (burn / f"4_lecture/scenes/{SCENE:02d}/props.json").read_bytes() == props_before
    assert (burn / f"4_lecture/scenes/{SCENE:02d}/in.json").read_bytes() == in_before


def test_same_size_is_not_a_change(burn):
    before = snapshot(burn)
    r = CountingRender()
    entry = run_edit(burn, SCENE, {"subtitle": {"scale": 100}}, r)
    assert entry["changed"] is False and r.scenes == [] and snapshot(burn) == before


def test_dry_run_writes_nothing(burn):
    before = snapshot(burn)
    entry = run_edit(burn, SCENE, {"subtitle": {"scale": 130}}, dry_run=True)
    assert entry["changed"] is True and entry["dry_run"] is True and snapshot(burn) == before


@pytest.mark.parametrize(("scene", "style", "code"), [
    (SCENE, {"scale": 145}, "subtitle_out_of_range"),
    (SCENE, {"scale": 75}, "subtitle_out_of_range"),
    (SCENE, {"scale": 112}, "subtitle_out_of_range"),
    (SCENE, {"scale": "120"}, "subtitle_invalid"),
    (SCENE, {"scale": 120, "lift": "20"}, "subtitle_invalid"),
    (SCENE, {"scale": 120, "lift": 40}, "subtitle_out_of_range"),
    (SCENE, {"scale": 100, "lift": 7}, "subtitle_out_of_range"),
    ("image_focus", {"scale": 100, "lift": 5}, "subtitle_out_of_range"),
    ("image_focus", {"scale": 105}, "subtitle_out_of_range"),
])  # fmt: skip
def test_bad_subtitle_is_refused_without_writing(burn, scene, style, code):
    scene = scene_with(burn, scene) if isinstance(scene, str) else scene
    before = snapshot(burn)
    r = CountingRender()
    with pytest.raises(EditError) as e:
        run_edit(burn, scene, {"subtitle": style}, r)
    assert e.value.code == code and r.scenes == [] and snapshot(burn) == before


def test_image_focus_can_go_smaller(burn):
    r = CountingRender()
    n = scene_with(burn, "image_focus")
    entry = run_edit(burn, n, {"subtitle": {"scale": 80}}, r)
    assert r.scenes == [n] and props_of(burn, n)["subtitleStyle"] == {"scale": 0.8} and entry["changed"] is True


def test_unknown_change_is_still_refused(burn):
    before = snapshot(burn)
    with pytest.raises(EditError) as e:
        run_edit(burn, SCENE, {"subtitle": {"scale": 120}, "title": "새 제목"})
    assert e.value.code == "unsupported_change" and snapshot(burn) == before
    with pytest.raises(EditError) as e:
        run_edit(burn, SCENE, {})
    assert e.value.code == "unsupported_change"


@pytest.mark.parametrize("mode", [None, "file"])
def test_needs_burned_subtitles(tmp_path, mode):
    out = tmp_path / "run"
    make_result(out, **({"subtitles": mode} if mode else {}))
    before = snapshot(out)
    with pytest.raises(EditError) as e:
        run_edit(out, SCENE, {"subtitle": {"scale": 120}})
    assert e.value.code == "subtitle_not_burned" and snapshot(out) == before


# ---------------------------------------------------------------- 진짜 음성 결과: 자막 크기만 바꾸면 음성 요청 0


def test_real_result_subtitle_only_sends_no_tts_request(tmp_path, monkeypatch):
    out, cache, made = make_real_result(tmp_path / "base", subtitles="burn")
    assert made.texts  # 처음 만들 때는 가짜 HTTP 로 불렀다
    monkeypatch.setattr("providers.tts.elevenlabs.DEFAULT_CACHE_DIR", cache)
    before_audio = audio_bytes(out)
    http = FakeHttp()
    r = CountingRender()
    entry = run_edit(out, SCENE, {"subtitle": {"scale": 120}}, r, tts=make_tts(tmp_path, http), allow_real=True)
    assert http.texts == []  # 새 음성 요청 0 (모두 캐시)
    assert r.scenes == [SCENE] and entry["kind"] == "subtitle" and "tts_mode" not in entry and "speech_chars_new" not in entry
    assert audio_bytes(out) == before_audio
    assert props_of(out, SCENE)["subtitleStyle"] == {"scale": 1.2}


# ---------------------------------------------------------------- 자막 위치 (lift)

LIFT_MAX = {80: 70, 85: 65, 90: 60, 95: 55, 100: 50, 105: 45, 110: 45, 115: 40, 120: 35, 125: 30, 130: 25, 135: 20, 140: 20}


@pytest.mark.parametrize(("scale", "top"), LIFT_MAX.items())
def test_lift_max_keeps_the_band_top_at_914_or_below(scale, top):
    assert subtitle_lift_max(scale) == top
    assert 1052 - top - 84 * scale / 100 >= 914 and top % 5 == 0  # 안전 윗변 아래
    assert 1052 - (top + 5) - 84 * scale / 100 < 914  # 5 더 올리면 넘는다
    assert subtitle_lift_max(scale, "image_focus") == 0


def test_lift_rules():
    assert check_subtitle({"scale": 100}, "cards") == (100, 0)
    assert check_subtitle({"scale": 100, "lift": 50}, "cards") == (100, 50)
    assert check_subtitle({"lift": 30}, "cards") == (100, 30)  # 보낸 값이 새 모양 전체: 빠진 크기는 100
    assert check_subtitle({"scale": 140, "lift": 20}, "slide_image") == (140, 20)
    for style, template, code in [({"scale": 100, "lift": 55}, "cards", "subtitle_out_of_range"),
                                  ({"scale": 140, "lift": 25}, "cards", "subtitle_out_of_range"),
                                  ({"scale": 100, "lift": 3}, "cards", "subtitle_out_of_range"),
                                  ({"scale": 100, "lift": -5}, "cards", "subtitle_out_of_range"),
                                  ({"scale": 100, "lift": 5}, "image_focus", "subtitle_out_of_range"),
                                  ({"scale": 100, "lift": True}, "cards", "subtitle_invalid"),
                                  ({"scale": 100, "lift": None}, "cards", "subtitle_invalid")]:  # fmt: skip
        with pytest.raises(SubtitleStyleError) as e:
            check_subtitle(style, template)
        assert e.value.code == code, style
    assert check_subtitle({"scale": 100, "lift": 0}, "image_focus") == (100, 0)


def test_lift_values_for_props_and_scenes():
    assert subtitle_render_style(100, 0) is None
    assert subtitle_render_style(100, 50) == {"scale": 1.0, "lift": 50}
    assert subtitle_render_style(120, 0) == {"scale": 1.2}  # 위치 0 이면 lift 키 없음 (크기만 바꾼 것과 같다)
    assert subtitle_scene_value(100, 0) is None
    assert subtitle_scene_value(100, 50) == {"scale": 100, "lift": 50}
    assert subtitle_scene_value(120, 0) == {"scale": 120}


def test_lift_only_renders_that_scene_and_keeps_audio(burn):
    before_scenes, before_audio, before_files = scenes_of(burn), audio_bytes(burn), subtitle_files(burn)
    r = CountingRender()
    entry = run_edit(burn, SCENE, {"subtitle": {"scale": 100, "lift": 50}}, r)
    assert r.scenes == [SCENE] and entry["rendered_scenes"] == [SCENE] and entry["kind"] == "subtitle" and "tts_mode" not in entry
    assert entry["subtitle"] == {"before": 100, "after": 100, "lift": {"before": 0, "after": 50}}
    assert scenes_of(burn)[SCENE - 1] == {**before_scenes[SCENE - 1], "subtitle": {"scale": 100, "lift": 50}}
    assert audio_bytes(burn) == before_audio and subtitle_files(burn) == before_files
    props = props_of(burn, SCENE)
    assert props["subtitleStyle"] == {"scale": 1.0, "lift": 50}
    assert all(len(line) <= 34 for c in props["subtitles"] for line in c["lines"])  # 위치는 한 줄 글자 수를 바꾸지 않는다


def test_size_and_lift_then_back_to_default_restores_bytes(burn):
    scenes_before = (burn / "3_script/scenes.json").read_bytes()
    props_before = (burn / f"4_lecture/scenes/{SCENE:02d}/props.json").read_bytes()
    run_edit(burn, SCENE, {"subtitle": {"scale": 140, "lift": 20}})
    assert props_of(burn, SCENE)["subtitleStyle"] == {"scale": 1.4, "lift": 20}
    run_edit(burn, SCENE, {"subtitle": {"scale": 120}})  # 위치 0 으로: lift 키가 빠진다
    assert scenes_of(burn)[SCENE - 1]["subtitle"] == {"scale": 120} and props_of(burn, SCENE)["subtitleStyle"] == {"scale": 1.2}
    entry = run_edit(burn, SCENE, {"subtitle": {"scale": 100, "lift": 0}})
    assert entry["subtitle"] == {"before": 120, "after": 100}
    assert (burn / "3_script/scenes.json").read_bytes() == scenes_before
    assert (burn / f"4_lecture/scenes/{SCENE:02d}/props.json").read_bytes() == props_before


def test_real_result_lift_only_sends_no_tts_request(tmp_path, monkeypatch):
    out, cache, _ = make_real_result(tmp_path / "base", subtitles="burn")
    monkeypatch.setattr("providers.tts.elevenlabs.DEFAULT_CACHE_DIR", cache)
    before_audio = audio_bytes(out)
    http = FakeHttp()
    r = CountingRender()
    entry = run_edit(out, SCENE, {"subtitle": {"scale": 100, "lift": 50}}, r, tts=make_tts(tmp_path, http), allow_real=True)
    assert http.texts == [] and r.scenes == [SCENE] and "tts_mode" not in entry
    assert audio_bytes(out) == before_audio

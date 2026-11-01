"""edit_scene 의 진짜 음성 결과 수정 (allow_real): 가짜 HTTP 를 꽂은 ElevenLabsTTS(진짜 캐시 코드)와 가짜 렌더러만 쓴다. 실제 API 호출 없음.

mock 경로가 allow_real 이 없던 때와 같다는 골든 검사(run_lecture 인자, history 항목 키)도 여기 있다.
"""

import base64
import json
from pathlib import Path

import pytest
from test_deck_to_video import GOOD, SETTINGS, FakeRender

from core.config import get_settings
from media.cues import parse_markers
from media.speech import to_speech
from pipeline import edit_scene as es
from pipeline.deck_to_video import run_deck_to_video
from pipeline.edit_scene import EditError, apply_scene_edit
from providers.tts.elevenlabs import ElevenLabsTTS
from providers.tts.voice_config import tts_settings

pytestmark = pytest.mark.skipif(not GOOD.exists(), reason="samples/ missing")

OLD = "잠깐 숨을 고르고 이어 갈게요."
NEW = "잠시 쉬었다가 다음 내용으로 넘어갈게요."
VOICE = "V1"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 네트워크 호출 시도")

    monkeypatch.setattr("providers.llm.claude._urllib_post", boom)
    monkeypatch.setattr("providers.tts.elevenlabs._urllib_post", boom)


class FakeHttp:
    """ElevenLabs 자리의 가짜 http_post: 부른 글자를 기록하고, 글자마다 0.1초인 시각을 돌려준다."""

    def __init__(self) -> None:
        self.texts: list[str] = []
        self.urls: list[str] = []

    def __call__(self, url, headers, body):
        text = json.loads(body)["text"]
        self.texts.append(text)
        self.urls.append(url)
        n = len(text)
        al = {"characters": list(text), "character_start_times_seconds": [i * 0.1 for i in range(n)],
              "character_end_times_seconds": [(i + 1) * 0.1 for i in range(n)]}  # fmt: skip
        return 200, json.dumps({"audio_base64": base64.b64encode(b"\xff\xfb\x90\x00" + b"\x00" * 1600).decode(), "alignment": al}).encode()


def make_tts(tmp: Path, http: FakeHttp) -> ElevenLabsTTS:
    return ElevenLabsTTS("el-fake-key", http_post=http, cost_log_path=tmp / "cost.jsonl")  # 캐시는 DEFAULT_CACHE_DIR (테스트가 바꿔 둔다)


def speech_of(script: str) -> str:
    return to_speech(parse_markers(script)).text


def scenes(out: Path) -> list[dict]:
    return json.loads((out / "3_script/scenes.json").read_text(encoding="utf-8"))["scenes"]


def prime_cache(tts: ElevenLabsTTS, scene_list: list[dict], voice: str = VOICE) -> None:
    """각 씬의 음성을 미리 캐시에 넣는다 (앞뒤 글 전달이 꺼진 기본 설정)."""
    for s in scene_list:
        tts.synthesize(speech_of(s["script"]), voice, tts_settings(get_settings()))


def snapshot(out: Path) -> dict[str, bytes]:
    return {str(p.relative_to(out)): p.read_bytes() for p in sorted(out.rglob("*")) if p.is_file() and not p.is_symlink()}


class CountingRender(FakeRender):
    def __init__(self, fail_on: int | None = None):
        super().__init__(fail_on)
        self.scenes: list[int] = []

    def __call__(self, props_path, public_dir, out_mp4):
        self.scenes.append(int(Path(out_mp4).parent.name))
        super().__call__(props_path, public_dir, out_mp4)


def make_real_result(tmp: Path, **kw) -> tuple[Path, Path, FakeHttp]:
    """진짜 음성(가짜 http)으로 만든 결과 폴더와 그때의 음성 캐시 폴더."""
    cache = tmp / "tts_cache"
    import providers.tts.elevenlabs as el

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(el, "DEFAULT_CACHE_DIR", cache)
        http = FakeHttp()
        r = FakeRender()
        run_deck_to_video(GOOD, tmp / "run", render=r, probe=r.probe, concat=r.concat, settings=SETTINGS, say=lambda m: None,
                          tts_mode="real", voice=VOICE, tts=make_tts(tmp, http), yes=True, **kw)  # fmt: skip
    return tmp / "run", cache, http


@pytest.fixture
def real(tmp_path, monkeypatch):
    """진짜 음성(가짜 http)으로 만든 결과. 테스트마다 새로 만든다 (모듈 단위 fixture 는 저장소 .env 의 음성 설정을 읽어 캐시 키가 달라진다)."""
    out, cache, _ = make_real_result(tmp_path / "base")
    monkeypatch.setattr("providers.tts.elevenlabs.DEFAULT_CACHE_DIR", cache)
    return out


def edit(out: Path, scene: int, script: str, *, http: FakeHttp | None = None, render=None, tmp: Path | None = None, **kw) -> dict:
    r = render or CountingRender()
    http = http or FakeHttp()
    kw.setdefault("tts", make_tts(tmp or out.parent, http))
    return apply_scene_edit(out, scene, {"script": script}, render=r, probe=r.probe, concat=r.concat, say=lambda m: None, **kw)


# ---------------------------------------------------------------- 진짜 음성 수정

def test_real_result_is_refused_by_default(real):
    http = FakeHttp()
    before = snapshot(real)
    with pytest.raises(EditError) as ei:
        edit(real, 3, scenes(real)[2]["script"].replace(OLD, NEW), http=http)
    assert ei.value.code == "real_edit_not_supported" and http.texts == [] and snapshot(real) == before


def test_real_edit_calls_voice_only_for_the_edited_scene(real):
    http, render = FakeHttp(), CountingRender()
    script = scenes(real)[2]["script"].replace(OLD, NEW)
    before = scenes(real)
    entry = edit(real, 3, script, http=http, render=render, allow_real=True)
    assert http.texts == [speech_of(script)] and all(f"/{VOICE}/" in u for u in http.urls)  # 고친 씬 하나만, 원래 보이스로
    assert entry["tts_mode"] == "real" and entry["speech_chars_new"] == len(speech_of(script)) and entry["rendered_scenes"] == [3]
    assert scenes(real)[2]["script"] == script and [s["script"] for i, s in enumerate(scenes(real)) if i != 2] == [s["script"] for i, s in enumerate(before) if i != 2]
    result = json.loads((real / "deck_result.json").read_text(encoding="utf-8"))
    assert result["models"]["tts"] == "real" and result["models"]["voice_id"] == VOICE and result["edits"]["edited_scenes"] == [3]
    history = json.loads((real / "edits/history.json").read_text(encoding="utf-8"))
    assert history["edits"][0]["tts_mode"] == "real" and history["edits"][0]["state"] == "done"


def test_real_edit_does_not_touch_calls_tts_of_the_original_run(real):
    """Q7: deck_result.json 의 calls.tts(원래 실행 통계)는 그대로, 수정 숫자는 history 에만."""
    before = json.loads((real / "deck_result.json").read_text(encoding="utf-8"))["calls"]["tts"]
    edit(real, 3, scenes(real)[2]["script"].replace(OLD, NEW), allow_real=True)
    assert json.loads((real / "deck_result.json").read_text(encoding="utf-8"))["calls"]["tts"] == before


def test_real_edit_without_provider_is_refused_without_writing(real):
    before = snapshot(real)
    with pytest.raises(EditError) as ei:
        apply_scene_edit(real, 3, {"script": scenes(real)[2]["script"].replace(OLD, NEW)}, allow_real=True, say=lambda m: None)
    assert ei.value.code == "tts_required" and snapshot(real) == before  # 여기서 provider 를 스스로 만들지 않는다


def test_real_edit_dry_run_reports_new_chars_and_writes_nothing(real):
    http, before = FakeHttp(), snapshot(real)
    script = scenes(real)[2]["script"].replace(OLD, NEW)
    entry = edit(real, 3, script, http=http, allow_real=True, dry_run=True)
    assert entry["dry_run"] and entry["speech_chars_new"] == len(speech_of(script)) and http.texts == [] and snapshot(real) == before


def test_real_edit_of_a_cached_script_has_zero_new_chars(real):
    """이미 만든 적 있는 대본으로 되돌리면 새로 부를 글자가 없다."""
    original = scenes(real)[2]["script"]
    http = FakeHttp()
    edit(real, 3, original.replace(OLD, NEW), http=http, allow_real=True)
    http2 = FakeHttp()
    entry = edit(real, 3, original, http=http2, allow_real=True)
    assert http2.texts == [] and entry["speech_chars_new"] == 0


def test_real_edit_refuses_a_result_without_voice(real):
    path = real / "deck_result.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["models"]["voice_id"] = "mock"
    path.write_text(json.dumps(data), encoding="utf-8")
    http = FakeHttp()
    with pytest.raises(EditError) as ei:
        edit(real, 3, scenes(real)[2]["script"].replace(OLD, NEW), http=http, allow_real=True)
    assert ei.value.code == "result_invalid" and http.texts == []


def test_real_edit_render_failure_restores_script_and_keeps_the_record(real):
    script_before = (real / "3_script/scenes.json").read_bytes()
    http = FakeHttp()
    with pytest.raises(EditError) as ei:
        edit(real, 3, scenes(real)[2]["script"].replace(OLD, NEW), http=http, render=CountingRender(fail_on=1), allow_real=True)
    assert ei.value.code == "render_failed" and (real / "3_script/scenes.json").read_bytes() == script_before
    last = json.loads((real / "edits/history.json").read_text(encoding="utf-8"))["edits"][-1]
    assert last["state"] == "failed" and last["tts_mode"] == "real" and len(http.texts) == 1  # 음성은 이미 불렀다


def test_real_edit_counts_neighbours_when_context_is_on(tmp_path, monkeypatch):
    """앞뒤 글 전달(ELEVENLABS_CONTEXT_CHARS)이 켜져 있으면 이웃 씬의 요청도 달라질 수 있다 (앞 씬은 고친 씬의 앞 40자, 뒷 씬은 끝 40자를 받는다). 예상과 실제 호출이 같다."""
    monkeypatch.setenv("ELEVENLABS_CONTEXT_CHARS", "40")
    out, cache, _ = make_real_result(tmp_path / "ctx")
    monkeypatch.setattr("providers.tts.elevenlabs.DEFAULT_CACHE_DIR", cache)
    script = scenes(out)[2]["script"].replace(OLD, NEW)
    http = FakeHttp()
    entry = edit(out, 3, script, http=http, allow_real=True, tmp=tmp_path)
    assert len(http.texts) == 2 and http.texts[0] == speech_of(script)  # 고친 씬 3 과, 끝 40자가 바뀐 뒤 씬 4 (씬 2 가 받는 앞 40자는 그대로)
    assert entry["speech_chars_new"] == sum(len(t) for t in http.texts)


def test_real_edit_keeps_file_subtitles_mode(tmp_path, monkeypatch):
    out, cache, _ = make_real_result(tmp_path / "sub", subtitles="file")
    monkeypatch.setattr("providers.tts.elevenlabs.DEFAULT_CACHE_DIR", cache)
    assert es.subtitle_mode(es.load_result_dir(out, allow_real=True)) == "file"
    edit(out, 3, scenes(out)[2]["script"].replace(OLD, NEW), allow_real=True, tmp=tmp_path)
    assert es.subtitle_mode(es.load_result_dir(out, allow_real=True)) == "file"
    assert any(p.suffix == ".srt" for p in (out / "4_lecture").rglob("*"))


# ---------------------------------------------------------------- mock 경로는 allow_real 이 없던 때와 같다 (골든)

MOCK_RUN_LECTURE_KEYS = {"tts_mode", "tts", "render", "probe", "concat"}  # 자막이 꺼진 결과의 인자 이름 (이 목록이 바뀌면 mock 경로가 달라진 것)
MOCK_ENTRY_KEYS = ["n", "kind", "scene", "before_chars", "after_chars", "target_chars", "warnings", "soft", "at", "finished_at", "state", "error",
                   "scenes_sha_before", "scenes_sha_after", "rendered_scenes", "lecture_count", "total_duration_sec"]  # fmt: skip


def test_mock_edit_passes_the_same_run_lecture_arguments(tmp_path, monkeypatch):
    from test_edit_scene import make_result

    out = tmp_path / "run"
    make_result(out)
    seen: list[dict] = []
    real_run_lecture = es.run_lecture

    def spy(*a, **k):
        seen.append({"args": len(a), **k})
        return real_run_lecture(*a, **k)

    monkeypatch.setattr(es, "run_lecture", spy)
    r = CountingRender()
    apply_scene_edit(out, 3, {"script": scenes(out)[2]["script"].replace(OLD, NEW)}, render=r, probe=r.probe, concat=r.concat,
                             say=lambda m: None)  # fmt: skip
    assert len(seen) == 1 and seen[0]["args"] == 2 and set(seen[0]) - {"args"} == MOCK_RUN_LECTURE_KEYS
    assert seen[0]["tts_mode"] == "mock" and seen[0]["tts"] is None and "voice_id" not in seen[0]
    history = json.loads((out / "edits/history.json").read_text(encoding="utf-8"))
    assert list(history["edits"][0]) == MOCK_ENTRY_KEYS and "tts_mode" not in history["edits"][0] and "speech_chars_new" not in history["edits"][0]

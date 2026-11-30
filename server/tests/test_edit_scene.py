"""edit_scene: 가짜 렌더러와 MockTTS 만 쓴다. 실제 API 호출 없음 (네트워크 함수는 autouse 로 막는다)."""

import json
import os
from pathlib import Path

import pytest

from pipeline import edit_scene as es
from pipeline.deck_to_video import run_deck_to_video
from pipeline.edit_scene import EditError, apply_scene_edit, main, read_script_file
from pipeline.scene import RenderError
from test_deck_to_video import GOOD, SETTINGS, FakeRender

pytestmark = pytest.mark.skipif(not GOOD.exists(), reason="samples/ missing")

OLD = "잠깐 숨을 고르고 이어 갈게요."
NEW = "잠시 쉬었다가 다음 내용으로 넘어갈게요."  # 길이가 달라야 mock 음성(무음, 글자 수로 길이)과 영상이 바뀐다


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 네트워크 호출 시도")

    monkeypatch.setattr("providers.llm.claude._urllib_post", boom)
    monkeypatch.setattr("providers.tts.elevenlabs._urllib_post", boom)


class CountingRender(FakeRender):
    """렌더된 씬 폴더 번호를 기록한다 (캐시 적중이면 불리지 않는다)."""

    def __init__(self, fail_on: int | None = None):
        super().__init__(fail_on)
        self.scenes: list[int] = []

    def __call__(self, props_path, public_dir, out_mp4):
        self.scenes.append(int(Path(out_mp4).parent.name))
        super().__call__(props_path, public_dir, out_mp4)


def make_result(out: Path, **kw) -> None:
    r = FakeRender()
    run_deck_to_video(GOOD, out, render=r, probe=r.probe, concat=r.concat, settings=SETTINGS, say=lambda m: None, **kw)


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("base") / "run"
    make_result(out)
    return out


@pytest.fixture
def result(built, tmp_path) -> Path:
    """모듈에서 한 번 만든 결과를 테스트마다 복사해 쓴다 (경로가 바뀌어도 렌더 지문은 그대로라 캐시 적중)."""
    import shutil

    out = tmp_path / "run"
    shutil.copytree(built, out, symlinks=True)
    return out


def scenes(out: Path) -> list[dict]:
    return json.loads((out / "3_script/scenes.json").read_text(encoding="utf-8"))["scenes"]


def edit(out: Path, scene: int, script: str, render: CountingRender | None = None, **kw) -> dict:
    r = render or CountingRender()
    return apply_scene_edit(out, scene, {"script": script}, render=r, probe=r.probe, concat=r.concat, say=lambda m: None, **kw)


def snapshot(out: Path) -> dict[str, bytes]:
    return {str(p.relative_to(out)): p.read_bytes() for p in sorted(out.rglob("*")) if p.is_file() and not p.is_symlink()}


# ---------------------------------------------------------------- 정상 경로


def test_only_edited_scene_is_rendered(result, capsys):
    new = scenes(result)[2]["script"].replace(OLD, NEW)
    r = CountingRender()
    entry = edit(result, 3, new, r)
    assert r.scenes == [3]
    assert entry["rendered_scenes"] == [3] and entry["state"] == "done" and entry["changed"] is True
    log = capsys.readouterr().out
    assert "scene 03:" in log and "render_cache=False" in log.split("scene 03:")[1].splitlines()[0]
    for n in (1, 2, 4, 5, 6, 7):
        assert f"scene {n:02d}:" in log and "render_cache=True" in log.split(f"scene {n:02d}:")[1].splitlines()[0]
    assert scenes(result)[2]["script"] == new
    assert all(a == b for i, (a, b) in enumerate(zip(scenes(result), json.loads(
        (result / "edits/original_scenes.json").read_text(encoding="utf-8"))["scenes"])) if i != 2)  # fmt: skip


def test_records_status_result_and_history(result):
    new = scenes(result)[2]["script"].replace(OLD, NEW)
    edit(result, 3, new)
    st = json.loads((result / "status.json").read_text(encoding="utf-8"))
    assert st["state"] == "done" and st["stages"]["lecture"]["state"] == "done"
    assert st["edit"]["state"] == "done" and st["edit"]["scene"] == 3 and st["edit"]["count"] == 1
    dr = json.loads((result / "deck_result.json").read_text(encoding="utf-8"))
    assert dr["edits"]["count"] == 1 and dr["edits"]["edited_scenes"] == [3]
    lectures = json.loads((result / "4_lecture/lectures.json").read_text(encoding="utf-8"))
    assert dr["total_duration_sec"] == lectures["total_scene_seconds"]
    hist = json.loads((result / "edits/history.json").read_text(encoding="utf-8"))
    assert [e["n"] for e in hist["edits"]] == [1] and hist["edits"][0]["kind"] == "script"
    saved = json.loads((result / "edits/scripts/0001.json").read_text(encoding="utf-8"))
    assert saved["scene"] == 3 and saved["after"] == new and OLD in saved["before"]
    assert not (result / "edits/.lock").exists()


def test_no_script_text_or_absolute_path_in_records(result):
    new = scenes(result)[2]["script"].replace(OLD, NEW)
    edit(result, 3, new)
    for name in ("status.json", "deck_result.json", "edits/history.json"):
        text = (result / name).read_text(encoding="utf-8")
        for s in (NEW, OLD, "{{e1}}", str(result), "/home/", "/tmp/"):
            assert s not in text, (name, s)


def test_original_kept_once_and_history_grows(result):
    original = (result / "3_script/scenes.json").read_bytes()
    first = scenes(result)[2]["script"].replace(OLD, NEW)
    edit(result, 3, first)
    second = scenes(result)[1]["script"].replace(OLD, NEW)
    r = CountingRender()
    edit(result, 2, second, r)
    assert r.scenes == [2]  # 앞에서 고친 씬 3은 캐시
    assert (result / "edits/original_scenes.json").read_bytes() == original
    hist = json.loads((result / "edits/history.json").read_text(encoding="utf-8"))
    assert [(e["n"], e["scene"]) for e in hist["edits"]] == [(1, 3), (2, 2)]
    assert sorted(p.name for p in (result / "edits/scripts").iterdir()) == ["0001.json", "0002.json"]
    dr = json.loads((result / "deck_result.json").read_text(encoding="utf-8"))
    assert dr["edits"] == {"count": 2, "last_at": hist["edits"][-1]["finished_at"], "edited_scenes": [2, 3]}


def test_unchanged_script_does_nothing(result):
    before = snapshot(result)
    r = CountingRender()
    entry = edit(result, 3, scenes(result)[2]["script"], r)
    assert entry["changed"] is False and r.calls == 0
    assert snapshot(result) == before


def test_dry_run_writes_nothing(result):
    before = snapshot(result)
    r = CountingRender()
    entry = edit(result, 3, scenes(result)[2]["script"].replace(OLD, NEW), r, dry_run=True)
    assert entry["dry_run"] is True and r.calls == 0
    assert snapshot(result) == before and not (result / "edits").exists()


def test_length_warning_passes(result):
    base = scenes(result)[2]["script"]
    longer = base + " 이 문장은 길이를 늘리기 위한 문장이에요." * 3  # 목표 200자의 +10% 를 넘지만 2배는 안 넘는다
    entry = edit(result, 3, longer)
    assert entry["state"] == "done"
    assert [w["kind"] for w in entry["warnings"]] == ["length_out_of_range"]


def test_long_sentence_is_warning(result):
    base = scenes(result)[2]["script"]
    long_sentence = "이 문장은 쉼표도 마침표도 없이 길게 이어지면서 오십 자를 훌쩍 넘기도록 일부러 늘려 쓴 문장이에요."
    entry = edit(result, 3, base.replace(OLD, long_sentence))
    assert "sentence_too_long" in [w["kind"] for w in entry["warnings"]]


def test_deck_rerun_keeps_edit(result):
    new = scenes(result)[2]["script"].replace(OLD, NEW)
    edit(result, 3, new)
    r = CountingRender()
    res = run_deck_to_video(GOOD, result, render=r, probe=r.probe, concat=r.concat, settings=SETTINGS, say=lambda m: None)
    assert res["reused_stages"] == ["import", "scenes", "script", "lecture"] and r.calls == 0
    assert scenes(result)[2]["script"] == new


def test_subtitle_file_mode_is_kept(tmp_path):
    out = tmp_path / "sub"
    make_result(out, subtitles="file")
    new = scenes(out)[2]["script"].replace(OLD, NEW)
    edit(out, 3, new)
    lectures = json.loads((out / "4_lecture/lectures.json").read_text(encoding="utf-8"))["lectures"]
    assert all("subtitles" in lec for lec in lectures)
    srt = "".join((out / "4_lecture" / lec["subtitles"]["srt"]).read_text(encoding="utf-8") for lec in lectures)
    assert "잠시 쉬었다가" in srt


# ---------------------------------------------------------------- 거절 (파일 변경 0, 렌더 0)


def assert_refused(out: Path, scene, script: str, code: str, **kw) -> None:
    before = snapshot(out)
    r = CountingRender()
    with pytest.raises(EditError) as e:
        apply_scene_edit(out, scene, {"script": script}, render=r, probe=r.probe, concat=r.concat, say=lambda m: None, **kw)
    assert e.value.code == code
    assert r.calls == 0 and snapshot(out) == before


@pytest.mark.parametrize("scene", [0, 8, -1, "3", 2.0, True])
def test_bad_scene_number(result, scene):
    assert_refused(result, scene, "아무 대본이에요.", "scene_out_of_range")


@pytest.mark.parametrize(
    "change",
    [
        lambda s: s.replace("{{e1}}", "{{eX}}"),  # 형식이 다름 (marker_format: 보정하지 않는다)
        lambda s: s.replace("{{e1}}", "{{e5}}"),  # 없는 항목
        lambda s: s.replace("{{e1}}", "{{e1"),  # 닫히지 않음
    ],
)
def test_marker_violations_are_refused(result, change):
    assert_refused(result, 3, change(scenes(result)[2]["script"]), "script_invalid")


def test_missing_or_duplicate_marker_is_fixed_on_save(result):
    """저장 전 보정(normalize_markers): no_cue 에 없는데 빠진 마커는 넣고(실수 안전장치), 중복은 첫 것만 남긴다. 음성 글자는 그대로."""
    base = scenes(result)[2]["script"]
    edit(result, 3, base.replace("{{e4}}", "").replace(OLD, NEW))
    fixed = scenes(result)[2]["script"]
    assert fixed.count("{{e4}}") == 1 and es.parse_markers(fixed).clean_text == es.parse_markers(base.replace(OLD, NEW)).clean_text
    edit(result, 3, fixed + " {{e1}}다시 볼게요.")
    assert scenes(result)[2]["script"].count("{{e1}}") == 1 and scenes(result)[2]["script"].endswith(" 다시 볼게요.")


# ---------------------------------------------------------------- 강조 빼기 (no_cue)


def _edit(result, n, script, **changes):
    r = CountingRender()
    return apply_scene_edit(result, n, {"script": script, **changes}, render=r, probe=r.probe, concat=r.concat, say=lambda m: None)


def _n_of(result, template):
    """그 템플릿의 첫 장면 번호 (테스트 설정에 따라 그림 장면 수가 달라 번호를 고정하지 않는다)."""
    return next(i for i, s in enumerate(scenes(result), 1) if s["template"] == template)


def _props_cues(result, n):
    return [c["target"] for c in json.loads((result / "4_lecture" / "scenes" / f"{n:02d}" / "props.json").read_text(encoding="utf-8"))["cues"]]


def test_removing_a_cue_saves_no_cue_and_the_render_has_no_cue_for_it(result):
    """title_bullets(씬 3)에서 ④ 강조를 빼면: no_cue 에 남고, 대본에 ④ 가 없고, 다시 렌더한 props 의 큐에 e4 가 없다. 번호는 다시 매기지 않는다."""
    sc = scenes(result)[2]
    assert sc["template"] == "title_bullets" and _props_cues(result, 3) == ["e1", "e2", "e3", "e4"]
    res = _edit(result, 3, sc["script"].replace("{{e4}}", ""), no_cue=["e4"])
    saved = scenes(result)[2]
    assert saved["no_cue"] == ["e4"] and "{{e4}}" not in saved["script"] and res["no_cue"] == {"before": [], "after": ["e4"]}
    assert [m.id for m in es.parse_markers(saved["script"]).markers] == ["e1", "e2", "e3"]  # 다른 번호는 그대로
    assert _props_cues(result, 3) == ["e1", "e2", "e3"]
    assert res["warnings"] == [] or all(w["kind"] != "cue_removed" for w in res["warnings"])  # title_bullets 는 경고 없음


def test_no_cue_stays_when_the_script_is_edited_again_and_is_not_autofixed(result):
    """저장한 no_cue 는 다시 열어도(다시 읽어도) 그대로이고, no_cue 를 보내지 않는 다음 대본 수정에서도 유지된다 (빠진 ④ 를 다시 넣지 않는다)."""
    sc = scenes(result)[2]
    _edit(result, 3, sc["script"].replace("{{e4}}", ""), no_cue=["e4"])
    again = scenes(result)[2]
    _edit(result, 3, again["script"].replace(OLD, NEW))  # no_cue 를 보내지 않는다
    after = scenes(result)[2]
    assert after["no_cue"] == ["e4"] and "{{e4}}" not in after["script"] and "e4" not in _props_cues(result, 3)


def test_no_cue_marker_left_in_the_script_is_stripped(result):
    """no_cue 에 있는데 대본에 그 마커가 남아 있으면 보정이 뺀다 (no_cue 가 이긴다)."""
    sc = scenes(result)[2]
    _edit(result, 3, sc["script"].replace(OLD, NEW), no_cue=["e2"])
    saved = scenes(result)[2]
    assert saved["no_cue"] == ["e2"] and "{{e2}}" not in saved["script"] and _props_cues(result, 3) == ["e1", "e3", "e4"]


def test_removing_every_cue_and_restoring_them(result):
    """전부 빼면 큐가 없고, 마커를 다시 넣고 no_cue 를 비우면 키가 사라지고 큐가 돌아온다 (\"원래 대본으로\")."""
    sc = scenes(result)[2]
    original = sc["script"]
    bare = es.parse_markers(original).clean_text
    _edit(result, 3, bare, no_cue=["e1", "e2", "e3", "e4"])
    assert scenes(result)[2]["no_cue"] == ["e1", "e2", "e3", "e4"] and _props_cues(result, 3) == []
    _edit(result, 3, original, no_cue=[])
    restored = scenes(result)[2]
    assert "no_cue" not in restored and restored["script"] == original and _props_cues(result, 3) == ["e1", "e2", "e3", "e4"]


def test_no_removal_keeps_the_old_behaviour(result):
    """빼지 않으면 예전과 같다: no_cue 키가 생기지 않는다."""
    sc = scenes(result)[2]
    _edit(result, 3, sc["script"].replace(OLD, NEW))
    assert "no_cue" not in scenes(result)[2] and _props_cues(result, 3) == ["e1", "e2", "e3", "e4"]


def test_removal_on_steps_and_checklist_warns(result):
    """steps·checklist 는 빼면 경고(cue_removed)가 함께 기록된다 (저장은 된다)."""
    for n in (_n_of(result, "steps"), _n_of(result, "checklist")):
        sc = scenes(result)[n - 1]
        res = _edit(result, n, sc["script"].replace("{{e2}}", ""), no_cue=["e2"])
        assert scenes(result)[n - 1]["no_cue"] == ["e2"] and "cue_removed" in [w["kind"] for w in res["warnings"]]


def test_removal_and_reorder_together(result):
    """cards(씬 2): 순서를 바꾸고(e3 먼저) e2 를 빼도 저장되고, 큐는 말하는 차례대로 그 id 에 붙는다."""
    sc = scenes(result)[1]
    assert sc["template"] == "cards"
    import re as _re

    parts = _re.split(r"\{\{e[0-9]+\}\}", sc["script"])  # 도입, e1 뒤, e2 뒤, e3 뒤
    script = parts[0] + "{{e3}}" + parts[3].strip() + " {{e1}}" + parts[1].strip() + " " + parts[2].strip()
    _edit(result, 2, script, no_cue=["e2"])
    saved = scenes(result)[1]
    assert saved["no_cue"] == ["e2"] and [m.id for m in es.parse_markers(saved["script"]).markers] == ["e3", "e1"]
    assert _props_cues(result, 2) == ["e3", "e1"]


def test_bad_or_blocked_no_cue_is_refused(result):
    """없는 번호(e9)·그림 화면(image_focus) 강조 빼기는 거절 (파일은 그대로)."""
    for n, no_cue in ((3, ["e9"]), (_n_of(result, "image_focus"), ["e2"])):
        before = snapshot(result)
        r = CountingRender()
        with pytest.raises(EditError) as e:
            apply_scene_edit(result, n, {"script": scenes(result)[n - 1]["script"], "no_cue": no_cue}, render=r, probe=r.probe, concat=r.concat, say=lambda m: None)
        assert e.value.code == "script_invalid" and r.calls == 0 and snapshot(result) == before


def test_marker_order_follows_the_template_rule(result):
    """순서만 바꾼 대본(e1·e2 자리 바꿈): 화면 종류의 규칙대로 (strict 면 거절, free·warn 이면 저장)."""
    sc = scenes(result)[2]
    swapped = sc["script"].replace("{{e1}}", "{{e_}}").replace("{{e2}}", "{{e1}}").replace("{{e_}}", "{{e2}}")
    if es.marker_order_rule(sc["template"]) == "strict":
        assert_refused(result, 3, swapped, "script_invalid")
    else:
        edit(result, 3, swapped)
        assert scenes(result)[2]["script"] == swapped


def test_more_than_double_target_is_refused(result):
    base = scenes(result)[2]["script"]
    assert_refused(result, 3, base + " 이 문장은 길이를 늘리기 위한 문장이에요." * 12, "script_invalid")


@pytest.mark.parametrize("script", ["", "   "])
def test_empty_script(result, script):
    assert_refused(result, 3, script, "script_empty")


def test_unsupported_change(result):
    before = snapshot(result)
    with pytest.raises(EditError) as e:
        apply_scene_edit(result, 3, {"script": "x", "title": "새 제목"}, render=CountingRender())
    assert e.value.code == "unsupported_change" and snapshot(result) == before


def test_not_done_is_refused(result):
    st = json.loads((result / "status.json").read_text(encoding="utf-8"))
    st["state"] = "failed"
    (result / "status.json").write_text(json.dumps(st), encoding="utf-8")
    assert_refused(result, 3, scenes(result)[2]["script"].replace(OLD, NEW), "not_done")


def test_real_result_is_refused(result):
    """allow_real 기본값(False)에서는 진짜 음성 결과를 거절한다 (켜진 경우는 test_edit_scene_real.py)."""
    dr = json.loads((result / "deck_result.json").read_text(encoding="utf-8"))
    dr["models"]["tts"] = "real"
    (result / "deck_result.json").write_text(json.dumps(dr), encoding="utf-8")
    assert_refused(result, 3, scenes(result)[2]["script"].replace(OLD, NEW), "real_edit_not_supported")


@pytest.mark.parametrize("name", ["status.json", "deck_result.json", "3_script/scenes.json", "2_scenes/scenes_input.json",
                                  "4_lecture/lectures.json"])  # fmt: skip
def test_missing_file_is_refused(result, name):
    script = scenes(result)[2]["script"].replace(OLD, NEW)
    (result / name).unlink()
    assert_refused(result, 3, script, "result_invalid")


def test_symlinked_stage_dir_is_refused(result, tmp_path):
    script = scenes(result)[2]["script"].replace(OLD, NEW)
    moved = tmp_path / "elsewhere"
    os.replace(result / "3_script", moved)
    os.symlink(moved, result / "3_script")
    assert_refused(result, 3, script, "result_invalid")


def test_symlinked_file_outside_is_refused(result, tmp_path):
    script = scenes(result)[2]["script"].replace(OLD, NEW)
    outside = tmp_path / "outside.json"
    os.replace(result / "4_lecture/lectures.json", outside)
    os.symlink(outside, result / "4_lecture/lectures.json")
    assert_refused(result, 3, script, "result_invalid")


def test_result_dir_symlink_or_missing(result, tmp_path):
    link = tmp_path / "link"
    os.symlink(result, link)
    with pytest.raises(EditError) as e:
        apply_scene_edit(link, 3, {"script": "대본이에요."}, render=CountingRender())
    assert e.value.code == "result_missing"
    with pytest.raises(EditError) as e:
        apply_scene_edit(tmp_path / "none", 3, {"script": "대본이에요."}, render=CountingRender())
    assert e.value.code == "result_missing"


def test_lock_is_refused(result):
    (result / "edits").mkdir()
    (result / "edits/.lock").write_text("")
    assert_refused(result, 3, scenes(result)[2]["script"].replace(OLD, NEW), "edit_busy")


def test_out_of_sync_is_refused(result):
    edit(result, 3, scenes(result)[2]["script"].replace(OLD, NEW))
    sc = scenes(result)
    sc[0]["script"] = sc[0]["script"] + " "  # 다른 경로로 바뀐 대본
    (result / "3_script/scenes.json").write_text(json.dumps({"scenes": sc}, ensure_ascii=False), encoding="utf-8")
    assert_refused(result, 2, scenes(result)[1]["script"].replace(OLD, NEW), "edits_out_of_sync")


# ---------------------------------------------------------------- 실패


def test_render_failure_restores_script(result):
    before_scenes = (result / "3_script/scenes.json").read_bytes()
    r = CountingRender(fail_on=1)
    with pytest.raises(EditError) as e:
        edit(result, 3, scenes(result)[2]["script"].replace(OLD, NEW), r)
    assert e.value.code == "render_failed"
    assert (result / "3_script/scenes.json").read_bytes() == before_scenes
    st = json.loads((result / "status.json").read_text(encoding="utf-8"))
    assert st["state"] == "failed" and st["stages"]["lecture"]["error"] == "render_failed" and st["edit"]["state"] == "failed"
    hist = json.loads((result / "edits/history.json").read_text(encoding="utf-8"))
    assert hist["edits"][-1]["state"] == "failed" and not (result / "edits/.lock").exists()


def test_render_failure_with_on_fail_done_writes_the_final_state_once(result, monkeypatch):
    """API 가 넘기는 on_fail="done": 실패해도 강의 단계·작업은 done, 실패는 edit 에만. status.json 에 failed 를 한 번도 쓰지 않는다."""
    written = []
    orig = es._write_json_atomic

    def record(path, data):
        if Path(path) == result / "status.json":
            written.append((data["state"], data["stages"]["lecture"]["state"], (data.get("edit") or {}).get("state")))
        return orig(path, data)

    monkeypatch.setattr(es, "_write_json_atomic", record)
    with pytest.raises(EditError) as e:
        edit(result, 3, scenes(result)[2]["script"].replace(OLD, NEW), CountingRender(fail_on=1), on_fail="done")
    assert e.value.code == "render_failed"
    assert written == [("running", "running", "running"), ("done", "done", "failed")]  # 시작, 그리고 최종 상태 한 번
    st = json.loads((result / "status.json").read_text(encoding="utf-8"))
    assert st["stages"]["lecture"]["error"] is None and st["edit"]["error"] == "render_failed"
    edit(result, 3, scenes(result)[2]["script"].replace(OLD, NEW))  # done 이라 바로 다시 고칠 수 있다


def test_on_fail_value_is_checked(result):
    with pytest.raises(ValueError):
        edit(result, 3, scenes(result)[2]["script"].replace(OLD, NEW), on_fail="ok")


def test_after_failure_deck_rerun_recovers(result):
    with pytest.raises(EditError):
        edit(result, 3, scenes(result)[2]["script"].replace(OLD, NEW), CountingRender(fail_on=1))
    r = CountingRender()
    run_deck_to_video(GOOD, result, render=r, probe=r.probe, concat=r.concat, settings=SETTINGS, say=lambda m: None)
    st = json.loads((result / "status.json").read_text(encoding="utf-8"))
    assert st["state"] == "done" and r.scenes == [3]  # 고치기 전 대본으로 씬 3만 다시


# ---------------------------------------------------------------- 대본 파일과 CLI


def test_read_script_file(tmp_path):
    ok = tmp_path / "ok.txt"
    ok.write_text("  {{e1}}대본이에요.\n", encoding="utf-8")
    assert read_script_file(ok) == "{{e1}}대본이에요."
    big = tmp_path / "big.txt"
    big.write_bytes(b"a" * (es.MAX_SCRIPT_BYTES + 1))
    bad = tmp_path / "bad.txt"
    bad.write_bytes("대본".encode("cp949"))
    link = tmp_path / "link.txt"
    os.symlink(ok, link)
    for p in (tmp_path / "none.txt", big, bad, link, tmp_path):
        with pytest.raises(EditError) as e:
            read_script_file(p)
        assert e.value.code == "script_file_invalid"


def test_cli_exit_codes(result, tmp_path, capsys):
    bad = tmp_path / "bad.txt"
    bad.write_text(scenes(result)[2]["script"].replace("{{e1}}", "{{e5}}"), encoding="utf-8")  # 없는 항목 (빠진 마커는 저장 전에 보정되므로 거절되는 대본으로)
    assert main([str(result), "--scene", "3", "--script-file", str(bad)]) == 1
    assert "script_invalid" in capsys.readouterr().err
    assert main([str(result), "--scene", "99", "--script-file", str(bad)]) == 1
    ok = tmp_path / "ok.txt"
    ok.write_text(scenes(result)[2]["script"].replace(OLD, NEW), encoding="utf-8")
    assert main([str(result), "--scene", "3", "--script-file", str(ok), "--dry-run"]) == 0
    with pytest.raises(SystemExit) as e:
        main([str(result), "--scene", "x", "--script-file", str(ok)])
    assert e.value.code == 2


def test_same_length_edit_in_mock_reuses_clip(result):
    """mock 음성은 무음이고 길이가 글자 수로만 정해져, 글자 수가 같은 수정은 props·오디오가 같아 렌더 캐시가 맞는다 (자막을 그리지 않을 때)."""
    same = scenes(result)[2]["script"].replace(OLD, "잠시 쉬었다가 다음으로 갈게요.")
    assert len(same) == len(scenes(result)[2]["script"])
    r = CountingRender()
    entry = edit(result, 3, same, r)
    assert entry["state"] == "done" and r.scenes == [] and scenes(result)[2]["script"] == same

"""edit_scene 의 폴더·파일 이름 인자(layout): 기본값(흐름 A)은 이전과 같은 결과를 낸다. 가짜 렌더러만 쓴다."""

import json
from pathlib import Path

import pytest
from test_edit_scene import GOOD, NEW, OLD, built, edit, result, scenes, snapshot  # noqa: F401  (fixture 가져오기)

from pipeline import edit_scene as es
from pipeline import outline_to_video as o2v
from pipeline.deck_to_video import STAGE_DIRS

pytestmark = pytest.mark.skipif(not GOOD.exists(), reason="samples/ missing")

VOLATILE = {"at", "finished_at", "started_at", "last_at", "updated_at", "elapsed_sec"}


def stable(root: Path, path: Path, data: bytes):
    """결과 폴더 경로(lectures.json 의 input)를 가리고 시각 키만 뺀 JSON, 그 밖의 파일은 바이트 그대로."""
    if path.suffix != ".json":
        return data
    data = data.replace(str(root).encode(), b"<out>")

    def clean(x):
        if isinstance(x, dict):
            return {k: clean(v) for k, v in x.items() if k not in VOLATILE}
        return [clean(v) for v in x] if isinstance(x, list) else x

    return clean(json.loads(data))


def test_default_layout_is_the_deck_names():
    assert es.LAYOUT_DECK == es.Layout("2_scenes", "3_script", "4_lecture", "deck_result.json")
    assert es.LAYOUT_DECK == es.Layout(STAGE_DIRS["scenes"], STAGE_DIRS["script"], STAGE_DIRS["lecture"], "deck_result.json")
    assert es.LAYOUT_DOC == es.Layout("1_scenes", "2_script", "3_lecture", "video_result.json")
    assert es.LAYOUT_DOC == es.Layout(*(o2v.STAGE_DIRS[k] for k in ("scenes", "script", "lecture")), "video_result.json")
    rd = es.ResultDir(Path("x"))
    assert (rd.result.name, rd.scenes_dir.name, rd.script_dir.name, rd.lecture_dir.name) == ("deck_result.json", "2_scenes", "3_script", "4_lecture")


def test_flow_a_result_is_identical_with_default_and_explicit_layout(result, tmp_path):
    """기본 인자로 고친 결과 폴더와 layout=LAYOUT_DECK 을 명시해 고친 결과 폴더가 (시각 키 말고) 파일마다 같다."""
    import shutil

    other = tmp_path / "other"
    shutil.copytree(result, other, symlinks=True)
    new = scenes(result)[1]["script"].replace(OLD, NEW)
    edit(result, 2, new)
    edit(other, 2, new, layout=es.LAYOUT_DECK)
    a, b = snapshot(result), snapshot(other)
    assert a.keys() == b.keys()
    diff = [k for k in a if stable(result, Path(k), a[k]) != stable(other, Path(k), b[k])]
    assert not diff, diff
    res = json.loads((result / "deck_result.json").read_text(encoding="utf-8"))
    assert all(lec["file"].startswith("4_lecture/") for lec in res["lectures"]) and res["edits"]["count"] == 1
    assert not (result / "video_result.json").exists() and not (result / "3_lecture").exists() and not (result / "2_script").exists()
    st = json.loads((result / "status.json").read_text(encoding="utf-8"))
    assert st["state"] == "done" and list(st["stages"]) == ["import", "scenes", "script", "lecture"]


def test_overall_state_for_both_layouts():
    done = {"state": "done"}
    assert es._overall({"import": done, "scenes": done, "script": done, "lecture": done}) == "done"
    assert es._overall({"scenes": done, "script": done, "lecture": done}) == "done"  # 흐름 B
    assert es._overall({"scenes": done, "script": done, "lecture": {"state": "failed"}}) == "failed"
    assert es._overall({"import": done, "scenes": done, "script": done, "lecture": {"state": "running"}}) == "running"
    assert es._overall({"scenes": done, "script": {"state": "pending"}, "lecture": done}) == "pending"


def test_wrong_layout_is_refused_not_crashed(result):
    with pytest.raises(es.EditError) as e:
        edit(result, 2, "x", layout=es.LAYOUT_DOC)  # 흐름 A 폴더에 B 이름을 주면 폴더가 없다
    assert e.value.code == "result_invalid"

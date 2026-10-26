"""원본 슬라이드 ↔ 강의 영상 시각 (slide_timeline.json). 실제 호출·렌더 없음 (가짜 렌더러)."""

import json

import pytest

from pipeline import slide_timeline as st
from pipeline.deck_to_video import STAGE_DIRS
from tests.test_deck_to_video import BAD, GOOD, run  # noqa: F401  (가짜 렌더러로 deck_to_video 실행)

PLAN = {"slides": [
    {"index": 1, "action": "converted", "scene_indexes": [0]},
    {"index": 2, "action": "skipped", "reason": "build_step", "merged_into": 3, "scenes": 0},
    {"index": 3, "action": "converted", "scene_indexes": [1, 2]},
    {"index": 4, "action": "skipped", "reason": "table_slide", "scenes": 0},
    {"index": 5, "action": "converted", "scene_indexes": [3]},
]}  # fmt: skip
LECTURES = {"lectures": [
    {"file": "lecture_1.mp4", "scene_boundaries": [
        {"scene": 1, "title": "표지", "start": 0.0, "end": 12.5},
        {"scene": 2, "title": "세 가지 장점", "start": 12.5, "end": 40.0},
        {"scene": 3, "title": "세 가지 장점", "start": 40.0, "end": 70.25}]},
    {"file": "lecture_2.mp4", "scene_boundaries": [{"scene": 4, "title": "결론", "start": 0.0, "end": 3725.0}]},
]}  # fmt: skip


def test_stage_dirs_match_deck_to_video():
    assert (st.SCENES_DIR, st.LECTURE_DIR) == (STAGE_DIRS["scenes"], STAGE_DIRS["lecture"])


def test_each_slide_gets_its_scene_times():
    tl = st.build_timeline(PLAN, LECTURES, "deck.pptx")
    by = {s["slide"]: s for s in tl["slides"]}
    assert tl["version"] == 1 and tl["source"] == "deck.pptx"
    assert by[1] == {"slide": 1, "status": "shown",
                     "times": [{"lecture": "4_lecture/lecture_1.mp4", "scene": 1, "start": 0.0, "end": 12.5}]}  # fmt: skip
    assert [t["scene"] for t in by[3]["times"]] == [2, 3]
    assert by[5]["times"] == [{"lecture": "4_lecture/lecture_2.mp4", "scene": 4, "start": 0.0, "end": 3725.0}]


def test_build_step_slide_points_to_the_slide_it_was_merged_into():
    by = {s["slide"]: s for s in st.build_timeline(PLAN, LECTURES)["slides"]}
    assert by[2]["status"] == "merged" and by[2]["into_slide"] == 3 and by[2]["times"] == by[3]["times"]
    assert by[4] == {"slide": 4, "status": "skipped", "reason": "table_slide"}


def test_long_cover_merged_into_the_first_scene():
    plan = {"slides": [{"index": 1, "action": "merged_into_intro", "reason": "cover", "scenes": 0}, *PLAN["slides"][2:]]}
    by = {s["slide"]: s for s in st.build_timeline(plan, LECTURES)["slides"]}
    assert by[1]["status"] == "merged" and by[1]["into_scene"] == 1 and by[1]["times"][0]["scene"] == 1


def test_chapters_collapse_split_scenes_and_show_slide_numbers():
    ch = st.build_timeline(PLAN, LECTURES)["chapters"]
    assert ch == [
        {"lecture": "4_lecture/lecture_1.mp4", "lines": ["00:00 표지 (슬라이드 1)", "00:12 세 가지 장점 (슬라이드 3)"]},
        {"lecture": "4_lecture/lecture_2.mp4", "lines": ["00:00 결론 (슬라이드 5)"]},
    ]


@pytest.mark.parametrize(("sec", "text"), [(0, "00:00"), (59.9, "00:59"), (61, "01:01"), (3725, "1:02:05")])
def test_clock(sec, text):
    assert st.clock(sec) == text


def test_deck_to_video_writes_the_timeline(tmp_path):
    res, _ = run(tmp_path, deck=BAD)
    out = tmp_path / "out"
    tl = json.loads((out / "slide_timeline.json").read_text(encoding="utf-8"))
    plan = json.loads((out / "2_scenes" / "plan.json").read_text(encoding="utf-8"))
    assert [s["slide"] for s in tl["slides"]] == [e["index"] for e in plan["slides"]]
    shown = [t for s in tl["slides"] if s["status"] == "shown" for t in s["times"]]
    assert len(shown) == sum(len(lec["scenes"]) for lec in res["lectures"])  # 모든 씬이 어느 슬라이드엔가 있다
    for t in shown:
        assert (out / t["lecture"]).is_file() and t["end"] > t["start"]
    assert len(tl["chapters"]) == len(res["lectures"])


def test_cli_rebuilds_from_an_existing_output(tmp_path, capsys):
    run(tmp_path, deck=GOOD)
    out = tmp_path / "out"
    (out / "slide_timeline.json").unlink()
    assert st.main([str(out)]) == 0
    assert (out / "slide_timeline.json").is_file() and "00:00" in capsys.readouterr().out
    assert st.main([str(tmp_path / "nothing")]) == 1

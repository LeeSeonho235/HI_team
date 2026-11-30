import json
from pathlib import Path

import pytest

from pipeline import lecture
from pipeline.lecture import LectureParamError, plan_lectures, run_lecture, scene_boundaries
from pipeline.scene import SceneInputError
from providers.tts.mock import MockTTS

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "lecture_example.json"


def S(*pairs):
    """('A', 30) ... -> plan 입력"""
    return [{"section": s, "duration": d} for s, d in pairs]


def rule_names(plan):
    return [r["rule"] for r in plan["rules"]]


def groups(plan):
    return [lec["scenes"] for lec in plan["lectures"]]


# ---------------------------------------------------------------- 묶기 규칙


def test_short_total_is_one_lecture_not_stretched():
    plan = plan_lectures(S(("A", 30), ("A", 30), ("B", 30)), 240, 45)
    assert groups(plan) == [[0, 1, 2]]
    assert plan["lectures"][0]["duration"] == 90  # 늘리지 않음
    assert rule_names(plan) == ["single_lecture"]


def test_total_below_min_still_one_lecture():
    plan = plan_lectures(S(("A", 10), ("B", 5)), 240, 45)
    assert groups(plan) == [[0, 1]]
    assert plan["lectures"][0]["duration"] == 15
    assert plan["warnings"] == []


def test_split_keeps_order_and_scene_boundaries_and_max():
    scenes = S(("A", 30), ("A", 30), ("B", 30), ("B", 30), ("C", 30), ("C", 30))
    plan = plan_lectures(scenes, 70, 10)
    flat = [i for g in groups(plan) for i in g]
    assert flat == list(range(6))  # 순서 유지, 씬이 빠지거나 중복되지 않음(씬 중간 절단 없음)
    assert all(lec["duration"] <= 70 for lec in plan["lectures"])
    assert len(plan["lectures"]) > 1


def test_same_section_stays_together_when_it_fits():
    # 단순히 채우면 A,A,B 가 한 강의가 되지만 section B 가 쪼개지므로 통째로 다음 강의로
    scenes = S(("A", 20), ("A", 20), ("B", 20), ("B", 20), ("B", 20))
    plan = plan_lectures(scenes, 65, 10)
    assert groups(plan) == [[0, 1], [2, 3, 4]]
    assert plan["lectures"][0]["sections"] == ["A"]
    assert plan["lectures"][1]["sections"] == ["B"]
    assert not any(r["rule"] == "section_split" for r in plan["rules"])


def test_section_is_not_split_when_it_fits_in_max():
    scenes = S(("A", 25), ("B", 25), ("B", 25), ("C", 25))
    plan = plan_lectures(scenes, 60, 10)
    for sec in "ABC":
        holders = [lec for lec in plan["lectures"] if sec in lec["sections"]]
        assert len(holders) == 1
    assert plan["warnings"] == []


def test_multiple_sections_packed_only_if_sum_within_max():
    plan = plan_lectures(S(("A", 25), ("A", 25), ("B", 25), ("B", 25), ("C", 25), ("C", 25)), 60, 15)
    assert groups(plan) == [[0, 1], [2, 3], [4, 5]]  # 50+50 > 60 이므로 section 하나씩
    plan = plan_lectures(S(("A", 15), ("A", 15), ("B", 15), ("B", 15), ("C", 30)), 60, 15)
    assert groups(plan) == [[0, 1, 2, 3], [4]]  # A+B = 60 <= 60 이면 같이


def test_oversize_section_splits_at_scene_boundary_with_warning():
    scenes = S(("A", 30), ("B", 40), ("B", 40), ("B", 40))
    plan = plan_lectures(scenes, 100, 10)
    assert [i for g in groups(plan) for i in g] == [0, 1, 2, 3]
    assert all(lec["duration"] <= 100 for lec in plan["lectures"])
    split = [r for r in plan["rules"] if r["rule"] == "section_split"]
    assert split and split[0]["section"] == "B"
    assert any("section 'B'" in w and "max 보다 김" in w for w in plan["warnings"])


def test_oversize_section_split_sections_listed_per_lecture():
    plan = plan_lectures(S(("B", 40), ("B", 40), ("B", 40)), 100, 10)
    assert groups(plan) == [[0, 1], [2]]
    assert plan["lectures"][0]["sections"] == ["B"] == plan["lectures"][1]["sections"]


def test_balance_moves_whole_section_not_a_scene():
    # 덩어리 A 25, B 30, C 10 -> [A,B | C]. 마지막 C(10)가 min(20) 미만
    # section B 를 통째로 옮기면 앞 A(25) >= min, 새 마지막 B+C(40) <= max
    plan = plan_lectures(S(("A", 25), ("B", 15), ("B", 15), ("C", 10)), 60, 20)
    assert groups(plan) == [[0], [1, 2, 3]]
    bal = next(r for r in plan["rules"] if r["rule"] == "balance")
    assert bal["moved_sections"] == ["B"]
    assert plan["warnings"] == []


def test_balance_never_splits_a_section():
    # [A 30, A 30 | B 5]: 앞 강의가 section 하나(A)뿐. A 의 씬 하나(30)를 옮기면 수치상 균형이지만 A 가 쪼개지므로 안 한다
    plan = plan_lectures(S(("A", 30), ("A", 30), ("B", 5)), 60, 20)
    assert "balance" not in rule_names(plan)
    assert groups(plan) == [[0, 1, 2]]  # 합치기: 65 <= 75
    assert "merge" in rule_names(plan)
    assert sum("A" in lec["sections"] for lec in plan["lectures"]) == 1


def test_balance_not_done_when_it_would_leave_previous_below_min():
    # [A 25, B 30 | C 10], min 28: B 를 옮기면 앞 A(25) < min -> 균형 불가, 합치기(65 <= 75)
    plan = plan_lectures(S(("A", 25), ("B", 15), ("B", 15), ("C", 10)), 60, 28)
    assert "balance" not in rule_names(plan)
    assert "merge" in rule_names(plan)


def test_merge_when_balance_impossible_and_within_125_percent():
    plan = plan_lectures(S(("A", 55), ("B", 10)), 60, 20)
    assert groups(plan) == [[0, 1]]
    assert "merge" in rule_names(plan)
    assert plan["lectures"][0]["duration"] == 65  # 늘린 게 아니라 이어 붙인 합
    assert any("max(60" in w and "넘음" in w for w in plan["warnings"])
    assert plan["lectures"][0]["warnings"]


def test_merge_not_flagged_when_within_max():
    plan = plan_lectures(S(("A", 30), ("A", 30), ("B", 20), ("C", 5)), 75, 20)
    # [A 60 | B 20, C 5]: 마지막 25 >= 20 이라 조정 없음
    assert rule_names(plan)[-1] != "merge"
    plan = plan_lectures(S(("A", 45), ("B", 25), ("C", 5)), 60, 20)
    # [A 45 | B 25 C 5 = 30 >= 20] 조정 없음
    assert groups(plan) == [[0], [1, 2]]


def test_left_short_when_neither_balance_nor_merge():
    plan = plan_lectures(S(("A", 60), ("B", 10)), 60, 20)  # 합 70 <= 75 이라 합쳐짐
    assert "merge" in rule_names(plan)
    plan = plan_lectures(S(("A", 60), ("B", 60), ("C", 10)), 60, 20)
    # [A | B | C]: 균형 불가(앞 강의 section 1개), B+C=70 > 75? 아니므로 합쳐짐
    assert "merge" in rule_names(plan)
    plan = plan_lectures(S(("A", 60), ("B", 70), ("C", 10)), 60, 20)
    # B 는 단독 강의(70 > max, 씬 1개), B+C = 80 > 75 -> 그대로
    assert groups(plan) == [[0], [1], [2]]
    assert "left_short" in rule_names(plan)
    assert any("min(20" in w for w in plan["warnings"])


def test_scene_longer_than_max_gets_own_lecture_with_warning():
    plan = plan_lectures(S(("A", 30), ("B", 90), ("C", 30)), 60, 10)
    assert groups(plan) == [[0], [1], [2]]
    assert "oversize_scene" in rule_names(plan)
    assert any("씬 2" in w for w in plan["warnings"])
    assert plan["lectures"][1]["duration"] == 90  # 자르지 않음


def test_boundaries_are_cumulative():
    b = scene_boundaries([10.5, 20.25, 5.0], ["a", "b", "c"], [0, 1, 2])
    assert [(x["start"], x["end"]) for x in b] == [(0.0, 10.5), (10.5, 30.75), (30.75, 35.75)]
    b = scene_boundaries([10.5, 20.25, 5.0], ["a", "b", "c"], [1, 2])  # 두 번째 강의처럼 일부만
    assert [(x["scene"], x["start"], x["end"]) for x in b] == [(2, 0.0, 20.25), (3, 20.25, 25.25)]


def test_empty_and_single_scene():
    plan = plan_lectures([], 240, 45)
    assert plan["lectures"] == []
    plan = plan_lectures(S(("A", 7)), 240, 45)
    assert groups(plan) == [[0]]
    assert plan["lectures"][0]["duration"] == 7
    assert plan["warnings"] == []


@pytest.mark.parametrize("mx,mn", [(40, 40), (40, 50), (0, 0), (-1, 0), (40, -1)])
def test_bad_params(mx, mn):
    with pytest.raises(LectureParamError):
        plan_lectures(S(("A", 10)), mx, mn)


# ---------------------------------------------------------------- 실행 흐름 (렌더·ffprobe·ffmpeg 가짜)


class Fakes:
    def __init__(self):
        self.renders = []
        self.concats = []
        self.sig = ("h264", 1920, 1080, "30/1", "aac", "48000", 2)

    def render(self, props_path, public_dir, out_mp4):
        props = json.loads(props_path.read_text(encoding="utf-8"))
        out_mp4.write_text(str(props["durationInSeconds"]))  # 가짜 mp4: 길이를 내용으로
        self.renders.append(out_mp4)

    def probe(self, path):
        d = float(Path(path).read_text())
        return {
            "video": {"codec": self.sig[0], "width": 1920, "height": 1080, "fps": "30/1", "duration": d},
            "audio": {"codec": "aac", "sample_rate": "48000", "channels": 2, "duration": d + 0.015},
            "duration": d,
        }

    def concat(self, clips, list_path, out_mp4, reencode):
        self.concats.append(([Path(c).parent.name for c, _ in clips], [d for _, d in clips], reencode))
        out_mp4.write_text(str(round(sum(d for _, d in clips), 6)))


def _run(tmp_path, fakes=None, tts=None, **kw):
    fakes = fakes or Fakes()
    res = run_lecture(
        kw.pop("input", SAMPLE), tmp_path / "out", tts=tts or MockTTS(),
        render=fakes.render, probe=fakes.probe, concat=fakes.concat, **kw,
    )  # fmt: skip
    return res, fakes


def test_sample_file_shape():
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    from media.cues import parse_markers

    assert len(data["scenes"]) == 6
    assert 2 <= len({s["section"] for s in data["scenes"]}) <= 3
    for s in data["scenes"]:
        p = parse_markers(s["script"])
        assert [m.id for m in p.markers] == ["e1", "e2", "e3"]
        assert 60 <= len(p.clean_text) <= 75
        assert all(len(x) <= 50 for x in p.clean_text.replace("요. ", "요.|").split("|"))


def test_run_default_one_lecture_equals_sum(tmp_path):
    res, f = _run(tmp_path)
    assert len(res["lectures"]) == 1
    lec = res["lectures"][0]
    assert lec["duration_sec"] == pytest.approx(sum(s["duration_sec"] for s in lec["scenes"]), abs=1e-6)
    assert res["total_scene_seconds"] == pytest.approx(lec["duration_sec"], abs=1e-6)
    assert [r["rule"] for r in res["rules"]] == ["single_lecture"]
    assert (tmp_path / "out" / "lectures.json").is_file()
    assert (tmp_path / "out" / "scenes" / "01" / "result.json").is_file()
    assert lec["measured"]["has_audio"] and lec["measured"]["video_minus_planned"] == 0
    assert f.concats[0][2] is False  # 같은 인코딩이면 재인코딩 없음


def test_run_split_by_section_and_boundaries(tmp_path):
    res, _ = _run(tmp_path, max_seconds=40, min_seconds=15)
    secs = [lec["sections"] for lec in res["lectures"]]
    assert secs == [["네트워크 개요"], ["IP와 DNS"], ["TCP와 HTTP"]]
    for lec in res["lectures"]:
        assert lec["duration_sec"] <= 40
        b = lec["scene_boundaries"]
        assert b[0]["start"] == 0 and b[-1]["end"] == pytest.approx(lec["duration_sec"], abs=1e-3)
        assert b[0]["end"] == b[1]["start"]
    assert (tmp_path / "out" / "lecture_3.mp4").is_file()


def test_run_two_lectures_with_sections_1_plus_2_and_3(tmp_path):
    res, _ = _run(tmp_path, max_seconds=60, min_seconds=15)
    assert [lec["sections"] for lec in res["lectures"]] == [["네트워크 개요", "IP와 DNS"], ["TCP와 HTTP"]]


def test_run_rejects_min_ge_max_before_render(tmp_path):
    f = Fakes()
    with pytest.raises(LectureParamError):
        _run(tmp_path, f, max_seconds=40, min_seconds=40)
    assert f.renders == []
    assert not (tmp_path / "out").exists()


def test_run_second_time_uses_render_cache(tmp_path):
    f = Fakes()
    _run(tmp_path, f)
    first = len(f.renders)
    assert first == 6
    _run(tmp_path, f)
    assert len(f.renders) == first  # 같은 입력이면 렌더 생략


def test_run_cache_invalidated_when_scene_changes(tmp_path):
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    p = tmp_path / "in.json"
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    f = Fakes()
    _run(tmp_path, f, input=p)
    data["scenes"][2]["title"] += " 2"  # 렌더 입력(props)이 바뀜
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    _run(tmp_path, f, input=p)
    assert len(f.renders) == 7


def test_run_reencodes_when_streams_differ(tmp_path):
    f = Fakes()
    orig = f.probe

    def probe(path):
        info = orig(path)
        if Path(path).parent.name == "03":
            info["audio"]["sample_rate"] = "44100"
        return info

    f.probe = probe
    res, _ = _run(tmp_path, f)
    assert f.concats[0][2] is True
    assert res["lectures"][0]["concat_method"] == "reencode"
    assert any("재인코딩" in w for w in res["warnings"])


def test_run_single_scene_input(tmp_path):
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    p = tmp_path / "one.json"
    p.write_text(json.dumps({"scenes": data["scenes"][:1]}, ensure_ascii=False), encoding="utf-8")
    f = Fakes()
    res, _ = _run(tmp_path, f, input=p)
    assert len(res["lectures"]) == 1 and res["lectures"][0]["concat_method"] == "single_copy"
    # 씬 하나도 파일 복사가 아니라 concat(-c copy + faststart)으로 다시 쓴다 (재인코딩 없음)
    assert len(f.concats) == 1 and f.concats[0][0] == ["01"] and f.concats[0][2] is False


def test_ffmpeg_concat_copies_with_faststart_for_one_clip(tmp_path, monkeypatch):
    """씬 하나짜리 강의가 쓰는 ffmpeg 인자: -c copy 와 FASTSTART(-movflags +faststart), 재인코딩·crf·codec 옵션 없음 (진짜 ffmpeg 를 부르지 않는다)."""
    calls = []
    monkeypatch.setattr(lecture, "_remotion", lambda tool, args: calls.append((tool, args)))
    clip = tmp_path / "scenes" / "01" / "clip.mp4"
    clip.parent.mkdir(parents=True)
    clip.write_bytes(b"x")
    lecture.ffmpeg_concat([(clip, 12.5)], tmp_path / "l.concat.txt", tmp_path / "lecture_1.mp4", False)
    (tool, args), = calls
    assert tool == "ffmpeg"
    i = args.index("-movflags")
    assert args[i : i + 2] == lecture.FASTSTART == ["-movflags", "+faststart"]
    assert args[args.index("-c") + 1] == "copy"
    assert not {"-crf", "-c:v", "libx264", "-b:v"} & set(args)
    assert args[-1] == str((tmp_path / "lecture_1.mp4").resolve())
    assert "duration 12.500000" in (tmp_path / "l.concat.txt").read_text(encoding="utf-8")


def test_run_empty_and_invalid_input(tmp_path):
    f = Fakes()
    for body, msg in [
        ({"scenes": []}, "비어"),
        ({}, "scenes"),
        ({"scenes": [{"title": "t", "bullets": ["a", "b", "c"], "script": "x", "section": ""}]}, "section"),
    ]:
        p = tmp_path / "bad.json"
        p.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        with pytest.raises(SceneInputError, match=msg):
            _run(tmp_path, f, input=p)
    assert f.renders == []


def test_cli_param_error_exit_code(tmp_path, capsys):
    rc = lecture.main([str(SAMPLE), "--out", str(tmp_path / "o"), "--max-seconds", "30", "--min-seconds", "30"])
    assert rc == 1
    assert "min-seconds" in capsys.readouterr().err
    assert not (tmp_path / "o").exists()


def test_lecture_input_accepts_one_to_four_bullets_and_rejects_others():
    from pipeline.lecture import validate_lecture_input

    base = {"section": "s", "title": "t", "script": "x"}
    ok = [{**base, "bullets": list("abcd")[:n]} for n in (1, 2, 3, 4)]
    assert len(validate_lecture_input({"scenes": ok})) == 4
    for bullets in ([], list("abcde")):
        with pytest.raises(SceneInputError, match="씬 1: .*1~4개"):
            validate_lecture_input({"scenes": [{**base, "bullets": bullets}]})

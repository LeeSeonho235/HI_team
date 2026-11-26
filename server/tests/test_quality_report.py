"""pipeline.quality_report: 숫자+단위 추출, 고유어 수 정규화, 화면·대본 커버리지(missing / screen_missing), 대본 확인 필요, 길이 비율,
그리고 리포트가 실패하거나 느려도 문서 흐름(장면·대본·음성)의 결과·호출 수가 그대로인지. 실제 API 호출 없음."""

import json
import time

import pytest

from pipeline import outline_to_video as o2v
from pipeline import quality_report as qr
from pipeline.outline_to_scenes import load_context, make_scenes
from pipeline.quality_report import (
    COUNT_PHRASE_IGNORE,
    count_phrases,
    extract_numbers,
    scene_entry,
    script_numbers,
)
from tests.test_outline_to_scenes import FakeLLM, good_response
from tests.test_outline_to_scenes import sources_path  # noqa: F401  (fixture)
from tests.test_outline_to_video import ScriptLLM, no_network, outline_path, run  # noqa: F401  (fixture)


def norms(text: str) -> list[str]:
    return [x["norm"] for x in extract_numbers(text)]


def snorms(text: str) -> list[str]:
    return [x["norm"] for x in script_numbers(text)]


def checks(script: str, hay: str = "") -> list[str]:
    return [c["text"] for c in count_phrases(script, hay)]


# ---------------------------------------------------------------- 숫자 + 단위 추출


@pytest.mark.parametrize(("text", "expected"), [
    ("3명", ["3명"]), ("60장", ["60장"]), ("30MB", ["30MB"]), ("30 MB", ["30MB"]), ("30mb", ["30MB"]),
    ("1,000원", ["1000원"]), ("1000원", ["1000원"]), ("2.5배", ["2.5배"]), ("12개월", ["12개월"]),
    ("직원 3명 초과", ["3명"]), ("하루 3편", ["3편"]), ("최대 12장면까지", ["12장면"]), ("3편.", ["3편"]),
    ("숫자가 없는 장면입니다", []),
])
def test_extract_numbers(text, expected):
    assert norms(text) == expected


def test_decimal_and_month_are_not_split():
    assert norms("2.5배") == ["2.5배"]  # "2" 나 "5배" 로 잘리지 않는다
    assert norms("12개월") == ["12개월"]  # "12개" 가 아니다


def test_unit_needs_a_boundary():
    tok = extract_numbers("Windows 10 개발 환경")
    assert [(t["norm"], t["bare"]) for t in tok] == [("10", True)]  # "개발" 의 "개" 는 단위가 아니다


def test_markers_are_not_numbers():
    assert snorms("{{e1}}공유 서버 {{e2}}12장면") == ["12장면"]


# ---------------------------------------------------------------- 고유어 수 (대본)


@pytest.mark.parametrize(("text", "expected"), [
    ("열두 장면", ["12장면"]), ("다섯 번", ["5번"]), ("세 명", ["3명"]), ("두 배", ["2배"]), ("한 편", ["1편"]),
    ("스무 명", ["20명"]), ("서른두 개", ["32개"]),
])
def test_native_numbers_with_known_units(text, expected):
    assert snorms(text) == expected


@pytest.mark.parametrize("text", ["한편", "한번", "한꺼번에", "두 번째 장면", "세 번째", "한 영상에"])
def test_native_numbers_not_normalized(text):
    assert snorms(text) == []  # 붙여 쓴 굳은 표현, 서수, 단위가 아닌 낱말


@pytest.mark.parametrize("text", ["십이 장면", "삼십 메가바이트", "오 분"])
def test_known_miss_sino_numbers(text):
    assert snorms(text) == []  # 알려진 놓침: 한자어 수는 정규화하지 않는다


@pytest.mark.parametrize(("text", "unit_form"), [("30메가바이트", "30MB"), ("50퍼센트", "50%")])
def test_known_miss_spelled_units(text, unit_form):
    assert snorms(text) == [unit_form.rstrip("MB%")]  # 알려진 놓침: 한글로 풀어 쓴 단위는 단위로 보지 않아 숫자만 남는다 (30MB 와 같다고 보지 않음)


def test_known_miss_makes_in_script_false():
    e = scene_entry(2, body(bullets=["장면", "용량", "시간"]), {}, "{{e1}}십이 장면 {{e2}}삼십 메가바이트 {{e3}}오 분", "12장면, 30MB, 5분", "", "")
    assert [n["in_script"] for n in e["numbers"]] == [False, False, False] and e["missing"] == ["12장면", "30MB", "5분"]


# ---------------------------------------------------------------- script_check (b): 수량 표현


@pytest.mark.parametrize("text", ["한 번", "한번", "한 가지", "한가지", "한편", "한 마디", "한마디", "한 쪽", "한쪽", "한 번에", "한번에", "한꺼번에",
                                  "두 번째 장면", "한 편", "열두 장면", "세 명"])
def test_count_phrase_ignored(text):
    assert checks(text) == []


def test_count_phrase_ignore_list_is_fixed():
    assert COUNT_PHRASE_IGNORE == ("한 가지", "한가지", "한 번", "한번", "한편", "한 마디", "한마디", "한 쪽", "한쪽", "한 번에", "한번에", "한꺼번에", "한 걸음")
    assert qr.LIST_COUNT_WORDS == ("가지", "곳", "갈래", "단계", "부분", "종류", "가닥", "측면")


def test_count_phrase_caught():
    assert checks("수정은 한 영상에 최대 5번까지") == ["한 영상에"]


def test_count_phrase_already_in_source_is_not_caught():
    assert checks("한 계정당 하루 3편", hay="한 계정은 하루에 3편까지") == []


# ---------------------------------------------------------------- 장면 하나: missing / screen_missing / script_check / 길이


POINT = "영상은 한 편에 최대 12장면, 수정 5번, 계정당 하루 3편까지 만듭니다."
CHUNK = POINT + " 파일은 30MB, ppt 60장까지 올릴 수 있습니다. 한 계정은 하루에 3편까지 만듭니다."


def body(**screen) -> dict:
    return {"role": "body", "template": "explain_fanout", "title": "영상 제작 한도", "bullets": ["장면 수", "수정 횟수", "하루 제작"],
            "target_chars": 180, "source_text": CHUNK, **screen}


def test_screen_missing_pattern_of_the_2m30s_video():
    # 대본에만 12·5·3 이 있고 화면에는 없다 (이번 2:30 영상의 표 장면)
    script = "{{e1}}영상 한 편은 최대 12장면까지 만들 수 있어요. {{e2}}수정은 한 영상에 최대 5번까지 할 수 있어요. {{e3}}하루에는 3편까지예요."
    e = scene_entry(3, body(), {"points": ["S1.P3"], "sources": ["c1"]}, script, POINT, CHUNK, CHUNK)
    assert e["screen_missing"] == ["12장면", "5번", "3편"] and e["missing"] == []
    assert [c["text"] for c in e["script_check"]] == ["한 영상에"]
    assert {s["norm"] for s in e["source_only"]} == {"30MB", "60장"}  # 조각에만 있는 숫자는 기록만 (세지 않는다)


def test_missing_and_ok_and_native_in_script():
    script = "{{e1}}열두 장면까지 만들 수 있어요. {{e2}}수정 횟수도 정해져 있어요. {{e3}}하루 제작도 정해져 있어요."
    e = scene_entry(3, body(bullets=["12장면", "수정 횟수", "하루 제작"]), {"points": ["S1.P3"]}, script, POINT, CHUNK, CHUNK)
    by = {n["norm"]: n for n in e["numbers"]}
    assert by["12장면"]["status"] == "ok" and by["12장면"]["in_script"]  # "열두 장면" -> 12장면
    assert e["missing"] == ["5번", "3편"] and e["screen_missing"] == [] and e["script_check"] == []


def test_number_only_match_is_recorded():
    e = scene_entry(2, body(bullets=["12개", "수정", "하루"]), {}, "{{e1}}가 {{e2}}나 {{e3}}다", "보관은 12개월입니다.", "", "")
    n = e["numbers"][0]
    assert n["norm"] == "12개월" and n["status"] == "missing" and n["match"] == "number_only" and n["number_only"] == ["screen"]


def check_norms(script: str) -> set[str]:
    e = scene_entry(2, body(), {}, script, POINT, CHUNK, CHUNK)
    return {c["norm"] for c in e["script_check"] if c["kind"] == "number"}


def test_script_number_with_unit_not_in_source_is_checked():
    assert check_norms("{{e1}}20장면도 돼요. {{e2}}한 명씩 들어와요. {{e3}}끝.") == {"20장면"}  # 고유어 "한 명"(1) 은 잡지 않는다
    assert check_norms("{{e1}}문제3개를 풀어요 {{e2}}나 {{e3}}다") == {"3개"}  # "문제" 의 "제" 는 번호가 아니다


@pytest.mark.parametrize("script", [
    "{{e1}}오후 2시에 시작하고 1 개요를 봐요 {{e2}}나 {{e3}}다",  # 단위 없는 숫자
    "{{e1}}Windows 10 개발 환경 {{e2}}Dense 64 층 {{e3}}el2싸이트",  # 라틴 글자 바로 뒤 (띄어쓰기 한 칸 포함)
    "{{e1}}제1편을 보고 {{e2}}제 3권도 {{e3}}다",  # "제N" 번호
])
def test_script_check_exclusion_rules(script):
    assert check_norms(script) == set()


def test_exclusion_is_per_occurrence():
    # 같은 숫자가 "제1편" 으로 한 번, 그냥 "1편" 으로 한 번 나오면 그냥 쓴 자리는 확인한다 (근거에 1편이 없을 때)
    assert check_norms("{{e1}}제1편 {{e2}}그리고 1편도 {{e3}}다") == {"1편"}


# ---------------------------------------------------------------- 마무리 잡음 규칙: 목록 세는 말, "열", "한 걸음", 날짜 / 기간


@pytest.mark.parametrize("text", ["세 가지", "두 곳", "두 갈래로", "세 단계", "두 부분", "세 종류", "두 가닥", "두 측면", "3가지", "2곳", "3단계"])
def test_list_count_words_are_not_checked(text):
    assert check_norms("{{e1}}" + text + " {{e2}}나 {{e3}}다") == set() and checks(text) == []


@pytest.mark.parametrize("text", ["열 이름을 지정해요", "회의를 열 때는", "열다", "열 예정이에요"])
def test_yeol_is_a_number_only_with_unit(text):
    assert snorms(text) == [] and checks(text) == []


def test_yeol_with_unit_is_a_number():
    assert snorms("열 명") == ["10명"] and check_norms("{{e1}}열 명이 와요 {{e2}}나 {{e3}}다") == {"10명"}


def test_han_georeum_is_ignored():
    assert checks("한 걸음 더 나아가요") == []


@pytest.mark.parametrize("text", ["2025년 3월 15일", "3월에", "14:00", "오후 2시 14:00부터", "2025.1.1", "2025-01-01", "11월 21일 토요일"])
def test_dates_are_not_checked(text):
    assert check_norms("{{e1}}" + text + " {{e2}}나 {{e3}}다") == set()


@pytest.mark.parametrize(("text", "norm"), [("3개월", "3개월"), ("7일 이내", "7일"), ("3년 계약", "3년"), ("2주", "2주")])
def test_periods_are_still_checked(text, norm):
    assert check_norms("{{e1}}" + text + " {{e2}}나 {{e3}}다") == {norm}


def test_known_limit_lone_day_is_a_period():
    assert check_norms("{{e1}}1일부터 {{e2}}나 {{e3}}다") == {"1일"}  # 형태로만 구분: 혼자 쓴 날짜는 기간으로 보고 확인 대상에 남는다


def test_bare_numbers_are_recorded_but_not_counted_as_missing():
    e = scene_entry(2, body(bullets=["가", "나", "다"]), {}, "{{e1}}가 {{e2}}나 {{e3}}다", "오후 14 시작, 회의실 3, 12장면", "", "")
    bare = [n for n in e["numbers"] if n["bare"]]
    assert {n["norm"] for n in bare} == {"14", "3"} and all(n["status"] == "missing" for n in bare)
    assert e["missing"] == ["12장면"] and e["screen_missing"] == []
    rep = qr.build_report({"sections": [{"points": [{"id": "A", "text": "오후 14 시작, 회의실 3, 12장면"}]}]}, lambda c: "", [body()],
                          {"scenes": [{"points": ["A"]}]}, [{"script": "{{e1}}14 {{e2}}3 {{e3}}다"}])  # fmt: skip
    assert rep["summary"]["bare_numbers"] == 2 and rep["summary"]["screen_missing"] == 0 and rep["summary"]["missing"] == 1


def test_no_number_scene():
    e = scene_entry(2, body(bullets=["목적", "독자"]), {}, "{{e1}}목적을 정해요. {{e2}}독자를 생각해요.", "먼저 목적을 정한다.", "", "먼저 목적을 정한다.")
    assert e["numbers"] == [] and e["missing"] == [] and e["screen_missing"] == [] and e["script_check"] == []


def test_texts_and_cells_count_as_screen():
    sc = {**body(), "template": "explain_table", "columns": ["지금", "도입 후"], "texts": [["12장면", "조정"], ["5번", "조정"], ["3편", "조정"]]}
    e = scene_entry(3, sc, {}, "{{e1}}가 {{e2}}나 {{e3}}다", POINT, "", "")
    assert e["missing"] == [] and e["screen_missing"] == [] and all(n["on_screen"] for n in e["numbers"])


def test_length_ratio_and_flag():
    e = scene_entry(2, body(source_text="가" * 100, target_chars=180), {}, "", POINT, "", "가" * 100)
    assert e["length"] == {"target_chars": 180, "source_chars": 100, "ratio": 1.8, "flag": True, "point_chars": 32, "thin_source": False}
    e = scene_entry(2, body(source_text="가" * 300, target_chars=180), {}, "", POINT, "", "가" * 300)
    assert e["length"]["ratio"] == 0.6 and e["length"]["flag"] is False
    e = scene_entry(2, body(source_text="가" * 120, target_chars=180), {}, "", POINT, "", "가" * 120)
    assert e["length"]["ratio"] == 1.5 and e["length"]["flag"] is False  # 기준은 1.5 초과


def test_intro_keeps_ratio_but_is_not_flagged():
    e = scene_entry(1, {**body(), "role": "intro"}, {}, "12장면", POINT, CHUNK, "가" * 50)
    assert e["skipped"] == "intro_outro" and e["numbers"] is None
    assert e["length"]["ratio"] == 3.6 and e["length"]["flag"] is False and "thin_source" not in e["length"]


def test_outro_can_be_flagged():
    e = scene_entry(6, {**body(), "role": "outro"}, {}, "", "", "", "가" * 50)
    assert e["skipped"] == "intro_outro" and e["length"]["flag"] is True and "thin_source" not in e["length"]


@pytest.mark.parametrize(("point", "thin"), [("가" * 29, True), ("가" * 30, False), ("가 " * 29, True), ("", True)])
def test_thin_source_by_point_chars_without_spaces(point, thin):
    e = scene_entry(2, body(), {}, "", point, CHUNK, CHUNK)
    assert e["length"]["thin_source"] is thin


def test_summary_lists_thin_source_scenes():
    pts = {"sections": [{"points": [{"id": "A", "text": "짧은 글"}, {"id": "B", "text": POINT}]}]}
    rep = qr.build_report(pts, lambda c: "", [{**body(), "role": "intro"}, body(), body()],
                          {"scenes": [{}, {"points": ["A"]}, {"points": ["B"]}]}, [{"script": ""}] * 3)  # fmt: skip
    assert rep["summary"]["thin_source"] == [2] and rep["constants"]["thin_source_chars"] == 30


# ---------------------------------------------------------------- 리포트 묶음


def test_one_bad_scene_is_isolated():
    scenes = [body(), {"role": "body", "bullets": 5}]  # 두 번째 장면은 모양이 틀렸다
    rep = qr.build_report({"sections": [{"points": [{"id": "S1.P3", "text": POINT}]}]}, lambda c: CHUNK, scenes,
                          {"scenes": [{"points": ["S1.P3"], "sources": ["c1"]}, {"points": []}]},
                          [{"script": "{{e1}}12장면 {{e2}}5번 {{e3}}3편"}, {"script": ""}])  # fmt: skip
    assert len(rep["scenes"]) == 1 and rep["errors"] == [{"scene": 2, "error": "TypeError"}] and rep["summary"]["errors"] == 1


def test_too_large_input_is_skipped(monkeypatch):
    monkeypatch.setattr(qr, "MAX_INPUT_CHARS", 10)
    rep = qr.build_report({}, lambda c: "", [body()], {"scenes": [{}]}, [{"script": "가"}])
    assert rep["skipped"] == "too_large" and rep["scenes"] == []


# ---------------------------------------------------------------- 문서 흐름에 영향 없음 (mock 끝까지, 가짜 real)

KEEP = ("1_scenes/scenes_input.json", "1_scenes/plan.json", "2_script/scenes.json", "2_script/result.json")


def files(out) -> dict[str, bytes]:
    return {k: (out / k).read_bytes() for k in KEEP}


def stable(out) -> tuple:
    status = json.loads((out / "status.json").read_text())
    result = json.loads((out / "video_result.json").read_text())
    return status["state"], {k: v["state"] for k, v in status["stages"].items()}, sorted(result), result["calls"], [l["file"] for l in result["lectures"]]


def test_report_written_and_other_files_unchanged(tmp_path, outline_path, sources_path, monkeypatch):  # noqa: F811
    run(tmp_path, outline_path, sources_path, out="with")
    monkeypatch.setattr(o2v, "safe_quality_report", lambda *a, **k: None)
    run(tmp_path, outline_path, sources_path, out="without")
    a, b = tmp_path / "with", tmp_path / "without"
    rep = json.loads((a / qr.REPORT_NAME).read_text())
    assert rep["kind"] == "quality_report" and rep["summary"]["scenes"] == 9 and not (b / qr.REPORT_NAME).exists()
    assert files(a) == files(b) and stable(a) == stable(b)  # 기존 결과 파일은 내용까지 같다


@pytest.mark.parametrize("where", ["build", "write", "read"])
def test_report_failure_does_not_affect_job(tmp_path, outline_path, sources_path, monkeypatch, where):  # noqa: F811
    run(tmp_path, outline_path, sources_path, out="base")

    def boom(*a, **k):
        raise (OSError if where == "write" else RuntimeError)("x")

    monkeypatch.setattr(qr, {"build": "build_report", "write": "write_report", "read": "_read"}[where], boom)
    res, render = run(tmp_path, outline_path, sources_path, out="broken")
    out = tmp_path / "broken"
    assert json.loads((out / "status.json").read_text())["state"] == "done" and render.calls == 9
    assert not (out / qr.REPORT_NAME).exists() and not (out / (qr.REPORT_NAME + ".tmp")).exists()
    assert files(out) == files(tmp_path / "base") and stable(out) == stable(tmp_path / "base")


def test_unwritable_report_path_does_not_affect_job(tmp_path, outline_path, sources_path):  # noqa: F811
    run(tmp_path, outline_path, sources_path, out="out")
    out = tmp_path / "out"
    before = files(out)
    (out / qr.REPORT_NAME).unlink()
    (out / qr.REPORT_NAME).mkdir()  # 같은 이름의 폴더가 있어 파일을 쓸 수 없다 (os.replace 실패)
    res, render = run(tmp_path, outline_path, sources_path, out="out")  # 다시 돌리기: 단계는 재사용, 리포트 쓰기만 실패
    assert json.loads((out / "status.json").read_text())["state"] == "done" and res["reused_stages"] == ["scenes", "script", "lecture"]
    assert files(out) == before and (out / qr.REPORT_NAME).is_dir() and not (out / (qr.REPORT_NAME + ".tmp")).exists()


def test_slow_report_does_not_change_results(tmp_path, outline_path, sources_path, monkeypatch):  # noqa: F811
    run(tmp_path, outline_path, sources_path, out="base")
    real = qr.build_report

    def slow(*a, **k):
        time.sleep(0.3)
        return real(*a, **k)

    monkeypatch.setattr(qr, "build_report", slow)
    run(tmp_path, outline_path, sources_path, out="slow")
    assert files(tmp_path / "slow") == files(tmp_path / "base") and stable(tmp_path / "slow") == stable(tmp_path / "base")


def test_fake_real_call_counts_same_with_failing_report(tmp_path, outline_path, sources_path, monkeypatch):  # noqa: F811
    counts = []
    for broken in (False, True):
        if broken:
            monkeypatch.setattr(qr, "build_report", lambda *a, **k: 1 / 0)
        ctx = load_context(outline_path, sources_path)
        scenes, _ = make_scenes(ctx, FakeLLM(good_response()), "claude-haiku-5-5")
        script_llm, scenes_llm = ScriptLLM(scenes), FakeLLM(good_response())
        res, render = run(tmp_path, outline_path, sources_path, out=f"r{broken}", llm_mode="real", tts_mode="mock", llm=script_llm,
                          scenes_llm=scenes_llm, yes=True)  # fmt: skip
        counts.append((len(scenes_llm.calls), script_llm.calls, render.calls, res["calls"]["llm"]))
    assert counts[0] == counts[1] and counts[0][:2] == (1, 8)


# ---------------------------------------------------------------- 도입·정리·자막 (PR 3, 기록만)


def test_intro_recap_subtitle_keys_in_job_report(tmp_path, outline_path, sources_path):  # noqa: F811
    run(tmp_path, outline_path, sources_path, out="out")
    rep = json.loads((tmp_path / "out" / qr.REPORT_NAME).read_text())
    assert rep["version"] == 1 and not rep["errors"]
    assert rep["intro"] == {"sections": 2, "points": 7, "items": 2, "expected": 2, "match": True, "template": "explain_fanout"}
    assert rep["recap"]["items"] == len(rep["recap"]["overlap"]) and rep["recap"]["template"] == "explain_lines"
    subs = rep["subtitle_overlap"]
    assert subs["basis"] == "script_cues" and subs["cues"] == sum(r["cues"] for r in subs["scenes"]) and len(subs["scenes"]) == 9


def test_intro_entry_expected():
    def outline(*pts_per_section):
        return {"sections": [{"points": [{"text": "x"}] * n} for n in pts_per_section]}

    intro = [{"role": "intro", "template": "explain_lines", "bullets": ["a"]}]
    assert qr.intro_entry(outline(2, 1), intro)["expected"] == 2 and qr.intro_entry(outline(2, 1), intro)["match"] is False
    assert qr.intro_entry(outline(3), intro)["expected"] == 3  # 섹션 1개: 핵심 내용 2~4개
    assert qr.intro_entry(outline(1), intro)["expected"] is None and qr.intro_entry(outline(1), intro)["match"] is None
    assert qr.intro_entry(outline(1, 1, 1, 1, 1), intro)["expected"] is None  # 섹션 5개 이상은 템플릿 한도라 기대값 없음
    assert qr.intro_entry(outline(2), [{"role": "body", "bullets": []}]) is None


def test_recap_entry_overlap_with_points():
    o = {"sections": [{"points": [{"text": "기업에서는 동시 사용자를 단계적으로 늘려 시험한 뒤 여러 명이 함께 씁니다."},
                                  {"text": "업로드는 30MB, ppt 60장까지이며 회사 서버에 맞춰 높일 수 있습니다."}]}]}  # fmt: skip
    outro = {"role": "outro", "template": "explain_checklist",
             "bullets": ["기업에서는 동시 사용자를 단계적으로 늘린다", "업로드 30MB·60장", "도입 전에 담당자와 상의"]}  # fmt: skip
    r = qr.recap_entry(o, [{"role": "intro"}, outro])
    assert r["overlap"][0] >= qr.RECAP_OVERLAP_FLAG and r["overlap"][2] < qr.RECAP_OVERLAP_FLAG
    assert r["over"] == sum(v >= qr.RECAP_OVERLAP_FLAG for v in r["overlap"]) and r["ratio"] == round(r["over"] / 3, 2)
    assert r["items_with_number"] == 1 and r["flag"] is True
    assert qr.recap_entry(o, [outro, {"role": "body"}]) is None


def test_subtitle_overlap_counts_cues_equal_to_screen():
    sc = {"role": "body", "title": "업로드 한도", "bullets": ["파일 하나는 30MB까지 올릴 수 있다", "서버"]}
    script = "{{e1}}파일 하나는 30MB까지 올릴 수 있다. 회사에서 쓰면 {{e2}}서버에 맞춰 바뀌어요. 짧다."
    r = qr.subtitle_overlap([sc], [{"script": script}])
    assert r["cues"] == 2 and r["over"] == 1 and r["scenes"] == [{"scene": 1, "role": "body", "cues": 2, "over": 1}]  # "짧다." 는 6자 미만


def test_new_keys_failure_is_recorded_not_raised(monkeypatch):
    monkeypatch.setattr(qr, "subtitle_overlap", lambda *a: 1 / 0)
    rep = qr.build_report({"sections": []}, lambda cid: "", [{"role": "intro", "bullets": ["a"]}], {"scenes": [{}]}, [{"script": "가나다."}])
    assert {"part": "subtitle_overlap", "error": "ZeroDivisionError"} in rep["errors"] and "intro" in rep and "subtitle_overlap" not in rep

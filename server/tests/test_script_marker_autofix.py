"""대본 단계에서 마커가 빠졌을 때: 재요청 안내(빠진 마커·항목 이름), 재요청까지 실패하면 빠진 마커 자동 보정, 실패 기록 보존.

재현 사례: 작업 cd4b1d79 의 4번째 장면 (explain_table 4행). 모델이 "수정"과 "하루 제작" 두 행을 한 문장에 합쳐 {{e3}} 을 빠뜨렸고,
재요청도 같은 모양이라 작업 전체가 실패했다. 외부 호출 없음 (가짜 LLM).
"""

import json
import logging
import socket
import urllib.request

import pytest

from api.jobs import JobManager
from api.settings import ApiSettings
from pipeline import error_archive as ea
from pipeline import script_gen as sg


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("테스트에서 실제 네트워크 접근 시도")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)


class FakeLLM:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls: list[tuple[str, str]] = []

    def generate_json(self, system, prompt, schema, images=None):
        self.calls.append((system, prompt))
        return schema(script=self.responses.pop(0))


ROWS = ["영상 한 편", "수정", "하루 제작", "업로드"]


def table_scene(**kw):
    """작업 cd4b1d79 의 4번째 장면 (scenes_input.json 그대로, source_text 만 줄임)."""
    base = {
        "section": "사용 제한과 기업 도입",
        "title": "제작 한도와 업로드 크기",
        "template": "explain_table",
        "bullets": list(ROWS),
        "columns": ["지금", "기업 도입 후"],
        "texts": [["최대 12장면", "예산에 맞춰 조정"], ["5번까지", "예산에 맞춰 조정"], ["3편까지", "사용량에 맞춰 조정"],
                  ["30MB, PPT 60장", "회사 서버에 맞춰 상향"]],  # fmt: skip
        "theme": "navy",
        "role": "body",
        "target_chars": 180,
        "source_text": "제작 한도와 업로드 크기는 기업 도입 시 조정할 수 있습니다.",
        "layout_version": 3,
        "label": "01 · 사용 제한과 기업 도입",
    }
    return {**base, **kw}


# 실제 실패한 재요청 응답 (llm_cache c993ed9f…): 두 번째 문장에 "수정"과 "하루 제작"을 합쳐 {{e3}} 이 없다. 마커를 뺀 152자 (분량 부족)
MERGED_SHORT = (
    "먼저 {{e1}}영상 한 편은 지금 12장면까지 만들 수 있어요. 기업 도입 후에는 예산에 맞춰 조정해요. "
    "이어서 {{e2}}수정은 지금 5번까지 가능하고, 하루 제작은 3편까지예요. "
    "마지막으로 {{e4}}업로드는 30MB와 PPT 60장이 한도예요. 기업 도입 후에는 회사 서버에 맞춰 높일 수 있어요."
)
# 같은 모양에 분량만 범위 안 (162~198자): 길이 경고 허용 없이도 보정만으로 통과해야 한다
MERGED = "지금 한도와 기업 도입 뒤 한도를 표로 비교해요. " + MERGED_SHORT


def write_input(tmp_path, scenes):
    p = tmp_path / "in.json"
    p.write_text(json.dumps({"scenes": scenes}, ensure_ascii=False), encoding="utf-8")
    return p


def run(tmp_path, scenes, llm, **kw):
    return sg.run_script_gen(write_input(tmp_path, scenes), tmp_path / "out", llm=llm, model_label="claude-haiku-5-5",
                             say=lambda s: None, **kw)  # fmt: skip


def marker_ids(script):
    return [m.id for m in sg.parse_markers(script).markers]


def clean(script):
    return sg.parse_markers(script).clean_text


# ---- 1. 재요청 안내 ----------------------------------------------------------


def test_missing_markers_found_from_previous_script():
    assert sg.missing_markers(MERGED, 4) == [3]
    assert sg.missing_markers("{{ e1 }}형식 오류", 4) == []  # 형식이 틀리면 짚지 않는다 (marker_format 안내가 따로 있다)


def test_retry_prompt_names_missing_marker_and_row():
    sc = sg.validate_slides({"scenes": [table_scene()]})[0]
    vs = sg.validate_script(MERGED, 180, 4)
    _, user = sg.build_prompts(sc, vs, MERGED)
    assert "{{e3}}(하루 제작)이 빠졌습니다. 표의 각 행은 문장 하나로 따로 말하고, 행을 합치지 마세요." in user


def test_retry_prompt_generic_items_for_other_templates():
    v = sg.Violation("marker_set", {"found": 2, "expected": 3})
    line = sg._describe(v, 3, ["랜선", "공유기", "규칙"], "title_bullets", "{{e1}}랜선이에요. 공유기예요. {{e3}}규칙이에요.")
    assert line.startswith("{{e2}}(공유기)이 빠졌습니다. 각 항목은 문장 하나로 따로 말하고, 항목을 합치지 마세요.")


def test_retry_prompt_without_missing_marker_is_unchanged():  # 마커가 더 많은 경우(빠진 것 없음)는 예전 안내
    v = sg.Violation("marker_set", {"found": 4, "expected": 3})
    assert sg._describe(v, 3, previous="{{e1}}가. {{e2}}나. {{e3}}다. {{e4}}라.") == "마커가 4개입니다. {{e1}}, {{e2}}, {{e3}}를 각각 정확히 한 번씩 넣으세요."


# ---- 2. 자동 보정 (함수) -------------------------------------------------------


def test_autofix_merged_rows_inserts_before_row_name():
    fixed, added = sg.autofix_markers(MERGED, table_scene())
    assert added == ["e3"]
    assert marker_ids(fixed) == ["e1", "e2", "e3", "e4"]
    assert "{{e2}}수정은 지금 5번까지 가능하고, {{e3}}하루 제작은 3편까지예요." in fixed  # 합쳐진 문장이라 이름 바로 앞
    assert clean(fixed) == clean(MERGED)  # 음성 글자는 그대로


def test_autofix_name_in_own_sentence_goes_to_sentence_start():
    s = ("먼저 {{e1}}영상 한 편은 12장면까지예요. 이어서 {{e2}}수정은 5번까지예요. "
         "그리고 하루 제작은 3편까지예요. 마지막으로 {{e4}}업로드는 30MB까지예요.")  # fmt: skip
    fixed, _ = sg.autofix_markers(s, table_scene())
    assert "{{e3}}그리고 하루 제작은" in fixed and marker_ids(fixed) == ["e1", "e2", "e3", "e4"]


def test_autofix_name_not_found_uses_boundary_between_markers():
    s = ("먼저 {{e1}}영상 한 편은 12장면까지예요. 이어서 {{e2}}수정은 5번까지예요. "
         "계정마다 하루 세 편을 만들 수 있어요. 마지막으로 {{e4}}업로드는 30MB까지예요.")  # fmt: skip
    fixed, added = sg.autofix_markers(s, table_scene())
    assert added == ["e3"]
    assert "{{e3}}계정마다 하루 세 편을" in fixed and marker_ids(fixed) == ["e1", "e2", "e3", "e4"]


def test_autofix_name_not_found_no_sentence_between_uses_boundary_after_previous_marker():
    s = "먼저 {{e1}}영상 한 편은 12장면까지예요. 이어서 {{e2}}수정은 5번까지예요. 마지막으로 {{e4}}업로드는 30MB까지예요."
    fixed, _ = sg.autofix_markers(s, table_scene())
    assert "5번까지예요. {{e3}}마지막으로 {{e4}}업로드는" in fixed  # 앞 마커 바로 뒤 문장 경계
    assert marker_ids(fixed) == ["e1", "e2", "e3", "e4"]


def test_autofix_several_missing_keeps_order():
    s = "먼저 {{e1}}영상 한 편은 12장면까지예요. 수정은 5번, 하루 제작은 3편까지예요. 마지막으로 {{e4}}업로드는 30MB까지예요."
    fixed, added = sg.autofix_markers(s, table_scene())
    assert added == ["e2", "e3"]
    assert marker_ids(fixed) == ["e1", "e2", "e3", "e4"]
    assert "{{e2}}수정은 5번, {{e3}}하루 제작은" in fixed


def test_autofix_first_marker_missing():
    s = "영상 한 편은 12장면까지예요. 이어서 {{e2}}수정은 5번까지예요. {{e3}}하루 제작은 3편이에요. {{e4}}업로드는 30MB예요."
    fixed, added = sg.autofix_markers(s, table_scene())
    assert added == ["e1"] and fixed.startswith("{{e1}}영상 한 편은")


@pytest.mark.parametrize(
    "script",
    [
        "마커가 하나도 없는 대본이에요. 영상 한 편, 수정, 하루 제작, 업로드를 말해요.",  # 마커 0개
        "{{e2}}수정은 5번이에요. {{e1}}영상 한 편은 12장면이에요. {{e4}}업로드는 30MB예요.",  # 순서가 꼬임
        "{{e1}}영상 한 편이에요. {{e2}}수정이에요. {{e2}}다시 수정이에요. {{e4}}업로드예요.",  # 중복
        "{{e1}}영상 한 편이에요. {{e2}}수정이에요. {{e5}}하루 제작이에요. {{e4}}업로드예요.",  # 없는 번호
        "{{ e1 }}영상 한 편이에요. {{e2}}수정이에요. {{e4}}업로드예요.",  # 형식 오류
        "",
    ],
)
def test_autofix_refuses_unfixable(script):
    assert sg.autofix_markers(script, table_scene()) is None


def test_autofix_nothing_missing_returns_none():
    s = "{{e1}}영상 한 편이에요. {{e2}}수정이에요. {{e3}}하루 제작이에요. {{e4}}업로드예요."
    assert sg.autofix_markers(s, table_scene()) is None


# ---- 2. 자동 보정 (run_script_gen) ----------------------------------------------


def test_run_merged_table_rows_autofixed_not_failed(tmp_path):
    llm = FakeLLM(MERGED, MERGED)  # 재요청까지 같은 모양
    res = run(tmp_path, [table_scene()], llm)
    assert len(llm.calls) == 2
    out = json.loads((tmp_path / "out" / "scenes.json").read_text(encoding="utf-8"))["scenes"][0]
    assert marker_ids(out["script"]) == ["e1", "e2", "e3", "e4"]  # 마커 4개, 순서 유지
    assert not (tmp_path / "out" / "errors.json").exists()  # 실패하지 않음
    assert res["warnings"] == ["marker_autofixed: scene 1, e3"]
    assert res["marker_autofixed"] == [{"scene": 1, "scene_index": 0, "markers": ["e3"]}]
    assert res["scenes"][0]["marker_autofixed"] == ["e3"] and res["scenes"][0]["markers"] == ["e1", "e2", "e3", "e4"]
    assert sg.script_warning_count(res) == 1
    assert "{{e3}}(하루 제작)이 빠졌습니다." in llm.calls[1][1]  # 재요청에 빠진 마커와 행 이름을 알렸다


def test_run_autofix_scene_number_is_one_based(tmp_path):
    ok = MERGED.replace("하루 제작은", "{{e3}}하루 제작은")  # 첫 장면은 한 번에 통과
    res = run(tmp_path, [table_scene(), table_scene(title="두 번째 표")], FakeLLM(ok, MERGED, MERGED))
    assert res["warnings"] == ["marker_autofixed: scene 2, e3"]


def test_run_autofix_with_length_warning_like_the_real_job(tmp_path):
    # 실제 작업처럼 분량도 부족 (152자): 문서 흐름은 길이 경고를 허용하므로 보정 + 길이 경고로 통과한다
    res = run(tmp_path, [table_scene()], FakeLLM(MERGED_SHORT, MERGED_SHORT), allow_length_warning=True)
    assert res["warnings"] == ["marker_autofixed: scene 1, e3"]
    assert res["length_warning_scenes"] == [0]
    assert sg.script_warning_count(res) == 2


def test_run_autofix_short_without_length_warning_still_fails(tmp_path):
    with pytest.raises(sg.ScriptGenError):  # 마커는 고칠 수 있어도 분량 위반은 예전처럼 길이 경고 허용이 있어야 통과
        run(tmp_path, [table_scene()], FakeLLM(MERGED_SHORT, MERGED_SHORT))


def test_run_unfixable_still_fails(tmp_path):
    bad = "마커가 하나도 없는 대본이에요. " * 8
    with pytest.raises(sg.ScriptGenError):
        run(tmp_path, [table_scene()], FakeLLM(bad, bad), allow_length_warning=True)
    err = json.loads((tmp_path / "out" / "errors.json").read_text(encoding="utf-8"))["errors"][0]
    assert "marker_set" in {v["kind"] for v in err["violations"]}


def test_run_passing_scene_has_no_autofix_keys(tmp_path):
    ok = MERGED.replace("하루 제작은", "{{e3}}하루 제작은")
    res = run(tmp_path, [table_scene()], FakeLLM(ok))
    assert "warnings" not in res and "marker_autofixed" not in res and "marker_autofixed" not in res["scenes"][0]


# ---- 3. 실패 기록 보존 ----------------------------------------------------------


def test_errors_json_archived_on_rerun(tmp_path):
    bad = "마커가 하나도 없는 대본이에요. " * 8
    with pytest.raises(sg.ScriptGenError):
        run(tmp_path, [table_scene()], FakeLLM(bad, bad), allow_length_warning=True)
    first = (tmp_path / "out" / "errors.json").read_text(encoding="utf-8")
    run(tmp_path, [table_scene()], FakeLLM(MERGED, MERGED))  # 다시 시도 (성공)
    out = tmp_path / "out"
    assert not (out / "errors.json").exists()
    assert (out / "errors_1.json").read_text(encoding="utf-8") == first


def test_archive_numbers_and_reset_keeps_archives(tmp_path):
    d = tmp_path / "2_script"
    d.mkdir()
    for n in (1, 2):
        (d / "errors.json").write_text(f'{{"n": {n}}}', encoding="utf-8")
        assert ea.archive_errors(d).name == f"errors_{n}.json"
    (d / "errors.json").write_text('{"n": 3}', encoding="utf-8")
    (d / "scenes.json").write_text("{}", encoding="utf-8")
    ea.reset_stage_dir(d)  # 다시 시도할 때 단계 폴더를 비운다
    assert sorted(p.name for p in d.iterdir()) == ["errors_1.json", "errors_2.json", "errors_3.json"]
    assert json.loads((d / "errors_3.json").read_text()) == {"n": 3}


def test_reset_without_errors_removes_folder(tmp_path):
    d = tmp_path / "2_script"
    d.mkdir()
    (d / "scenes.json").write_text("{}", encoding="utf-8")
    ea.reset_stage_dir(d)
    assert not d.exists()  # 예전 rmtree 와 같다
    assert ea.archive_errors(d) is None


def test_failed_job_logs_script_error_message(tmp_path, caplog):
    settings = ApiSettings(_env_file=None, jobs_dir=tmp_path / "jobs")
    manager = JobManager(settings)
    job_id = "a" * 32
    (tmp_path / "jobs" / job_id).mkdir(parents=True)
    msg = "씬 3 대본 생성 실패, 중단합니다 (marker_set, length_out_of_range). out/errors.json 참고"

    def work(job_dir, on_progress):
        raise sg.ScriptGenError(msg)

    with caplog.at_level(logging.WARNING, logger="api.jobs"):
        manager._guard(job_id, work)
    assert f"job {job_id} failed: ScriptGenError ({msg})" in caplog.text


def test_failed_job_other_errors_log_class_name_only(tmp_path, caplog):
    settings = ApiSettings(_env_file=None, jobs_dir=tmp_path / "jobs")
    manager = JobManager(settings)
    job_id = "b" * 32
    (tmp_path / "jobs" / job_id).mkdir(parents=True)

    def work(job_dir, on_progress):
        raise ValueError("원문 조각이 들어갈 수 있는 메시지")

    with caplog.at_level(logging.WARNING, logger="api.jobs"):
        manager._guard(job_id, work)
    assert f"job {job_id} failed: ValueError" in caplog.text and "원문 조각" not in caplog.text


def test_quality_report_carries_autofix_warning():
    from pipeline import quality_report as qr

    res = {"warnings": ["marker_autofixed: scene 1, e3"]}
    rep = qr.build_report({"sections": []}, lambda cid: "", [{"role": "intro", "bullets": ["a"]}], {"scenes": [{}]},
                          [{"script": "가나다."}], res)  # fmt: skip
    assert rep["summary"]["marker_autofixed"] == ["marker_autofixed: scene 1, e3"]
    assert qr.build_report({"sections": []}, lambda cid: "", [{"role": "intro", "bullets": ["a"]}], {"scenes": [{}]},
                           [{"script": "가나다."}])["summary"]["marker_autofixed"] == []  # fmt: skip

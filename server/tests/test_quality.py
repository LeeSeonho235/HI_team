"""quality.generate / quality.eval: claude CLI 는 가짜 runner 로만 부른다 (실제 호출 금지)."""

import json
from pathlib import Path

import pytest

from pipeline.script_gen import template_script, validate_slides
from providers.llm.claude import LLMError, LLMResponseError
from pipeline.script_gen import ScriptOut
from quality import eval as qe
from quality.claude_code import ClaudeCodeLLM
from quality.generate import META_NAME, run_generate, scale_to_minutes

SCENE = {
    "section": "네트워크 개요",
    "title": "네트워크란 무엇일까요",
    "bullets": ["컴퓨터 연결", "데이터 전송", "프로토콜"],
    "source_text": "네트워크는 여러 컴퓨터를 연결해 데이터를 주고받게 하는 구조입니다. 통신하려면 프로토콜이 필요합니다.",
    "role": "body",
    "target_chars": 70,
}


def cli_out(result: str, *, is_error: bool = False, model: str = "claude-haiku-5-5") -> str:
    return json.dumps({
        "is_error": is_error, "result": result, "total_cost_usd": 0.001,
        "usage": {"input_tokens": 10, "cache_creation_input_tokens": 5, "output_tokens": 7, "output_tokens_details": {"thinking_tokens": 0}},
        "modelUsage": {"claude-haiku-4-5-20251001": {}, model: {}},  # CLI 는 보조 호출 모델을 먼저 적기도 한다
    })  # fmt: skip


class FakeRunner:
    def __init__(self, *outs: str, code: int = 0):
        self.outs, self.code, self.calls = list(outs), code, []

    def __call__(self, argv, stdin, env, cwd):
        self.calls.append({"argv": argv, "stdin": stdin, "env": env, "cwd": cwd})
        return self.code, self.outs.pop(0) if len(self.outs) > 1 else self.outs[0]


# --- ClaudeCodeLLM -------------------------------------------------------------
def test_cli_call_uses_full_model_id_and_no_api_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    run = FakeRunner(cli_out('```json\n{"script": "안녕"}\n```', model="claude-sonnet-5-5"))
    llm = ClaudeCodeLLM("sonnet", runner=run)
    assert llm.generate_json("SYS", "USER", ScriptOut).script == "안녕"
    c = run.calls[0]
    assert c["argv"][c["argv"].index("--model") + 1] == "claude-sonnet-5-5"
    assert c["argv"][c["argv"].index("--effort") + 1] == "low"  # thinking 끔 (MAX_THINKING_TOKENS 만으로는 안 꺼짐)
    assert c["argv"][c["argv"].index("--system-prompt") + 1] == "SYS" and c["stdin"] == "USER"
    assert c["argv"][c["argv"].index("--tools") + 1] == "" and "--strict-mcp-config" in c["argv"]
    assert "ANTHROPIC_API_KEY" not in c["env"] and c["env"]["MAX_THINKING_TOKENS"] == "0"
    rec = llm.records()[0]
    assert rec["ok"] and rec["resolved_model"] == "claude-sonnet-5-5" and rec["aux_models"] == ["claude-haiku-4-5-20251001"]
    assert rec["input_tokens"] == 15 and rec["output_tokens"] == 7 and rec["thinking_tokens"] == 0


def test_cli_records_other_model_when_requested_one_did_not_answer():
    llm = ClaudeCodeLLM("sonnet", runner=FakeRunner(cli_out('{"script": "안녕"}')))
    llm.generate_json("s", "u", ScriptOut)
    assert llm.records()[0]["resolved_model"] == "claude-haiku-4-5-20251001, claude-haiku-5-5"


def test_cli_default_model_is_haiku_and_opus_alias_is_full_id():
    assert ClaudeCodeLLM().model_id == "claude-haiku-5-5"
    assert ClaudeCodeLLM("opus").model_id == "claude-opus-5-5"


def test_cli_error_and_bad_json_are_llm_errors():
    with pytest.raises(LLMError):
        ClaudeCodeLLM(runner=FakeRunner(cli_out("API Error: 400", is_error=True))).generate_json("s", "u", ScriptOut)
    llm = ClaudeCodeLLM(runner=FakeRunner(cli_out("대본입니다")))
    with pytest.raises(LLMResponseError):
        llm.generate_json("s", "u", ScriptOut)
    assert llm.records()[0]["error"] == "LLMResponseError" and not llm.records()[0]["ok"]


# --- 코드 검사 -----------------------------------------------------------------
def test_marker_space():
    assert [v["marker"] for v in qe.marker_space("통하려면{{e3}}프로토콜이 필요해요.")] == ["e3"]
    assert qe.marker_space('{{e1}}처음과 "{{e2}}따옴표" 그리고 {{e3}}공백.') == []


def test_marker_word():
    sc = {**SCENE, "bullets": ["물리 계층"]}
    assert qe.marker_word("먼저 {{e1}}물리 계층부터 볼게요.", sc) == []
    assert [v["marker"] for v in qe.marker_word("먼저 {{e1}}이것부터 차근차근 볼게요 정말로.", sc)] == ["e1"]
    img = {**sc, "image": {"path": "media/x.png"}}  # e1 은 그림이라 보지 않고, e2 가 첫 키워드
    assert qe.marker_word("{{e1}}이 그림을 보면 {{e2}}물리 계층이 있어요.", img) == []


def test_ungrounded_and_coverage():
    assert qe.ungrounded("2024년에 TCP 프로토콜이 나왔어요.", SCENE) == ["2024년", "TCP"]
    cov = qe.source_coverage("데이터를 주고받아요.", {**SCENE, "source_text": "OSI 는 7계층입니다."})
    assert cov["total"] == 2 and cov["found"] == 0 and sorted(cov["missing"]) == ["7", "OSI"]  # "계"는 단위 목록에 없어 숫자만


def test_listen_unfriendly():
    kinds = [v["kind"] for v in qe.listen_unfriendly("설정을 확인됨. 값(기본)은 A/B 예요.")]
    assert kinds == ["개조식 종결", "괄호", "괄호", "기호"]


def test_grade_rules():
    clean = {"hard": [], "C1": [], "C2": [], "C3": [], "C5": [], "C6": []}
    assert qe.grade(clean, None) == ("A", [])
    assert qe.grade({**clean, "hard": [{"kind": "marker_order"}]}, None)[0] == "C"
    assert qe.grade({**clean, "C1": [{}]}, None)[0] == "B"
    assert qe.grade({**clean, "C3": ["2024"]}, None)[0] == "C"
    judged = {"items": {j: {"verdict": "pass"} for j in qe.JUDGE_ITEMS}}
    judged["items"]["J1"] = {"verdict": "fail"}
    assert qe.grade(clean, judged) == ("C", ["J1 근거 없는 내용"])


def test_keyword_reflection_and_page_refs():
    kw = qe.keyword_reflection("컴퓨터를 연결하고 데이터를 보내요.", SCENE)
    assert kw["total"] == 3 and kw["found"] == 2 and kw["missing"] == ["프로토콜"]
    assert qe.page_refs("다음 슬라이드에서 3쪽 내용을 볼게요.", SCENE) == ["슬라이드", "3쪽"]
    assert qe.page_refs("웹 페이지를 열어요.", {**SCENE, "source_text": "웹 페이지 구조"}) == []  # 원문에 있는 말은 제외


def test_scale_to_minutes_keeps_ratio():
    out = scale_to_minutes({"scenes": [{"target_chars": 100}, {"target_chars": 300}]}, 1)
    assert [sc["target_chars"] for sc in out["scenes"]] == [111, 333]  # 60초 / 0.135 = 444자


def test_skipped_slides_and_scripts_txt():
    run = {"plan": {"slides": [{"index": 1, "action": "converted", "scene_indexes": [0, 1]},
                               {"index": 2, "action": "skipped", "reason": "table_slide"},
                               {"index": 3, "action": "skipped", "reason": "greeting_only"}]},
           "slides": [{"index": 2, "elements": [{"type": "table", "rows": [["파트", "담당"]]}]}]}  # fmt: skip
    skips = qe.skipped_slides(run)
    assert [(x["slide"], x["ok"]) for x in skips] == [(2, False), (3, True)] and skips[0]["text"] == "파트 · 담당"
    assert qe.scene_slides(run["plan"]) == {0: 1, 1: 1}
    scenes = [{"scene_index": i, "slide": 1, "title": "t", "grade": "A", "script": "{{e1}}첫 문장이에요. 둘째 문장이에요."} for i in (0, 1)]
    txt = qe.render_scripts({"model": "m", "minutes": None, "summary": {}, "scenes": scenes, "skipped_slides": skips})
    assert txt.split("\n")[2:6] == ["[슬라이드 1 (1/2)] t — 등급 A", "첫 문장이에요.", "둘째 문장이에요.", ""]
    assert "[슬라이드 2] (대본 없음: 표 슬라이드" in txt


# --- 독립 에이전트 ---------------------------------------------------------------
def judge_json(fail: dict[str, str] | None = None) -> str:
    fail = fail or {}
    return json.dumps({"items": [
        {"id": j, "verdict": "fail" if j in fail else "pass", "quote": fail.get(j, ""), "reason": "r"} for j in qe.JUDGE_ITEMS
    ]})  # fmt: skip


def test_judge_sees_only_source_and_clean_script():
    run = FakeRunner(cli_out(judge_json()))
    qe.judge_scene(ClaudeCodeLLM(runner=run), SCENE, "깨끗한 대본입니다.")
    stdin = run.calls[0]["stdin"]
    assert "깨끗한 대본입니다." in stdin and SCENE["source_text"] in stdin and "{{" not in stdin


def test_judge_quote_is_verified_against_script_or_source():
    run = FakeRunner(cli_out(judge_json({"J1": "대본 속 문장", "J3": "프로토콜이 필요합니다", "J4": "없는 인용"})))
    items = qe.judge_scene(ClaudeCodeLLM(runner=run), SCENE, "여기 대본 속 문장이 있어요.")["items"]
    assert items["J1"]["quote_verified"] is True  # 대본에서 찾음
    assert items["J3"]["quote_verified"] is True  # J3 은 원문에서 찾음
    assert items["J4"]["quote_verified"] is False and items["J2"]["quote_verified"] is None


def deck_json(fail: dict[str, str] | None = None) -> str:
    fail = fail or {}
    return json.dumps({"items": [
        {"id": g, "verdict": "fail" if g in fail else "pass", "quote": fail.get(g, ""), "reason": "r"} for g in qe.DECK_ITEMS
    ]})  # fmt: skip


def test_judge_deck_sees_all_scenes_and_verifies_quote():
    scenes = [{"scene_index": i, "slide": i + 1, "role": "body", "section": "S", "title": f"T{i}", "script": f"{{{{e1}}}}씬 {i} 대본이에요."} for i in (0, 1)]
    run = FakeRunner(cli_out(deck_json({"G4": "씬 1 대본", "G3": "없는 말"})))
    out = qe.judge_deck(ClaudeCodeLLM(runner=run), scenes)
    stdin = run.calls[0]["stdin"]
    assert "씬 0 · 슬라이드 1" in stdin and "씬 1 대본이에요." in stdin and "{{" not in stdin
    assert out["items"]["G4"]["quote_verified"] is True and out["items"]["G3"]["quote_verified"] is False


def test_judge_retries_once_on_missing_items_then_errors():
    bad = cli_out(json.dumps({"items": [{"id": "J1", "verdict": "pass"}]}))
    run = FakeRunner(bad)
    out = qe.judge_scene(ClaudeCodeLLM(runner=run), SCENE, "대본.")
    assert len(run.calls) == 2 and "형식 오류" in out["error"]
    assert "직전 응답이 형식에 맞지 않았습니다" in run.calls[1]["stdin"]


# --- generate -> eval ----------------------------------------------------------
def test_generate_then_eval_writes_meta_and_report(tmp_path):
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps({"scenes": [SCENE]}, ensure_ascii=False), encoding="utf-8")
    good = template_script(validate_slides({"scenes": [SCENE]})[0])
    gen = ClaudeCodeLLM(runner=FakeRunner(cli_out(json.dumps({"script": good}, ensure_ascii=False))))
    meta = run_generate(inp, tmp_path / "out", llm=gen, cli_version="test", say=lambda _: None)
    assert meta["status"] == "ok" and meta["model_id"] == "claude-haiku-5-5"
    assert [(c["scene_index"], c["attempt"]) for c in meta["calls"]] == [(0, 1)]
    saved = json.loads((tmp_path / "out" / META_NAME).read_text())
    assert saved["source_input"] == str(inp) and saved["input"] == str(tmp_path / "out" / "scenes_input.json")

    judge = ClaudeCodeLLM(runner=FakeRunner(cli_out(judge_json({"J6": good[:6]}))))
    report = qe.run_eval(tmp_path / "out", judge, say=lambda _: None)
    s = report["summary"]
    assert s["llm_calls"] == 1 and s["first_try"] == 1 and s["judge"]["J6"] == 0 and s["grades"] == {"A": 0, "B": 1, "C": 0}
    md = (tmp_path / "out" / "eval.md").read_text(encoding="utf-8")
    for heading in ("## 용어", "## 1. 결론", "## 2. 한눈에 보기", "## 3. 진행 과정", "## 4. 채점 규칙", "## 5. 씬별 상세", "## 6. 강의 전체 검사",
                    "## 7. 이 평가의 한계", "## 8. 다시 돌리는 방법"):
        assert heading in md
    assert "총 생성 시간" in md and "claude-haiku-5-5" in md and "종합 판정" in md
    assert (tmp_path / "out" / "scripts.txt").read_text(encoding="utf-8").startswith("# 대본 전문")


def test_generate_keeps_going_after_failed_scene(tmp_path):
    """script_gen 은 한 씬이 실패하면 전체를 버리지만, generate 는 씬별로 돌려 나머지를 만들고 실패 씬은 마지막 응답으로 평가한다."""
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps({"scenes": [SCENE, SCENE]}, ensure_ascii=False), encoding="utf-8")
    good = template_script(validate_slides({"scenes": [SCENE]})[0])
    bad, ok = cli_out('{"script": "짧아요."}'), cli_out(json.dumps({"script": good}, ensure_ascii=False))
    meta = run_generate(inp, tmp_path / "out", llm=ClaudeCodeLLM(runner=FakeRunner(bad, bad, ok)), say=lambda _: None)
    assert meta["status"] == "partial" and meta["failed_scenes"] == [0]
    assert [(c["scene_index"], c["attempt"]) for c in meta["calls"]] == [(0, 1), (0, 2), (1, 1)]
    scenes = json.loads((tmp_path / "out" / "scenes.json").read_text())["scenes"]
    assert scenes[0]["failed"] and scenes[0]["script"] == "짧아요." and scenes[1]["script"] == good
    report = qe.run_eval(tmp_path / "out", None, say=lambda _: None)
    assert [sc["grade"] for sc in report["scenes"]][0] == "C"
    assert "생성 검사를 끝내 통과하지 못한 씬: 씬 0" in (tmp_path / "out" / "eval.md").read_text()


def test_length_only_violation_is_minor():
    clean = {"hard": [{"kind": "length_out_of_range"}], "C1": [], "C2": [], "C3": [], "C5": [], "C6": []}
    assert qe.grade(clean, None) == ("B", ["H 분량·문장 길이 경고"])
    assert qe.grade({**clean, "hard": [{"kind": "marker_order"}]}, None)[0] == "C"


def test_eval_without_meta_needs_input(tmp_path):
    (tmp_path / "scenes.json").write_text('{"scenes": []}')
    with pytest.raises(qe.EvalInputError):
        qe.load_run(tmp_path)

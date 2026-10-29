"""대본 말투·순서 표현·장면 연결 (script.md 규칙 1, rules:order, rules:flow, context:*) 과 평가 도구 C10~C12. 실제 호출 없음."""

import json

import pytest

from core.config import REPO_ROOT
from pipeline import script_gen as sg
from quality import eval as qe
from quality.claude_code import ClaudeCodeLLM
from quality.generate import run_generate

ORDER_RULE = '"먼저", "이어서", "마지막으로"로만 말하고'
FLOW_RULE = "앞뒤 장면 제목을 참고해"


def make(title, role="body", section="S", **kw):
    return {"section": section, "title": title, "bullets": ["하나", "둘", "셋"], "source_text": "원문 설명입니다.",
            "role": role, "target_chars": 70, **kw}  # fmt: skip


DECK = [make("도입", "intro"), make("가운데", section="T"), make("끝", "outro")]


class FakeLLM:
    """프롬프트를 기록하고 늘 같은 대본을 돌려준다. max_input_chars 를 주면 그 값을 상한으로 쓴다."""

    def __init__(self, script, max_input_chars=None):
        self.script, self.calls = script, []
        if max_input_chars:
            self.max_input_chars = max_input_chars

    def generate_json(self, system, user, schema, images=None):
        self.calls.append((system, user))
        return schema(script=self.script)


GOOD = "{{e1}}랜선부터 볼게요. 이어서 {{e2}}공유기를 볼게요. 마지막은 {{e3}}규칙이에요. 천천히 하나씩 짚어 볼게요. 여기까지 잘 따라오셨어요."


def run(tmp_path, scenes, llm):
    p = tmp_path / "in.json"
    p.write_text(json.dumps({"scenes": scenes}, ensure_ascii=False), encoding="utf-8")
    return sg.run_script_gen(p, tmp_path / "out", llm=llm, model_label="fake", say=lambda _: None)


# ---- 말투·순서 규칙 (모든 씬) --------------------------------------------------


@pytest.mark.parametrize(("role", "tone", "not_tone"), [("intro", "합니다체", "해요체"), ("body", "해요체", "합니다체"), ("outro", "합니다체", "해요체")])
def test_tone_rule_follows_role_without_casual_endings(role, tone, not_tone):
    """말투 C1안: 도입·마무리는 합니다체, 본론은 해요체, 한 씬 안에서는 섞지 않는다."""
    system, _ = sg.build_prompts(sg.validate_slides({"scenes": [make("제목", role)]})[0])
    assert "구어체로 씁니다" in system and "역할별 말투를 씬 안에서 섞지 않고" in system
    assert '"~거든요", "~죠?", "~네요"는 쓰지 않습니다' in system
    role_text = system.split("## 이 씬의 역할")[1]
    assert tone in role_text and not_tone not in role_text
    assert '("~이에요", "~거든요", "~해요")' not in system  # 예전 규칙은 "~거든요"를 권했다
    if role == "outro":
        assert "다음 강의에서 이어서 뵙겠습니다" in system and "이어서 만나요" not in system


@pytest.mark.parametrize(
    "scene",
    [make("제목"), {**make("제목"), "bullets": [], "template": "section_title"},
     {**make("제목"), "template": "definition", "bullets": ["용어", "정의"]},
     {"section": "S", "title": "제목", "template": "explain_lines", "bullets": ["문장 하나", "문장 둘"], "role": "body", "target_chars": 120},
     {**make("제목", "intro"), "guide": "preview"}],
)  # fmt: skip
def test_order_rule_in_every_prompt_kind(scene):
    system, _ = sg.build_prompts(sg.validate_slides({"scenes": [scene]})[0])
    assert ORDER_RULE in system and "8. 순서는" in system


# ---- 앞뒤 장면 ----------------------------------------------------------------


def test_neighbor_context_stops_at_lecture_boundaries():
    scenes = sg.validate_slides({"scenes": [*DECK, make("다음 강의", "intro"), make("다음 끝", "outro")]})
    ctx = [sg.neighbor_context(scenes, i) for i in range(len(scenes))]
    assert ctx[0] == {"prev_title": None, "prev_section": None, "next_title": "가운데", "next_section": "T"}
    assert ctx[1]["prev_title"] == "도입" and ctx[1]["next_title"] == "끝"
    assert ctx[2]["next_title"] is None  # 마무리 뒤는 다음 강의
    assert ctx[3]["prev_title"] is None  # 도입 앞은 이전 강의
    assert ctx[4] == {"prev_title": "다음 강의", "prev_section": "S", "next_title": None, "next_section": None}


def test_run_fills_neighbors_into_prompt_but_not_into_outputs(tmp_path):
    llm = FakeLLM(GOOD)
    result = run(tmp_path, DECK, llm)
    (s0, u0), (s1, u1), (s2, u2) = llm.calls
    assert FLOW_RULE in s0 and FLOW_RULE in s1 and FLOW_RULE in s2
    assert "앞 장면: (없음: 강의 첫 장면)\n다음 장면: 가운데 (섹션: T)" in u0
    assert "앞 장면: 도입 (섹션: S)\n다음 장면: 끝 (섹션: S)" in u1
    assert "앞 장면: 가운데 (섹션: T)\n다음 장면: (없음: 강의 마지막 장면)" in u2
    assert u1.rstrip().endswith("위 규칙대로 이 씬의 대본을 JSON으로 출력하세요.")  # 출력 지시는 맨 끝 그대로
    out = (tmp_path / "out" / "scenes.json").read_text(encoding="utf-8")
    assert "context" not in out and "가운데" in out  # 앞뒤 장면은 프롬프트에만
    assert all("context_dropped" not in s for s in result["scenes"])


def test_single_scene_prompt_has_no_neighbors():
    system, user = sg.build_prompts(sg.validate_slides({"scenes": [make("제목")]})[0])
    assert FLOW_RULE not in system and "앞 장면" not in user


def test_section_shown_only_when_it_changes_and_same_title_is_marked():
    scenes = sg.validate_slides({"scenes": [make("A", "intro", section="A"), make("A", section="A"), make("B", section="B2")]})
    for i, sc in enumerate(scenes):
        sc["context"] = sg.neighbor_context(scenes, i)
    _, first = sg.build_prompts(scenes[0])
    _, mid = sg.build_prompts(scenes[1])
    assert "다음 장면: A (같은 제목, 이어지는 장면)" in first
    assert "앞 장면: A (같은 제목, 이어지는 장면)" in mid and "다음 장면: B (섹션: B2)" in mid
    assert "(섹션: A)" not in first + mid  # 섹션 이름이 제목과 같으면 생략


def test_explicit_context_wins_and_bad_context_is_rejected(tmp_path):
    llm = FakeLLM(GOOD)
    run(tmp_path, [make("혼자", context={"prev_title": "주어진 앞", "next_title": None})], llm)
    assert "앞 장면: 주어진 앞\n다음 장면: (없음: 강의 마지막 장면)" in llm.calls[0][1]
    for bad in ("문자열", {"prev": "x"}, {"prev_title": ""}, {"prev_title": 3}):
        with pytest.raises(sg.ScriptInputError, match="context"):
            sg.validate_slides({"scenes": [make("x", context=bad)]})


def test_neighbors_dropped_when_prompt_exceeds_input_limit(tmp_path):
    # 앞뒤 장면을 빼면 어느 씬이든 들어가고, 넣으면 가운데 씬은 넘는 상한
    limit = max(sum(map(len, sg.build_prompts(sc))) for sc in sg.validate_slides({"scenes": DECK})) + 5
    llm = FakeLLM(GOOD, max_input_chars=limit)
    result = run(tmp_path, DECK, llm)
    assert all(sum(map(len, c)) <= limit for c in llm.calls)
    assert "앞 장면" not in llm.calls[1][1] and FLOW_RULE not in llm.calls[1][0]
    assert result["scenes"][1]["context_dropped"] is True


def test_quality_generate_keeps_neighbors_when_running_scene_by_scene(tmp_path):
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps({"scenes": DECK}, ensure_ascii=False), encoding="utf-8")
    seen = []

    def runner(argv, stdin, env, cwd):
        seen.append(stdin)
        return 0, json.dumps({"is_error": False, "result": json.dumps({"script": GOOD}, ensure_ascii=False), "usage": {},
                              "modelUsage": {"claude-haiku-5-5": {}}})  # fmt: skip

    run_generate(inp, tmp_path / "gen", llm=ClaudeCodeLLM(runner=runner), minutes=None, say=lambda _: None)
    assert "앞 장면: 도입 (섹션: S)\n다음 장면: 끝 (섹션: S)" in seen[1]


# ---- 평가 도구 C10~C13 --------------------------------------------------------


def test_c10_counts_endings_casual_and_mixed():
    t = qe.speech_style("이건 중요해요. 그래서 꼭 필요하거든요. 이 방식은 안전합니다. 무엇일까요? 표로 정리")
    assert (t["haeyo"], t["hapnida"], t["question"], t["other"]) == (2, 1, 1, 1)
    assert [c["sentence"] for c in t["casual"]] == [2] and t["mixed"] is True
    assert qe.speech_style("안전해요. 편리해요.")["mixed"] is False


def test_c10_question_is_not_counted_as_haeyo():
    """합니다체 도입의 질문("있으신가요?")이 해요체로 세어져 섞임으로 잡히던 오탐 (tone_B, tone_C1 씬 0)."""
    t = qe.speech_style("긴장을 느껴 보신 적이 있으신가요? 오늘은 중간 보고를 살펴보겠습니다. 팀원은 여덟 명입니다.")
    assert (t["haeyo"], t["hapnida"], t["question"]) == (0, 2, 1) and t["mixed"] is False
    casual = qe.speech_style("이건 쉽죠? 꼭 기억해요.")
    assert casual["question"] == 1 and len(casual["casual"]) == 1  # 맞장구 "~죠?"는 질문이어도 따로 센다


@pytest.mark.parametrize(
    ("role", "clean", "wrong"),
    [("intro", "관심 있으신가요? 오늘은 이것을 살펴보겠습니다. 먼저 구조를 봐요.", 1),
     ("body", "구조를 봐요. 이어서 흐름을 살펴보겠습니다.", 1),
     ("outro", "정리하겠습니다. 다음 강의에서 뵙겠습니다.", 0),
     ("body", "이게 무엇일까요? 하나씩 볼게요.", 0)],
)  # fmt: skip
def test_c13_role_tone(role, clean, wrong):
    r = qe.role_tone(qe.speech_style(clean), role)
    assert r["wrong"] == wrong and r["expected"] == qe.ROLE_TONE[role]


def test_c13_in_scene_checks_and_grade():
    scene = {"section": "S", "title": "T", "bullets": [], "source_text": "", "role": "outro", "target_chars": 30, "template": "section_title"}
    code = qe.scene_code_checks(scene, "오늘 내용을 정리해요. 다음 강의에서 만나요.")
    assert code["C13"] == {"expected": "hapnida", "wrong": 2}
    assert any(r.startswith("C13 역할별 말투 합니다체가 아닌 문장 2개") for r in qe.grade(code, None)[1])


def test_c11_ordinals_skip_counts_and_source_words():
    scene = {"section": "S", "title": "T", "bullets": [], "source_text": "포트 7700번을 엽니다."}
    clean = "첫째로 볼게요. 두 번째는 이거예요. 2번 항목이에요. 한 번 더 볼게요. 7700번 포트예요. 먼저 이어서 마지막으로."
    assert qe.ordinal_words(clean, scene) == ["첫째", "두 번째", "2번"]


def test_c12_finds_missing_space_after_sentence_end_only_in_korean():
    found = qe.no_space_after_end("있어요.다음으로 볼게요. 0.5초와 Node.js는 괜찮아요.")
    assert len(found) == 1 and "있어요.다음" in found[0]


def test_c12_zero_on_mock_scripts_and_c11_zero_on_title_bullets_mock():
    for name in ("slides_example", "templates_example", "explainer_example"):
        for sc in sg.validate_slides(json.loads((REPO_ROOT / "samples" / f"{name}.json").read_text(encoding="utf-8"))):
            clean = sg.parse_markers(sg.template_script(sc)).clean_text
            assert qe.no_space_after_end(clean) == [], name
            # checklist·설명형 mock 은 "첫 번째 항목"처럼 말한다 (mock 한정, golden 고정이라 바꾸지 않음)
            if sc["template"] in ("title_bullets", "section_title"):
                assert qe.ordinal_words(clean, sc) == [], name


def test_grade_counts_tone_order_and_spacing_as_minor():
    base = {"hard": [], "C3": [], "C10": {"haeyo": 2, "hapnida": 0, "question": 0, "other": 0, "casual": [], "mixed": False},
            "C13": {"expected": "haeyo", "wrong": 0}}  # fmt: skip
    assert qe.grade(base, None) == ("A", [])
    assert qe.grade({**base, "C11": ["첫째"]}, None)[0] == "B"
    assert qe.grade({**base, "C12": ["요.다"]}, None)[0] == "B"
    mixed = {**base, "C10": {**base["C10"], "hapnida": 1, "mixed": True}}
    assert "섞임" in " ".join(qe.grade(mixed, None)[1])


# ---- 채점 기준 J1 예외 (judge.md), --minutes 기본값 ------------------------------


def test_judge_j1_has_exactly_two_narrow_exceptions():
    system, _ = qe.judge_prompts({"role": "outro", "section": "S", "title": "T", "bullets": [], "source_text": "원문"}, "대본")
    assert "원문에 없어도 괜찮은 예외는 두 가지뿐입니다" in system
    assert '(1) 씬 역할이 쓰게 한 인사와 마무리 예고 문장("다음 강의에서 이어서 뵙겠습니다" 등)' in system
    assert '(2) "그림: 있음"인 씬에서 그림을 가리키는 말("이 그림은", "이 그림을 보면" 등)' in system
    # 예외 밖은 그대로 J1: 평가·효과·인과, 예외 문장에 섞인 지어낸 내용
    assert "이 두 가지 밖에서 원문에 없는 평가, 효과, 원인과 결과는 지금처럼 fail입니다" in system
    assert "예외 문장에 원문에 없는 내용이 섞여 있으면 그 부분은 fail입니다" in system
    assert "(3)" not in system.split("J2 뜻 바뀜")[0]


def test_judge_input_says_whether_scene_has_picture():
    base = {"role": "body", "section": "S", "title": "T", "bullets": ["캡션"], "source_text": "원문"}
    _, with_image = qe.judge_prompts({**base, "image": {"path": "media/a.png"}}, "이 그림은 흐름이에요.")
    _, without = qe.judge_prompts(base, "흐름이에요.")
    assert "그림: 있음" in with_image and "그림: 없음" in without


def test_j1_fail_is_still_critical_grade():
    code = {"hard": [], "C3": [], "C10": {"haeyo": 1, "hapnida": 0, "question": 0, "other": 0, "casual": [], "mixed": False},
            "C13": {"expected": "haeyo", "wrong": 0}}  # fmt: skip
    judged = {"items": {jid: {"verdict": "fail" if jid == "J1" else "pass"} for jid in qe.JUDGE_ITEMS}}
    assert qe.grade(code, judged) == ("C", ["J1 근거 없는 내용"])


def test_generate_cli_minutes_default_is_pipeline_targets(monkeypatch, tmp_path):
    """--minutes 기본값 0: 파이프라인 씬별 목표 그대로 (예전 기본 10분은 중간보고 발표 시간에 맞춘 시험값)."""
    from quality import generate as qg

    seen = {}

    def fake_run(input_path, out_dir, **kw):
        seen.update(kw)
        return {"status": "ok"}

    monkeypatch.setattr(qg, "run_generate", fake_run)
    monkeypatch.setattr(qg, "_cli_version", lambda: None)
    assert qg.DEFAULT_MINUTES == 0
    assert qg.main([str(tmp_path / "in.json"), "--out", str(tmp_path / "o"), "--no-eval"]) == 0
    assert not seen["minutes"]

"""pipeline.outline_to_scenes: 승인된 목차만 받기, mock 장면 구성(결정적), 근거 글, real 응답 정리·검증·재요청·대신 쓰기. 실제 API 호출 없음."""

import json
from pathlib import Path

import pytest

from core.config import REPO_ROOT, Settings
from pipeline import outline_to_scenes as ots
from pipeline import script_gen
from pipeline.outline import content_sha256, load_sources
from pipeline.outline_md import OutlineNotApproved
from pipeline.outline_to_scenes import (
    SOURCE_TEXT_MAX_CHARS,
    ScenesAborted,
    ScenesGenError,
    ScenesInputError,
    ScenesLimitError,
    build_prompts,
    cap_source,
    check_scene,
    load_context,
    make_scenes,
    make_scenes_llm,
    run_outline_to_scenes,
)
from pipeline.sources import write_sources
from providers.llm.claude import LLMResponseError

SAMPLES = REPO_ROOT / "samples" / "sources"
L16 = "sd9c7d9aa:l16:1"  # 2.1 비밀번호 만들기 (12자)
L20 = "sd9c7d9aa:l20:1"  # 2.2 90일, 모래톡, 모래금고
L26 = "sd9c7d9aa:l26:1"  # 2.3 5번 틀리면 30분 잠김
L32 = "sd9c7d9aa:l32:1"  # 3.1 노란 스티커 USB
L40 = "sd9c7d9aa:l40:1"  # 3.2 MS-GUEST
L50 = "sd9c7d9aa:l50:1"  # 4. 보안 출력, 파쇄함 B
L72 = "sd9c7d9aa:l72:1"  # 6. 30분, 7700

SECTIONS = [
    ("계정과 비밀번호", [
        ("비밀번호는 12자 이상으로 만들고 세 종류 이상의 문자를 섞는다", [L16]),
        ("비밀번호는 90일마다 바꾸고 모래톡으로 보내지 않는다", [L20]),
        ("비밀번호를 5번 연속 틀리면 30분 동안 계정이 잠긴다", [L26]),
    ]),
    ("기기와 문서", [
        ("외부 USB는 보안팀의 노란 스티커가 붙은 것만 회사 PC에 꽂는다", [L32]),
        ("방문객 기기는 3층 게스트망 MS-GUEST에만 연결한다", [L40]),
        ("퇴근할 때 출력물은 파란 뚜껑의 파쇄함 B에 넣는다", [L50]),
        ("정보 유출이 의심되면 30분 안에 내선 7700으로 신고한다", [L72]),
    ]),
]  # fmt: skip


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("실제 네트워크 호출 시도")

    monkeypatch.setattr("providers.llm.claude._urllib_post", boom)


@pytest.fixture(scope="module")
def sources_path(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("src")
    return write_sources([SAMPLES / "security_rules.md", SAMPLES / "security_rules_cp949.txt"], out)


def make_outline(sources_path: Path | None, *, approve: bool = True, sections=SECTIONS) -> dict:
    secs = []
    for si, (title, pts) in enumerate(sections, 1):
        secs.append({"id": f"S{si}", "title": title, "points": [
            {"id": f"S{si}.P{pi}", "text": t, "sources": list(ids) if sources_path else []} for pi, (t, ids) in enumerate(pts, 1)]})
    o = {"version": 1, "topic": "모래시계소프트 정보 보안 수칙", "title": "모래시계소프트 보안 기본", "audience": "신입 사원",
         "minutes": 4, "grounding": "sources" if sources_path else "ai_knowledge",
         "sources_ref": {"file": "sources.json", "sha256": load_sources(sources_path).sha256} if sources_path else None,
         "budget": {}, "objectives": ["비밀번호 규칙을 말할 수 있다", "기기와 문서 규칙을 말할 수 있다"], "sections": secs,
         "warnings": [], "review": {"status": "draft", "content_sha256": None, "by": None},
         "llm": {"mode": "mock", "model": "mock", "calls": 0}}  # fmt: skip
    if approve:
        o["review"] = {"status": "approved", "content_sha256": content_sha256(o), "by": "테스트"}
    return o


def write_outline(tmp_path: Path, outline: dict, name: str = "outline.json") -> Path:
    p = tmp_path / name
    p.write_text(json.dumps(outline, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


@pytest.fixture
def outline_path(tmp_path, sources_path) -> Path:
    return write_outline(tmp_path, make_outline(sources_path))


def run(tmp_path, outline_path, sources_path, **kw):
    kw.setdefault("say", lambda s: None)
    return run_outline_to_scenes(outline_path=outline_path, out_dir=tmp_path / "out", sources_path=sources_path, **kw)


def read_out(tmp_path) -> tuple[list[dict], dict]:
    scenes = json.loads((tmp_path / "out" / "scenes_input.json").read_text(encoding="utf-8"))["scenes"]
    plan = json.loads((tmp_path / "out" / "plan.json").read_text(encoding="utf-8"))
    return scenes, plan


class FakeLLM:
    """응답(dict 또는 예외)을 차례로 돌려준다."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls: list[tuple[str, str]] = []

    def generate_json(self, system, prompt, schema, images=None):
        self.calls.append((system, prompt))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return schema.model_validate(r)


def S(role, points, template, title, bullets, **extra) -> dict:
    return {"role": role, "points": points, "template": template, "title": title, "bullets": bullets, **extra}


def good_response() -> dict:
    """모든 핵심 내용을 담은 맞는 응답. S2.P1~P2 는 한 장면(표 대신 lines)으로 묶었다.

    바로 이웃한 장면의 템플릿이 같은 곳이 없다 (fanout, flow, contrast, callout, lines, callout, flow, lines).
    같으면 이웃 반복 재요청(outline_to_scenes.mark_adjacent)이 생겨 호출 수가 달라진다.
    배분 상한도 지킨다 (8장면: 어느 템플릿이든 3개 이하, explain_lines 2개 이하). 넘으면 배분 재요청(mark_overuse)이 생긴다.
    """
    return {"scenes": [
        S("intro", [], "explain_fanout", "모래시계소프트 보안 기본", ["계정과 비밀번호", "기기와 문서"], hub="보안 수칙", icons=["key-round", None]),
        S("body", ["S1.P1"], "explain_flow", "비밀번호 만들기", ["12자 이상", "세 종류 이상"], icons=[None, None]),
        S("body", ["S1.P2"], "explain_contrast", "비밀번호 바꾸기", ["모래톡으로 보낸다", "90일마다 바꾼다"]),
        S("body", ["S1.P3"], "explain_callout", "계정 잠김", ["5번 연속 틀리면 30분 동안 잠겨요"], badge="주의", tone="warn", marks=["30분"]),
        S("body", ["S2.P1", "S2.P2"], "explain_lines", "외부 기기 연결", ["USB는 노란 스티커가 붙은 것만", "방문객 기기는 MS-GUEST에만"],
          icons=["usb", "wifi"], marks=["노란 스티커", "MS-GUEST"]),
        S("body", ["S2.P3"], "explain_callout", "퇴근할 때 출력물", ["파란 뚜껑의 파쇄함 B에 넣어요"], badge="중요", tone="info", marks=["파쇄함 B"]),
        S("body", ["S2.P4"], "explain_flow", "유출 신고", ["유출이 의심되면", "30분 안에 내선 7700으로"]),
        S("outro", [], "explain_lines", "오늘의 정리", ["비밀번호 규칙을 말할 수 있다", "기기와 문서 규칙을 말할 수 있다"]),
    ]}  # fmt: skip


def real(tmp_path, outline_path, sources_path, llm, **kw):
    return run(tmp_path, outline_path, sources_path, llm=llm, model_label="claude-haiku-5-5", yes=True, **kw)


# ---------------------------------------------------------------- 입구: 승인된 목차만


def test_rejects_draft_outline(tmp_path, sources_path):
    p = write_outline(tmp_path, make_outline(sources_path, approve=False))
    with pytest.raises(OutlineNotApproved):
        run(tmp_path, p, sources_path)
    assert not (tmp_path / "out").exists()


def test_rejects_outline_changed_after_approval(tmp_path, sources_path):
    o = make_outline(sources_path)
    o["sections"][0]["points"][0]["text"] = "비밀번호는 8자 이상"
    with pytest.raises(OutlineNotApproved, match="바뀌었습니다"):
        run(tmp_path, write_outline(tmp_path, o), sources_path)


def test_rejects_different_sources(tmp_path, sources_path):
    other = write_sources([SAMPLES / "security_rules.md"], tmp_path / "other")
    with pytest.raises(OutlineNotApproved, match="sources.json"):
        run(tmp_path, write_outline(tmp_path, make_outline(sources_path)), other)


def test_grounded_outline_needs_sources(tmp_path, outline_path):
    with pytest.raises(ScenesInputError, match="--sources"):
        run(tmp_path, outline_path, None)


def test_ai_knowledge_outline_without_sources(tmp_path):
    p = write_outline(tmp_path, make_outline(None))
    run(tmp_path, p, None)
    scenes, plan = read_out(tmp_path)
    assert len(scenes) == 9 and all(sc["source_text"] == "" for sc in scenes if sc["role"] == "body")
    assert plan["sources_sha256"] is None


# ---------------------------------------------------------------- mock: 구성 규칙과 결정성


def test_mock_is_deterministic(tmp_path, outline_path, sources_path):
    run(tmp_path, outline_path, sources_path)
    first = [(tmp_path / "out" / n).read_bytes() for n in ("scenes_input.json", "plan.json")]
    run(tmp_path, outline_path, sources_path)
    assert [(tmp_path / "out" / n).read_bytes() for n in ("scenes_input.json", "plan.json")] == first


def test_mock_structure(tmp_path, outline_path, sources_path):
    plan = run(tmp_path, outline_path, sources_path)
    scenes, _ = read_out(tmp_path)
    assert [sc["role"] for sc in scenes] == ["intro"] + ["body"] * 7 + ["outro"]
    intro, outro = scenes[0], scenes[-1]
    assert intro["template"] == "explain_fanout" and intro["bullets"] == ["계정과 비밀번호", "기기와 문서"]
    assert intro["hub"] == "모래시계소프트 정보 보안 수칙" and intro["section"] == "계정과 비밀번호"
    assert outro["template"] == "explain_lines" and outro["bullets"] == ["비밀번호 규칙을 말할 수 있다", "기기와 문서 규칙을 말할 수 있다"]
    assert outro["section"] == "기기와 문서"
    assert [r["points"] for r in plan["scenes"][1:-1]] == [[f"S1.P{i}"] for i in (1, 2, 3)] + [[f"S2.P{i}"] for i in (1, 2, 3, 4)]
    assert all(sc["theme"] == "navy" for sc in scenes)
    assert not any(sc["template"] == "section_title" for sc in scenes)  # 섹션 구분 장면 없음 (B안)
    assert [sc["target_chars"] for sc in scenes] == [100] + [180] * 8  # 도입 100(섹션 2개)
    assert plan["llm"] == {"mode": "mock", "model": "mock", "calls": 0}


def test_mock_template_rules(tmp_path, outline_path, sources_path):
    plan = run(tmp_path, outline_path, sources_path)
    scenes, _ = read_out(tmp_path)
    body = scenes[1:-1]
    rows = plan["scenes"][1:-1]
    # 규칙으로 처음 고른 템플릿 (경고 낱말이면 callout, 아니면 lines). 바꾼 장면은 plan 행의 template_from 에 남는다
    assert [r.get("template_from", r["template"]) for r in rows] == ["explain_lines", "explain_callout", "explain_callout", "explain_lines",
                                                                    "explain_lines", "explain_lines", "explain_callout"]  # fmt: skip
    # 배분(balance_templates) 뒤: 이웃 반복 없음 (도입 fanout, 정리 lines 사이)
    assert [sc["template"] for sc in body] == ["explain_callout", "explain_lines", "explain_callout", "explain_lines",
                                               "explain_callout", "explain_lines", "explain_callout"]  # fmt: skip
    assert [w for w in plan["warnings"] if w["code"] == "template_adjacent"] == []
    warn = body[1]  # 경고 장면(callout 주의)을 lines 로 바꾸면 tone 은 tones 로 남는다
    assert warn["tones"] == ["warn"] and warn["marks"] == ["90일"] and "badge" not in warn and rows[1]["template_from"] == "explain_callout"
    assert body[0]["badge"] == "핵심" and body[0]["tone"] == "info" and "icons" not in body[0]  # 경고 문장이 아니면 핵심 (마지막 수단)
    assert body[0]["bullets"] == ["비밀번호는 12자 이상으로 만들고 세 종류 이상의 문자를 섞는다"]  # 승인된 글 그대로
    assert body[0]["title"] == "비밀번호" and body[3]["title"] == "외부 USB"
    assert body[2]["title"] == "계정과 비밀번호"  # 주제어가 없으면 섹션 제목
    assert body[4]["marks"] == ["3층"]
    assert body[5]["marks"] == [None]  # 한 글자 "B" 는 밑줄로 쓰지 않는다


def test_mock_output_is_valid_script_gen_input(tmp_path, outline_path, sources_path):
    run(tmp_path, outline_path, sources_path)
    data = json.loads((tmp_path / "out" / "scenes_input.json").read_text(encoding="utf-8"))
    warnings: list = []
    scenes = script_gen.validate_slides(data, warnings)
    assert len(scenes) == 9 and warnings == []


def test_source_text_is_cited_chunks(tmp_path, outline_path, sources_path):
    plan = run(tmp_path, outline_path, sources_path)
    scenes, _ = read_out(tmp_path)
    ctx = load_context(outline_path, sources_path)
    assert scenes[2]["source_text"] == ctx.chunk_text(L20)
    assert "**" not in scenes[2]["source_text"]  # Markdown 강조 기호는 뺀다
    assert plan["scenes"][2]["sources"] == [L20]
    assert "학습 목표: 비밀번호 규칙을 말할 수 있다" in scenes[0]["source_text"]
    assert "섹션 2: 기기와 문서" in scenes[0]["source_text"]


def test_script_prompt_with_max_source_fits_global_limit(tmp_path, outline_path, sources_path):
    """source_text 상한(1200자)이어도 대본 재요청 프롬프트가 전체 상한(5000자) 안에 들어간다."""
    run(tmp_path, outline_path, sources_path)
    data = json.loads((tmp_path / "out" / "scenes_input.json").read_text(encoding="utf-8"))
    limit = Settings(_env_file=None).llm_max_input_chars
    for sc in data["scenes"]:
        sc["source_text"] = ("가나다라마 바사아자차. " * 200)[:SOURCE_TEXT_MAX_CHARS]
    for scene in script_gen.validate_slides(data):
        previous = "가" * 300
        vs = script_gen.validate_script(previous, scene["target_chars"], len(script_gen.scene_markers(scene)))
        system, user = script_gen.build_prompts(scene, vs, previous)
        assert len(system) + len(user) < limit


# ---------------------------------------------------------------- 근거 글 상한


def test_cap_source_cuts_at_sentence():
    text, cut = cap_source(["가" * 50, "첫 문장이에요. 둘째 문장이에요. 셋째 문장이에요."], cap=60)
    assert cut and text == "가" * 50 + "\n" + "첫 문장이에요."
    assert cap_source(["짧은 글."], cap=60) == ("짧은 글.", False)
    text, cut = cap_source(["띄어 쓴 아주 긴 첫 문장 " * 10], cap=20)
    assert cut and len(text) <= 20 and text  # 첫 문장 하나가 상한보다 길면 띄어쓰기에서 자른다


def test_long_source_is_truncated_with_warning(tmp_path, sources_path, monkeypatch):
    monkeypatch.setattr(ots, "SOURCE_TEXT_MAX_CHARS", 100)
    monkeypatch.setattr(ots.cap_source, "__defaults__", (100,))
    plan = run(tmp_path, write_outline(tmp_path, make_outline(sources_path)), sources_path)
    scenes, _ = read_out(tmp_path)
    assert all(len(sc["source_text"]) <= 100 for sc in scenes)
    assert "source_text_truncated" in plan["summary"]["warnings"]


# ---------------------------------------------------------------- 장면 검사


def test_check_scene_contract_and_grounding():
    hay = "비밀번호는 90일마다 바꾼다"
    ok = check_scene(S("body", [], "explain_lines", "비밀번호", ["90일마다 바꿔요"]), hay)
    assert ok.scene is not None and ok.violations == []
    bad = check_scene(S("body", [], "explain_lines", "비밀번호", ["60일마다 바꿔요"]), hay)
    assert bad.violations == [{"code": "ungrounded", "words": ["60일"]}]
    long = check_scene(S("body", [], "explain_fanout", "비밀번호", ["아주 길고 긴 갈래 이름이 한 줄을 넘어요", "둘"], hub="비밀번호"), hay)
    assert long.scene is None and long.violations[0]["code"] == "contract"
    count = check_scene(S("body", [], "explain_flow", "비밀번호", ["하나"]), hay)
    assert "2~4" in count.violations[0]["detail"]
    dropped = check_scene(S("body", [], "explain_lines", "비밀번호", ["90일마다"], hub="x"), hay)
    assert dropped.scene is not None and {"code": "field_dropped", "field": "hub"} in dropped.warnings


def test_badge_words_are_not_grounding_checked():
    chk = check_scene(S("body", [], "explain_callout", "비밀번호", ["90일마다 바꿔요"], badge="중요", tone="info"), "90일마다")
    assert chk.violations == []


# ---------------------------------------------------------------- real: 가짜 응답


def test_real_good_response(tmp_path, outline_path, sources_path):
    llm = FakeLLM(good_response())
    plan = real(tmp_path, outline_path, sources_path, llm)
    scenes, _ = read_out(tmp_path)
    assert len(llm.calls) == 1 and plan["llm"]["calls"] == 1
    assert [r["origin"] for r in plan["scenes"]] == ["llm"] * 8
    merged = scenes[4]
    assert plan["scenes"][4]["points"] == ["S2.P1", "S2.P2"] and merged["target_chars"] == 180
    assert plan["scenes"][4]["sources"] == [L32, L40]
    assert merged["icons"] == ["usb", "wifi"]
    script_gen.validate_slides({"scenes": scenes})


def test_prompt_has_catalog_points_and_only_cited_chunks(outline_path, sources_path):
    ctx = load_context(outline_path, sources_path)
    system, user = build_prompts(ctx)
    assert "key-round 비밀번호" in system and "{{" not in system + user
    assert "S2.P4 | 기기와 문서 | 정보 유출이 의심되면" in user
    assert f"[{L72}]" in user and "[sd9c7d9aa:l3:1]" not in user  # 인용되지 않은 조각은 넣지 않는다


def test_retry_only_problem_scenes(tmp_path, outline_path, sources_path):
    first = good_response()
    first["scenes"][3] = S("body", ["S1.P3"], "explain_callout", "계정 잠김", ["10번 틀리면 30분 동안 잠겨요"], badge="주의", tone="warn")
    first["scenes"][5] = S("body", ["S2.P3"], "explain_fanout", "출력물", ["너무 길어서 한 줄에 들어가지 않는 갈래", "둘"], hub="출력")
    fixed = {"scenes": [
        S("body", ["S1.P3"], "explain_callout", "계정 잠김", ["5번 틀리면 30분 동안 잠겨요"], badge="주의", tone="warn"),
        S("body", ["S2.P3"], "explain_lines", "퇴근할 때 출력물", ["파란 뚜껑의 파쇄함 B에 넣어요"]),
    ]}  # fmt: skip
    llm = FakeLLM(first, fixed)
    plan = real(tmp_path, outline_path, sources_path, llm)
    assert len(llm.calls) == 2
    retry_user = llm.calls[1][1]
    assert "[장면 4]" in retry_user and "[장면 6]" in retry_user and "[장면 5]" not in retry_user
    assert "'10번'" in retry_user and "화면 계약 위반" in retry_user
    assert plan["scenes"][3]["origin"] == "llm_retry" and plan["scenes"][5]["origin"] == "llm_retry"


def test_fallback_to_point_text_after_retry(tmp_path, outline_path, sources_path):
    first = good_response()
    bad = S("body", ["S1.P3"], "explain_callout", "계정 잠김", ["10번 틀리면 30분 동안 잠겨요"], badge="주의", tone="warn")
    first["scenes"][3] = bad
    llm = FakeLLM(first, {"scenes": [bad]})
    plan = real(tmp_path, outline_path, sources_path, llm)
    scenes, _ = read_out(tmp_path)
    assert len(llm.calls) == 2
    assert plan["scenes"][3]["origin"] == "fallback" and "fallback_ungrounded" in plan["scenes"][3]["warnings"]
    assert scenes[3]["bullets"] == ["비밀번호를 5번 연속 틀리면 30분 동안 계정이 잠긴다"]
    # 대신 쓴 explain_lines 가 뒤 장면(S2.P1~P2 lines)과 이웃해 글은 그대로 두고 callout 으로 바꿔 끼운다 (기록 남김)
    assert scenes[3]["template"] == "explain_callout" and plan["scenes"][3]["template_from"] == "explain_lines"
    assert [w for w in plan["warnings"] if w["code"] == "template_swapped"] == [{"scene": 4, "code": "template_swapped", "from": "explain_lines", "to": "explain_callout",
                                                "reason": "adjacent"}]  # fmt: skip


def test_retry_response_with_changed_points_falls_back(tmp_path, outline_path, sources_path):
    first = good_response()
    first["scenes"][3]["bullets"] = ["10번 틀리면 잠겨요"]
    llm = FakeLLM(first, {"scenes": [S("body", ["S1.P1"], "explain_lines", "x", ["12자"])]})
    plan = real(tmp_path, outline_path, sources_path, llm)
    assert plan["scenes"][3]["origin"] == "fallback" and "retry_points_changed" in plan["summary"]["warnings"]


def test_unknown_icon_is_null_without_retry(tmp_path, outline_path, sources_path):
    resp = good_response()
    resp["scenes"][4]["icons"] = ["usb", "no-such-icon"]
    llm = FakeLLM(resp)
    plan = real(tmp_path, outline_path, sources_path, llm)
    scenes, _ = read_out(tmp_path)
    assert len(llm.calls) == 1 and scenes[4]["icons"] == ["usb", None]
    assert "icon_unknown" in plan["scenes"][4]["warnings"]


def test_invalid_json_three_times_writes_errors(tmp_path, outline_path, sources_path):
    llm = FakeLLM(LLMResponseError("x"), LLMResponseError("y"), LLMResponseError("z"))  # 세 번째 시도까지 모두 형식 실패해야 끝난다
    with pytest.raises(ScenesGenError, match="JSON"):
        real(tmp_path, outline_path, sources_path, llm)
    assert json.loads((tmp_path / "out" / "errors.json").read_text())["code"] == "invalid_json"
    assert not (tmp_path / "out" / "scenes_input.json").exists()


def test_invalid_json_once_uses_second_without_more_retry(tmp_path, outline_path, sources_path):
    second = good_response()
    second["scenes"][3]["bullets"] = ["10번 틀리면 잠겨요"]
    llm = FakeLLM(LLMResponseError("x"), second)
    plan = real(tmp_path, outline_path, sources_path, llm)
    assert len(llm.calls) == 2 and "형식의 JSON이 아니었습니다" in llm.calls[1][1]
    assert plan["scenes"][3]["origin"] == "fallback" and "retry_invalid_json" in plan["summary"]["warnings"]


def test_arrange_fills_missing_and_drops_bad_scenes(tmp_path, outline_path, sources_path):
    resp = good_response()
    resp["scenes"].pop(2)  # S1.P2 빠짐
    resp["scenes"][3] = S("body", ["S1.P3", "S2.P1"], "explain_lines", "x", ["12자"])  # 섹션을 넘어 묶음 -> 버림
    resp["scenes"].pop(0)  # 도입 없음
    llm = FakeLLM(resp)
    plan = real(tmp_path, outline_path, sources_path, llm)
    pts = [r["points"] for r in plan["scenes"]]
    assert pts == [[], ["S1.P1"], ["S1.P2"], ["S1.P3"], ["S2.P1"], ["S2.P2"], ["S2.P3"], ["S2.P4"], []]
    origins = [r["origin"] for r in plan["scenes"]]
    assert origins[0] == "rule_fill" and origins[2] == "rule_fill" and origins[4] == "rule_fill"
    codes = plan["summary"]["warnings"]
    assert codes["intro_missing"] == 1 and codes["scene_dropped"] == 1 and codes["point_missing"] == 3


def _oversized_response() -> dict:
    resp = good_response()
    resp["scenes"][4:7] = [S("body", ["S2.P1", "S2.P2", "S2.P3", "S2.P4"], "explain_lines", "기기와 문서", ["USB는 노란 스티커가 붙은 것만"])]
    return resp


def test_oversized_scene_is_split_and_retried(tmp_path, outline_path, sources_path):
    first = _oversized_response()
    fixed = {"scenes": [
        S("body", ["S2.P1", "S2.P2"], "explain_lines", "외부 기기 연결", ["USB는 노란 스티커가 붙은 것만", "방문객 기기는 MS-GUEST에만"],
          icons=["usb", "wifi"], marks=["노란 스티커", "MS-GUEST"]),
        S("body", ["S2.P3", "S2.P4"], "explain_callout", "출력물과 유출", ["파란 뚜껑의 파쇄함 B에 넣어요"], badge="중요", tone="info", marks=["파쇄함 B"]),
    ]}
    llm = FakeLLM(first, fixed)
    plan = real(tmp_path, outline_path, sources_path, llm)
    assert len(llm.calls) == 2 and "핵심 내용 4개를 한 장면에 담았습니다" in llm.calls[1][1]
    rows = [r for r in plan["scenes"] if r["role"] == "body"][3:]
    assert [r["points"] for r in rows] == [["S2.P1", "S2.P2"], ["S2.P3", "S2.P4"]]
    assert [r["origin"] for r in rows] == ["llm_retry", "llm_retry"]
    codes = plan["summary"]["warnings"]
    assert codes["scene_split"] == 1 and "scene_dropped" not in codes and "point_missing" not in codes


def test_oversized_scene_falls_back_when_retry_fails(tmp_path, outline_path, sources_path):
    llm = FakeLLM(_oversized_response(), LLMResponseError("x"))
    plan = real(tmp_path, outline_path, sources_path, llm)
    rows = [r for r in plan["scenes"] if r["role"] == "body"][3:]
    assert [r["points"] for r in rows] == [["S2.P1", "S2.P2"], ["S2.P3", "S2.P4"]]  # 균등하게 나눈 칸, 글은 대신 쓰는 장면
    assert all(r["origin"] == "fallback" and "fallback_too_many_points" in r["warnings"] for r in rows)


def test_contract_fallback_keeps_merged_points(tmp_path, outline_path, sources_path):
    resp = good_response()
    resp["scenes"][4]["template"] = "explain_fanout"  # hub 없음 -> 계약 위반
    llm = FakeLLM(resp, {"scenes": [resp["scenes"][4]]})
    plan = real(tmp_path, outline_path, sources_path, llm)
    rows = [r for r in plan["scenes"] if r["origin"] == "fallback"]
    assert len(rows) == 1 and rows[0]["points"] == ["S2.P1", "S2.P2"] and "fallback_contract" in rows[0]["warnings"]


# ---------------------------------------------------------------- 안전장치


def test_dry_run_writes_nothing_and_calls_nothing(tmp_path, outline_path, sources_path):
    lines: list[str] = []
    res = run(tmp_path, outline_path, sources_path, dry_run=True, say=lines.append)
    assert res["dry_run"] and res["scenes"] == 9 and res["estimate"]["calls"] == 1 and res["estimate"]["calls_max"] == 3  # 형식 실패 세 번째 시도까지
    assert not (tmp_path / "out").exists()
    assert any("장면 구성 프롬프트" in ln for ln in lines)


def test_real_not_confirmed_calls_nothing(tmp_path, outline_path, sources_path):
    llm = FakeLLM(good_response())
    with pytest.raises(ScenesAborted):
        run(tmp_path, outline_path, sources_path, llm=llm, model_label="claude-haiku-5-5", confirm=lambda: False)
    assert llm.calls == [] and not (tmp_path / "out").exists()


def test_real_prompt_over_limit_calls_nothing(tmp_path, outline_path, sources_path):
    llm = FakeLLM(good_response())
    with pytest.raises(ScenesLimitError):
        real(tmp_path, outline_path, sources_path, llm, max_input_chars=1000)
    assert llm.calls == []


def test_make_scenes_llm_limits_only_this_stage():
    s = Settings(_env_file=None, anthropic_api_key="sk-test")
    llm = make_scenes_llm(s, "claude-haiku-5-5")
    assert llm.max_input_chars == s.llm_scenes_max_input_chars == 20000
    assert s.llm_max_input_chars == 5000 and s.llm_max_tokens == 600


def test_cli_mock(tmp_path, outline_path, sources_path, capsys):
    rc = ots.main(["--outline", str(outline_path), "--sources", str(sources_path), "--out", str(tmp_path / "out")])
    assert rc == 0 and "장면 9개" in capsys.readouterr().out
    rc = ots.main(["--outline", str(write_outline(tmp_path, make_outline(sources_path, approve=False), "d.json")),
                   "--sources", str(sources_path), "--out", str(tmp_path / "out2")])  # fmt: skip
    assert rc == 1 and "확인되지 않은" in capsys.readouterr().err


def test_make_scenes_without_files(outline_path, sources_path):
    ctx = load_context(outline_path, sources_path)
    scenes, plan = make_scenes(ctx, None)
    assert len(scenes) == plan["summary"]["scenes"] == 9


# ---------------------------------------------------------------- 대본 지시 (guide) 와 단순화


def test_intro_preview_and_outro_recap_guides(tmp_path, outline_path, sources_path):
    run(tmp_path, outline_path, sources_path)
    scenes, _ = read_out(tmp_path)
    assert scenes[0]["guide"] == "preview" and scenes[-1]["guide"] == "recap"
    assert not any("guide" in sc for sc in scenes[1:-1])
    system, _ = script_gen.build_prompts(script_gen.validate_slides({"scenes": scenes})[0])
    assert "강의 목차 미리 보기" in system and system.index("도입(intro)") < system.index("강의 목차 미리 보기")


def test_intro_not_listing_sections_gets_no_preview():
    sc = {"role": "intro", "bullets": ["다른 말"], "guide": "preview"}
    assert ots.add_guide(sc, ["계정과 비밀번호"]) and "guide" not in sc
    assert not ots.add_guide({"role": "body", "bullets": ["x"]}, [])


def test_simplify_scene(outline_path, sources_path):
    ctx = load_context(outline_path, sources_path)
    scenes, _ = make_scenes(ctx, None)
    first = ots.simplify_scene(ctx, scenes[0])  # 1단계: 섹션 제목 explain_lines (항목 수 = 섹션 수, preview)
    assert first["template"] == "explain_lines" and first["bullets"] == ["계정과 비밀번호", "기기와 문서"] and first["guide"] == "preview"
    intro = ots.simplify_scene(ctx, first, 1)  # 2단계: 주제 항목 1개
    assert intro["template"] == "explain_lines" and intro["bullets"] == ["모래시계소프트 정보 보안 수칙"] and "guide" not in intro
    assert intro["source_text"] == scenes[0]["source_text"] and intro["target_chars"] == 100
    assert ots.simplify_scene(ctx, intro, 2) is None
    outro = ots.simplify_scene(ctx, scenes[-1])
    assert outro["bullets"] == ["모래시계소프트 보안 기본"] and "guide" not in outro
    assert ots.simplify_scene(ctx, outro, 1) is None
    assert ots.simplify_scene(ctx, scenes[1]) is None  # 본문은 바꾸지 않는다
    script_gen.validate_slides({"scenes": [first, intro, outro]})


def test_simplify_intro_skips_same_scene(outline_path, sources_path):
    ctx = load_context(outline_path, sources_path)
    scenes, _ = make_scenes(ctx, None)
    same = {**scenes[0], "template": "explain_lines", "bullets": list(ctx.section_titles)}  # 이미 섹션 제목 explain_lines 면 바로 2단계
    assert ots.simplify_scene(ctx, same)["bullets"] == ["모래시계소프트 정보 보안 수칙"]


# ---------------------------------------------------------------- 한 문장이 한 장면에 안 들어갈 때 (가짜 낱말. 담당자 자료와 비슷한 모양)

LONG_WORD_POINT = "다차하파 파나마나 아파아 아카사파 라나아가하사사차파파가타아마타파 라차나바가가 가카자가사카라사타가자라파"  # 낱말 7개, 가장 긴 낱말 16자
NO_FIT_WORD = "W" * 58  # 띄어쓰기가 없는 긴 낱말 한 개: 둘로 나눌 곳이 없고 한 장면에도 안 들어간다


def fake_ctx(tmp_path, sections):
    return load_context(write_outline(tmp_path, make_outline(None, sections=sections)), None)


def test_rule_scene_that_does_not_fit_is_replaced_by_split_fallback(tmp_path):
    ctx = fake_ctx(tmp_path, [("가짜 섹션", [("짧은 항목이에요", []), (LONG_WORD_POINT, [])]), ("다른 섹션", [("두 번째 섹션 항목이에요", [])])])
    only = ctx.points[1]
    assert check_scene(ots.mock_body(only), "").scene is None  # 규칙 장면 그대로는 한 장면에 안 들어간다 (이 시험의 전제)
    scenes, plan = make_scenes(ctx, None)
    rows = [r for r in plan["scenes"] if r["points"] == [only.id]]
    assert len(rows) == 1 and rows[0]["origin"] == "fallback" and "fallback_contract" in rows[0]["warnings"]
    assert len(scenes[rows[0]["scene"] - 1]["bullets"]) == 2  # 글자는 바꾸지 않고 둘로 나눈다
    assert " ".join(scenes[rows[0]["scene"] - 1]["bullets"]).split() == LONG_WORD_POINT.split()
    assert all(r["origin"] == "rule" for r in plan["scenes"] if r["points"] != [only.id])  # 맞는 장면은 그대로
    assert [sc["role"] for sc in scenes][0] == "intro" and scenes[-1]["role"] == "outro"


def test_extreme_input_that_split_cannot_fix_still_raises_scenes_gen_error(tmp_path):
    ctx = fake_ctx(tmp_path, [("가짜 섹션", [(NO_FIT_WORD, [])])])
    with pytest.raises(ScenesGenError):
        make_scenes(ctx, None)


# ---------------------------------------------------------------- 실패 사유 (2분 작업 c42ad759·4cabdaa2 사건: 응답 두 번 다 형식 검증 실패, 로그에 이유가 없었다)


def test_invalid_json_three_times_is_response_error_with_reason_line(tmp_path, outline_path, sources_path):
    from pipeline.outline_to_scenes import ScenesResponseError

    bad = LLMResponseError("x")
    bad.detail = "schema: scenes.2.bullets=list_type, scenes.4.template=missing"
    llm = FakeLLM(bad, LLMResponseError("y"), LLMResponseError("z"))
    with pytest.raises(ScenesResponseError) as ei:
        real(tmp_path, outline_path, sources_path, llm)
    r = ei.value.reason
    assert r.startswith("invalid_json x3: [1] schema: scenes.2.bullets=list_type, scenes.4.template=missing; [2] invalid; [3] invalid")
    assert "핵심 내용 " in r and "섹션 " in r and "분)" in r  # 어떤 목차에서 났는지 (개수만, 글 내용 없음)
    assert isinstance(ei.value, ScenesGenError)  # 기존 except ScenesGenError 는 그대로 잡는다


def test_error_ids_split_response_failure_from_text_failure():
    from pipeline.outline_to_scenes import ScenesResponseError
    from pipeline.outline_to_video import _err_id

    assert _err_id(ScenesResponseError("invalid_json")) == "scenes_response_invalid"
    assert _err_id(ScenesGenError("body 장면을 만들지 못했습니다")) == "scenes_failed"  # 목차 글이 안 들어가는 경우는 예전 코드 그대로


def test_claude_validate_detail_has_field_paths_but_not_content():
    from providers.llm.claude import ClaudeLLM

    llm = ClaudeLLM.__new__(ClaudeLLM)  # _validate 는 상태를 쓰지 않는다
    secret = "비밀문장XYZ"
    with pytest.raises(LLMResponseError) as ei:
        llm._validate(json.dumps({"scenes": [{"template": "explain_lines", "title": secret, "bullets": "문자열"}]}), ots.ScenesOut)
    assert "scenes.0.bullets=list_type" in ei.value.detail and secret not in ei.value.detail and "문자열" not in ei.value.detail
    with pytest.raises(LLMResponseError) as ei2:
        llm._validate("설명 글입니다", ots.ScenesOut)
    assert ei2.value.detail.startswith("not_json")


def test_more_points_than_minutes_budget_is_not_by_itself_a_scenes_failure(tmp_path, sources_path):
    """재현 경로: 2분(목표 3개, 허용 2~4)에 4개를 넣은 목차. 응답이 맞으면 장면 만들기는 통과한다 (항목 수가 원인이 아님을 못 박는다)."""
    out = make_outline(sources_path, approve=False)
    out["minutes"] = 2
    out["review"] = {"status": "approved", "content_sha256": content_sha256(out), "by": "테스트"}  # 분량을 바꿨으니 승인 해시를 다시 계산
    ctx = ots.load_context(write_outline(tmp_path, out), sources_path)
    assert len(ctx.points) > 3
    scenes, _ = ots.make_scenes(ctx, FakeLLM(good_response()), "claude-haiku-5-5")
    assert len(scenes) >= len(ctx.points)


# ---------------------------------------------------------------- 표(cells) 모양 보정, 재요청 안내, 세 번째 시도, 원문 기록 (fix/scenes-table-cells)


def table_response(cells, columns=("현재 한도", "조정"), rows=("지금 제한", "도입 뒤", "비용")) -> dict:
    resp = good_response()
    resp["scenes"][2] = S("body", ["S1.P2"], "explain_table", "한도 비교", list(rows), columns=list(columns), cells=cells)
    return resp


def test_flat_table_cells_are_reshaped_to_rows(caplog):
    flat = ["check", "check", "check", "x", "none", "check"]  # 3행 x 2열
    with caplog.at_level("INFO", logger="pipeline.outline_to_scenes"):
        out = ots.ScenesOut.model_validate(table_response(flat))
    assert out.scenes[2].cells == [["check", "check"], ["check", "x"], ["none", "check"]]
    assert any("scene 3" in r.getMessage() and "reshaped" in r.getMessage() for r in caplog.records)  # 장면 번호(1부터)와 보정 종류가 로그에 남는다


@pytest.mark.parametrize("cells", [
    ["check"] * 5,  # 길이가 행 x 열(6)과 다르다
    ["check"] * 7,
    ["check", "check", "check", "x", "none", None],  # 문자열이 아닌 값이 섞임
    ["check", "check", ["x"], "x", "none", "check"],
])
def test_flat_table_cells_with_wrong_shape_stay_validation_errors(cells):
    with pytest.raises(Exception) as ei:
        ots.ScenesOut.model_validate(table_response(cells))
    assert "cells" in str(ei.value)  # 보정하지 않고 지금처럼 cells 필드 오류


def test_nested_table_cells_pass_unchanged(caplog):
    nested = [["check", "x"], ["x", "check"], ["check", "check"]]
    with caplog.at_level("INFO", logger="pipeline.outline_to_scenes"):
        out = ots.ScenesOut.model_validate(table_response(nested))
    assert out.scenes[2].cells == nested and not caplog.records


def test_reshape_does_not_touch_other_templates_or_mutate_input():
    resp = table_response(["check"] * 6)
    before = json.dumps(resp, ensure_ascii=False)
    ots.reshape_table_cells(resp)
    assert json.dumps(resp, ensure_ascii=False) == before  # 받은 dict 는 그대로
    other = good_response()
    other["scenes"][2]["cells"] = ["a", "b", "c", "d"]  # explain_table 이 아니면 건드리지 않는다 (SceneOut 스키마가 오류로 본다)
    assert ots.reshape_table_cells(other) is other


def test_retry_prompt_names_failed_field_path_and_shows_cells_example(tmp_path, outline_path, sources_path):
    bad = LLMResponseError("x")
    bad.detail = "schema: scenes.2.cells.0=list_type, scenes.2.cells.1=list_type, scenes.2.cells.2=list_type 외 3건"
    llm = FakeLLM(bad, good_response())
    real(tmp_path, outline_path, sources_path, llm)
    first, second = llm.calls[0][1], llm.calls[1][1]
    assert "scenes.2.cells" in second and '[["check","x"]' in second and "형식이 맞지 않았던 필드" in second
    assert "형식이 맞지 않았던 필드" not in first  # 첫 호출 프롬프트에는 안내가 없다
    assert "scenes.2.cells.0" not in second  # 필드 경로만 (하위 칸 번호까지 늘어놓지 않는다)


def test_retry_prompt_without_paths_keeps_plain_invalid_json_line(tmp_path, outline_path, sources_path):
    llm = FakeLLM(LLMResponseError("x"), good_response())  # detail 이 없는(JSON 이 아닌) 실패
    real(tmp_path, outline_path, sources_path, llm)
    assert "형식의 JSON이 아니었습니다" in llm.calls[1][1] and "형식이 맞지 않았던 필드" not in llm.calls[1][1]


def test_third_attempt_runs_after_two_format_failures(tmp_path, outline_path, sources_path):
    bad = LLMResponseError("x")
    bad.detail = "schema: scenes.3.cells.0=list_type"
    llm = FakeLLM(bad, LLMResponseError("y"), good_response())
    plan = real(tmp_path, outline_path, sources_path, llm)
    assert len(llm.calls) == 3 and "형식이 맞지 않았던 필드" not in llm.calls[2][1]  # 둘째 실패는 detail 이 없어 경로 안내가 없다
    assert "retry_invalid_json" in plan["summary"]["warnings"]
    assert plan["llm"]["calls"] == 3


def test_no_fourth_attempt_and_no_violation_retry_after_third(tmp_path, outline_path, sources_path):
    llm = FakeLLM(LLMResponseError("x"), LLMResponseError("y"), LLMResponseError("z"), good_response())
    with pytest.raises(ots.ScenesResponseError):
        real(tmp_path, outline_path, sources_path, llm)
    assert len(llm.calls) == 3  # 최대 호출 3회


def test_format_failure_record_keeps_raw_prefix_only_in_errors_json(tmp_path, outline_path, sources_path):
    errs = []
    for i, n in enumerate((10, 5000, 7)):
        e = LLMResponseError("x")
        e.detail = f"schema: scenes.{i}.cells.0=list_type"
        e.raw = "R" * n
        errs.append(e)
    with pytest.raises(ots.ScenesResponseError) as ei:
        real(tmp_path, outline_path, sources_path, FakeLLM(*errs))
    assert "RRR" not in ei.value.reason and "RRR" not in str(ei.value)  # 사유 한 줄(api.log)과 메시지에는 원문이 없다
    rec = json.loads((tmp_path / "out" / "errors.json").read_text())
    assert rec["code"] == "invalid_json" and [a["attempt"] for a in rec["attempts"]] == [1, 2, 3]
    assert [len(a["raw"]) for a in rec["attempts"]] == [10, 4000, 7]  # 앞 4,000자까지


def test_claude_validate_keeps_scrubbed_raw_without_key():
    from providers.llm.claude import ClaudeLLM

    llm = ClaudeLLM("sk-ant-SECRETKEY123", model="claude-haiku-5-5")
    text = '{"scenes": "sk-ant-SECRETKEY123 sk-ant-other_456"}' + "가" * 5000
    with pytest.raises(LLMResponseError) as ei:
        llm._validate(text, ots.ScenesOut)
    assert len(ei.value.raw) == 4000 and "SECRETKEY123" not in ei.value.raw and "other_456" not in ei.value.raw and "sk-ant-***" in ei.value.raw
    assert "SECRETKEY123" not in str(ei.value) and "SECRETKEY123" not in ei.value.detail


def test_flat_cells_response_goes_through_claude_cache_and_validation(tmp_path):
    """검증을 통과한(보정된) 응답만 캐시에 쓰고, 캐시에서 읽어도 같은 보정이 적용된다."""
    from providers.llm.claude import ClaudeLLM

    flat = json.dumps(table_response(["check", "x"] * 3))
    body = json.dumps({"stop_reason": "end_turn", "content": [{"type": "text", "text": flat}], "usage": {"input_tokens": 1, "output_tokens": 1}}).encode()
    posts = []

    def post(url, headers, payload, timeout=None):
        posts.append(1)
        return 200, body

    llm = ClaudeLLM("k-test", model="claude-haiku-5-5", max_tokens=100, max_input_chars=10000, http_post=post, cache_dir=tmp_path / "c", cost_log_path=tmp_path / "log.jsonl")
    a = llm.generate_json("s", "p", ots.ScenesOut)
    b = llm.generate_json("s", "p", ots.ScenesOut)
    assert a.scenes[2].cells == [["check", "x"]] * 3 == b.scenes[2].cells and len(posts) == 1


def test_unfixable_response_is_not_cached(tmp_path):
    from providers.llm.claude import ClaudeLLM

    flat = json.dumps(table_response(["check"] * 5))  # 길이가 안 맞아 보정 불가
    body = json.dumps({"stop_reason": "end_turn", "content": [{"type": "text", "text": flat}], "usage": {"input_tokens": 1, "output_tokens": 1}}).encode()
    llm = ClaudeLLM("k-test", model="claude-haiku-5-5", max_tokens=100, max_input_chars=10000, http_post=lambda *a, **k: (200, body), cache_dir=tmp_path / "c", cost_log_path=tmp_path / "log.jsonl")
    with pytest.raises(LLMResponseError):
        llm.generate_json("s", "p", ots.ScenesOut)
    assert not (tmp_path / "c").exists() or not list((tmp_path / "c").glob("*.json"))


def test_prompt_cells_description_says_nested_list_with_example():
    text = ots.PROMPT_PATH.read_text(encoding="utf-8")
    assert '[["check","x"],["x","check"],["check","check"]]' in text and "중첩 리스트이며 평평한 리스트가 아닙니다" in text

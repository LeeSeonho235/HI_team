"""pipeline.outline: 분량 규칙, 프롬프트, 검증, 재요청, mock, dry-run, real 안전장치. 실제 API 호출 없음."""

import json
import re
from pathlib import Path

import pytest

from core.config import REPO_ROOT, Settings
from pipeline import outline as ol
from pipeline.outline import (
    OutlineAborted,
    OutlineGenError,
    OutlineInputError,
    OutlineLimitError,
    OutlineOut,
    budget,
    build_prompts,
    grounding_check,
    key_words,
    load_sources,
    make_outline_llm,
    mock_outline,
    run_outline,
    validate_outline,
)
from pipeline.sources import write_sources
from providers.llm.claude import ClaudeLLM, LLMResponseError, LLMTruncatedError

SAMPLES = REPO_ROOT / "samples" / "sources"
L20 = "sd9c7d9aa:l20:1"  # 2.2 비밀번호 바꾸기와 전달 (90일, 모래톡, 모래금고)
L32 = "sd9c7d9aa:l32:1"  # 3.1 USB (노란 스티커)
L64 = "sd9c7d9aa:l64:1"  # 5.2 첨부 파일 암호
L72 = "sd9c7d9aa:l72:1"  # 6. 사고 신고 (30분, 7700)


@pytest.fixture(scope="module")
def sources_path(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("src")
    return write_sources([SAMPLES / "security_rules.md", SAMPLES / "security_rules_cp949.txt"], out)


@pytest.fixture(scope="module")
def sources(sources_path):
    return load_sources(sources_path)


def _point(text, *ids):
    return {"text": text, "sources": list(ids)}


def good_outline() -> dict:
    """5분 예산(핵심 내용 10, 섹션 3)에 맞고 출처가 모두 맞는 응답."""
    return {
        "title": "모래시계소프트 보안 수칙",
        "audience": "신입 사원",
        "objectives": ["비밀번호 규칙을 말할 수 있다", "사고 신고 방법을 말할 수 있다"],
        "sections": [
            {"title": "계정과 비밀번호", "points": [
                _point("비밀번호는 90일마다 바꾼다.", L20),
                _point("비밀번호는 '모래톡'으로 보내지 않는다.", L20),
                _point("공용 계정 비밀번호는 '모래금고'에서 공유 권한을 신청한다.", L20),
            ]},
            {"title": "저장 매체", "points": [
                _point("USB는 보안팀의 노란 스티커가 붙은 것만 꽂는다.", L32),
                _point("새 매체는 3층 보안 데스크에서 검사를 받는다.", L32),
                _point("검사는 평일 오전 10시와 오후 4시에 한다.", L32),
            ]},
            {"title": "전송과 신고", "points": [
                _point("첨부 파일은 압축 후 암호를 건다.", L64),
                _point("암호는 같은 메일에 적지 않고 문자 메시지로 따로 알린다.", L64),
                _point("유출이 의심되면 30분 안에 내선 7700으로 알린다.", L72),
                _point("신고한 사람의 이름은 정보보안팀 밖으로 알리지 않는다.", L72),
            ]},
        ],
    }  # fmt: skip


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
        return schema.model_validate(skip_uncited(r, prompt))


_CHUNK_LINE = re.compile(r"^\[([^\]\s]+)\] \(", re.M)


def skip_uncited(r: dict, prompt: str) -> dict:
    """skipped 를 적지 않은 응답: 인용하지 않은 조각을 모두 skipped 로 (모든 주제 넣기 검사와 상관없는 시험용).
    그 검사를 시험할 때는 응답에 "skipped" 를 직접 적는다."""
    if not isinstance(r, dict) or "skipped" in r or not isinstance(r.get("sections"), list):
        return r
    cited = {i for sec in r["sections"] if isinstance(sec, dict) for p in sec.get("points", []) if isinstance(p, dict) for i in p.get("sources", [])}
    prompt = prompt.split("이전 응답에 아래 문제가")[0]  # 재요청 안내 속 id 는 빼고 자료 목록에서만
    return {**r, "skipped": [i for i in dict.fromkeys(_CHUNK_LINE.findall(prompt)) if i not in cited]}


def _run(tmp_path, sources_path, llm, **kw):
    kw.setdefault("minutes", 5)
    return run_outline(topic="보안 수칙", out_dir=tmp_path / "out", sources_path=sources_path, llm=llm,
                       model_label="claude-haiku-5-5", yes=True, say=lambda s: None, **kw)  # fmt: skip


# ---------------------------------------------------------------- 분량


@pytest.mark.parametrize(
    "minutes, points, sections",
    [(2, 3, 2), (3, 5, 2), (4, 8, 2), (5, 10, 3), (8, 17, 5), (10, 22, 5)],
)
def test_budget_table(minutes, points, sections):
    b = budget(minutes)
    assert (b.points, b.sections) == (points, sections)
    assert b.points_range == (points - 1, points + 1)


@pytest.mark.parametrize("minutes", [1, 11, 0])
def test_budget_rejects_out_of_range(minutes):
    with pytest.raises(OutlineInputError):
        budget(minutes)


# ---------------------------------------------------------------- 프롬프트


def test_prompt_with_sources_lists_chunk_ids_and_rules(sources):
    system, user = build_prompts("보안 수칙", "신입 사원", budget(5), sources)
    assert '"sources"' in system
    assert f"[{L20}] (security_rules.md 20줄 · " in user
    assert "자료에 없는 사실·숫자·이름·용어는 넣지 않습니다" in user
    assert "섹션은 3개, 섹션마다 핵심 내용 2~5개, 핵심 내용은 모두 합쳐 10개(9~11개 허용)" in user
    assert "한 문장, 60자 이하" in user
    assert "{{" not in user


def test_prompt_without_sources_says_ai_knowledge():
    _, user = build_prompts("보안 수칙", None, budget(3), load_sources(None))
    assert "참고 자료가 없습니다" in user
    assert "sources는 빈 목록" in user
    assert "참고 자료 (조각마다" not in user
    assert "지정 없음" in user


# ---------------------------------------------------------------- 낱말 점검


def test_key_words_split_strong_and_weak():
    strong, weak = key_words("비밀번호는 90일마다 '모래톡'으로 보내지 않고 내선 7700으로 MS-GUEST에")
    assert strong == ["모래톡", "90일", "7700", "MS-GUEST"]
    assert "비밀번호" in weak and "으로" not in weak and "일마다" not in weak


def test_grounding_ignores_whitespace_like_pdftotext():
    missing, ratio = grounding_check("비밀번호 5개는 다시 쓸 수 없다.", "직전에 쓴 비밀번호 5 개는 다시 쓸 수 없다 .")
    assert missing == [] and ratio == 1.0


def test_grounding_catches_changed_number_and_name():
    missing, _ = grounding_check("30분 안에 내선 7800으로 'MS-WIFI'에 알린다", "**30분 안에** 내선 7700 또는 MS-GUEST")
    assert missing == ["MS-WIFI", "7800"]


# ---------------------------------------------------------------- 검증


def _validate(data, sources, minutes=5):
    return validate_outline(OutlineOut.model_validate(data), budget(minutes), sources)


def test_good_outline_has_no_violations(sources):
    assert _validate(good_outline(), sources) == []


def test_violations_each_kind(sources):
    data = good_outline()
    secs = data["sections"]
    secs[0]["points"][0]["sources"] = ["sd9c7d9aa:l999:1"]  # 없는 id
    secs[0]["points"][1]["sources"] = []  # 출처 없음
    secs[1]["points"][0]["text"] = "USB는 보안팀의 초록 스티커가 붙은 것만 꽂고 'USB-OK' 표시를 확인한다."  # 지어낸 이름
    secs[2]["points"][0]["text"] = "첨부 파일은 압축 후 암호를 건다. " * 3  # 60자 초과, 여러 문장
    kinds = {(v.kind, v.where) for v in _validate(data, sources)}
    assert ("unknown_source_id", "S1.P1") in kinds
    assert ("point_no_source", "S1.P2") in kinds
    assert ("point_ungrounded", "S2.P1") in kinds
    assert ("point_too_long", "S3.P1") in kinds


def test_budget_violations(sources):
    data = good_outline()
    data["sections"] = data["sections"][:1]  # 섹션 1개, 핵심 내용 3개
    kinds = {v.kind for v in _validate(data, sources)}
    assert {"budget_points", "budget_sections"} <= kinds
    data = good_outline()
    data["sections"][0]["points"] = data["sections"][0]["points"][:1]
    data["sections"][1]["points"] += [_point("검사는 평일 오전 10시에 한다.", L32)] * 2
    vs = _validate(data, sources)
    assert [(v.kind, v.where) for v in vs if v.kind == "budget_per_section"] == [("budget_per_section", "S1")]


def test_weak_grounding_is_warning_only(sources):
    data = good_outline()
    data["sections"][0]["points"][0]["text"] = "비밀번호는 90일마다 반드시 새롭게 교체해야 안전하다."
    vs = _validate(data, sources)
    assert [v.kind for v in vs] == ["point_weak_grounding"]
    assert "point_weak_grounding" not in ol.RETRY_KINDS and "point_too_long" not in ol.RETRY_KINDS


def test_no_sources_mode_skips_source_checks():
    data = good_outline()
    for s in data["sections"]:
        for p in s["points"]:
            p["sources"] = []
    assert _validate(data, load_sources(None)) == []


# ---------------------------------------------------------------- 재요청


def test_first_answer_ok_one_call(tmp_path, sources_path):
    llm = FakeLLM(good_outline())
    outline = _run(tmp_path, sources_path, llm)
    assert len(llm.calls) == 1 and outline["llm"]["calls"] == 1 and outline["warnings"] == []
    assert outline["sections"][2]["points"][2] == {"id": "S3.P3", "text": "유출이 의심되면 30분 안에 내선 7700으로 알린다.", "sources": [L72]}
    assert outline["review"]["status"] == "draft"
    assert (tmp_path / "out" / "outline.md").exists()


def test_retry_fixes_violation(tmp_path, sources_path):
    bad = good_outline()
    bad["sections"][0]["points"][0]["sources"] = ["sd9c7d9aa:l999:1"]
    llm = FakeLLM(bad, good_outline())
    outline = _run(tmp_path, sources_path, llm)
    assert len(llm.calls) == 2 and outline["warnings"] == []
    retry = llm.calls[1][1]
    assert "섹션 1의 1번째 핵심 내용: 자료 목록에 없는 조각 id sd9c7d9aa:l999:1" in retry
    assert "이전 응답:" in retry and "비밀번호는 90일마다 바꾼다." in retry


# ---------------------------------------------------------------- 모든 주제 넣기 (AI 목차)


def _skipping(out: dict, sources, *keep_out: str) -> dict:
    """인용하지 않은 조각을 skipped 에 적되 keep_out 은 빠뜨린 응답 (어디에도 없는 조각)."""
    cited = {i for sec in out["sections"] for p in sec["points"] for i in p["sources"]}
    return {**out, "skipped": [i for i in sources.chunks if i not in cited and i not in keep_out]}


def test_prompt_asks_to_cover_every_topic(sources):
    _, user = build_prompts("보안 수칙", None, budget(5), sources)
    points_max, sections_max = ol.cover_all_limits()
    assert "자료에 있는 주제는 하나도 빠뜨리지 않습니다" in user and "{{" not in user
    assert f"핵심 내용 최대 {points_max}개, 섹션 최대 {sections_max}개" in user and "skipped 에 id 를 적습니다" in user


def test_uncovered_chunk_is_retried(tmp_path, sources_path, sources):
    """인용도 skipped 도 안 된 조각이 있으면 그 id 를 알려 한 번 다시 요청한다."""
    lost = L64
    first = good_outline()
    first["sections"][2]["points"] = first["sections"][2]["points"][2:] + [_point("검사는 평일 오전 10시와 오후 4시에 한다.", L32)]
    llm = FakeLLM(_skipping(first, sources, lost), _skipping(good_outline(), sources))
    outline = _run(tmp_path, sources_path, llm)
    assert len(llm.calls) == 2 and outline["warnings"] == []
    assert f"skipped 에도 없는 조각이 있습니다: {lost}" in llm.calls[1][1]
    assert "skipped" not in outline  # 응답의 skipped 는 outline.json 에 남기지 않는다


def test_uncovered_chunk_left_after_retry_becomes_warning(tmp_path, sources_path, sources):
    first = good_outline()
    first["sections"][2]["points"] = first["sections"][2]["points"][2:] + [_point("검사는 평일 오전 10시와 오후 4시에 한다.", L32)]
    llm = FakeLLM(_skipping(first, sources, L64), _skipping(first, sources, L64))
    outline = _run(tmp_path, sources_path, llm)
    w = [x for x in outline["warnings"] if x["code"] == "source_uncovered"]
    assert len(llm.calls) == 2 and len(w) == 1 and w[0]["detail"].startswith("목차에 들어가지 않은 자료: ")


def test_more_points_than_budget_raise_minutes_not_retry(tmp_path, sources_path, sources):
    """주제를 다 넣느라 분량 목표(5분, 최대 11개)를 넘으면 다시 요청하지 않고 그 개수가 담기는 분량으로 늘린다."""
    many = good_outline()
    for sec in many["sections"]:
        sec["points"].append(dict(sec["points"][0]))
    many["sections"].append({"title": "더", "points": [dict(many["sections"][0]["points"][0]), dict(many["sections"][1]["points"][0])]})
    n = sum(len(s["points"]) for s in many["sections"])
    assert n > budget(5).points_range[1]
    llm = FakeLLM(_skipping(many, sources))
    outline = _run(tmp_path, sources_path, llm)
    assert len(llm.calls) == 1 and outline["minutes"] > 5
    assert not [w for w in outline["warnings"] if w["code"].startswith("budget_")]


def test_long_title_is_retried_not_cut(tmp_path, sources_path):
    """AI 가 지은 제목이 20자를 넘으면 자르지 않고 한 번 다시 짓게 한다 (2026-11-26). 다시 지은 짧은 제목을 쓴다."""
    long = good_outline()
    long["title"] = "모래시계소프트 임직원이 꼭 알아야 할 정보 보안 수칙"
    llm = FakeLLM(long, good_outline())
    outline = _run(tmp_path, sources_path, llm)
    assert len(llm.calls) == 2 and outline["title"] == "모래시계소프트 보안 수칙" and outline["warnings"] == []
    retry = llm.calls[1][1]
    assert f"강의 제목(title)이 공백 포함 {len(long['title'])}자입니다" in retry and "20자 이내" in retry


def test_long_title_left_after_retry_becomes_warning(tmp_path, sources_path):
    long = good_outline()
    long["title"] = "모래시계소프트 임직원이 꼭 알아야 할 정보 보안 수칙"
    llm = FakeLLM(long, long)
    outline = _run(tmp_path, sources_path, llm)
    assert len(llm.calls) == 2 and outline["title"] == long["title"]  # 여기서는 자르지 않는다 (웹은 doc_flow.cap_title)
    assert [w["code"] for w in outline["warnings"]] == ["title_too_long"]


def test_title_at_limit_is_not_retried(tmp_path, sources_path):
    ok = good_outline()
    ok["title"] = "가" * 20
    llm = FakeLLM(ok)
    assert _run(tmp_path, sources_path, llm)["title"] == "가" * 20 and len(llm.calls) == 1


def test_violation_left_after_retry_becomes_warning(tmp_path, sources_path):
    bad = good_outline()
    bad["sections"][0]["points"][0]["sources"] = ["sd9c7d9aa:l999:1", L20]
    bad["sections"][2]["points"][2]["text"] = "유출이 의심되면 30분 안에 내선 7800으로 알린다."
    llm = FakeLLM(bad, bad)
    outline = _run(tmp_path, sources_path, llm)
    assert len(llm.calls) == 2
    codes = {(w["code"], w["where"]) for w in outline["warnings"]}
    assert codes == {("unknown_source_id", "S1.P1"), ("point_ungrounded", "S3.P3")}
    assert outline["sections"][0]["points"][0]["sources"] == [L20]  # 없는 id 는 뺐다
    md = (tmp_path / "out" / "outline.md").read_text(encoding="utf-8")
    assert "  > ⚠ point_ungrounded: 인용한 조각 글에 없는 낱말: '7800'" in md


def test_too_long_does_not_retry(tmp_path, sources_path):
    data = good_outline()
    data["sections"][0]["points"][0]["text"] = "비밀번호는 90일마다 바꾸고 직전에 쓴 비밀번호 5개는 다시 쓸 수 없으며 사내 시스템은 만료 7일 전부터 로그인 화면에 알림을 띄운다."
    llm = FakeLLM(data)
    outline = _run(tmp_path, sources_path, llm)
    assert len(llm.calls) == 1
    assert [w["code"] for w in outline["warnings"]] == ["point_too_long"]


def test_invalid_json_twice_aborts(tmp_path, sources_path):
    llm = FakeLLM(LLMResponseError("x"), LLMResponseError("x"))
    with pytest.raises(OutlineGenError):
        _run(tmp_path, sources_path, llm)
    out = tmp_path / "out"
    assert json.loads((out / "errors.json").read_text()) == {"code": "invalid_json"}
    assert not (out / "outline.json").exists() and not (out / "outline.md").exists()


def test_invalid_json_then_ok(tmp_path, sources_path):
    llm = FakeLLM(LLMResponseError("x"), good_outline())
    outline = _run(tmp_path, sources_path, llm)
    assert outline["llm"]["calls"] == 2 and outline["warnings"] == []
    assert "JSON이 아니었습니다" in llm.calls[1][1]


def test_retry_invalid_json_falls_back_to_first(tmp_path, sources_path):
    bad = good_outline()
    bad["sections"][0]["points"][1]["sources"] = []
    llm = FakeLLM(bad, LLMResponseError("x"))
    outline = _run(tmp_path, sources_path, llm)
    assert {w["code"] for w in outline["warnings"]} == {"point_no_source", "retry_invalid_json"}


def test_llm_error_aborts_without_retry(tmp_path, sources_path):
    llm = FakeLLM(LLMTruncatedError("cut"), good_outline())
    with pytest.raises(OutlineGenError) as ei:
        _run(tmp_path, sources_path, llm)
    assert isinstance(ei.value.__cause__, LLMTruncatedError)
    assert len(llm.calls) == 1
    assert json.loads((tmp_path / "out" / "errors.json").read_text())["code"] == "llm_error"


# ---------------------------------------------------------------- mock


def test_mock_is_deterministic_and_grounded(tmp_path, sources_path):
    a = run_outline(topic="보안 수칙", out_dir=tmp_path / "a", sources_path=sources_path, minutes=5, say=lambda s: None)
    run_outline(topic="보안 수칙", out_dir=tmp_path / "b", sources_path=sources_path, minutes=5, say=lambda s: None)
    for name in ("outline.json", "outline.md"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()
    assert a["warnings"] == [] and a["llm"] == {"mode": "mock", "model": "mock", "calls": 0}
    assert sum(len(s["points"]) for s in a["sections"]) == 10 and len(a["sections"]) == 3
    assert all(p["sources"] for s in a["sections"] for p in s["points"])


def test_mock_without_sources_marks_ai_knowledge(tmp_path):
    o = run_outline(topic="정보 보안 기초", out_dir=tmp_path / "o", minutes=3, say=lambda s: None)
    assert o["grounding"] == "ai_knowledge" and o["sources_ref"] is None
    assert all(p["sources"] == [] for s in o["sections"] for p in s["points"])
    md = (tmp_path / "o" / "outline.md").read_text(encoding="utf-8")
    assert "- 근거: 출처 없음(AI 지식)" in md and "[출처 없음(AI 지식)]" in md


def test_mock_strips_heading_numbers(sources):
    out = mock_outline("t", None, budget(5), sources)
    assert not any(s.title[0].isdigit() for s in out.sections)


def _sources_of(tmp_path, name: str, text: str):
    f = tmp_path / name
    f.write_text(text, encoding="utf-8")
    return load_sources(write_sources([f], tmp_path / "src", root=tmp_path))


def test_mock_with_only_short_sentences_makes_an_outline(tmp_path):
    """10자 이상 문장이 하나도 없는 자료: 예전에는 고른 문장이 비어 IndexError (2026-11-26)."""
    out = mock_outline("T", None, budget(3), _sources_of(tmp_path, "01.md", "# T\n## 개요\n가나다 라마바. 사아자 차카타."))
    assert out.sections and all(sec.points for sec in out.sections)
    assert [p.text for sec in out.sections for p in sec.points] == ["가나다 라마바.", "사아자 차카타."]
    # 번호 조각("1.")은 글자가 든 문장이 있으면 고르지 않는다
    (tmp_path / "n").mkdir()
    out = mock_outline("T", None, budget(3), _sources_of(tmp_path / "n", "01.md", "# T\n## 개요\n1. 회의 일정. 2. 장소 확인."))
    assert [p.text for sec in out.sections for p in sec.points] == ["회의 일정.", "장소 확인."]
    # 숫자뿐인 자료도 멈추지 않는다
    (tmp_path / "d").mkdir()
    out = mock_outline("T", None, budget(3), _sources_of(tmp_path / "d", "01.txt", "1\n2\n3"))
    assert out.sections and all(sec.points for sec in out.sections)


def test_mock_section_titles_of_untitled_files(tmp_path):
    """제목 없는 자료의 섹션 제목: 웹이 저장한 이름("01.txt")은 쓰지 않고 "주제 N부" (주제가 길면 "N부"), 사람이 붙인 이름은 확장자를 뺀 이름."""
    body = "회사 보안 규정은 모든 직원이 지켜야 하는 기본 원칙입니다. 비밀번호는 석 달마다 바꿉니다.\n\n" * 12
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    web = _sources_of(tmp_path / "a", "01.txt", body)
    titles = [s.title for s in mock_outline("보안", None, budget(5), web).sections]
    assert len(titles) >= 2 and titles == [f"보안 {i}부" for i in range(1, len(titles) + 1)]
    long_topic = "회사 보안 규정은 모든 직원이 지켜야 하는 기본 원칙입니다"
    long_out = mock_outline(long_topic, None, budget(5), web)
    assert [s.title for s in long_out.sections] == [f"{i}부" for i in range(1, len(titles) + 1)]
    assert long_out.objectives == ["이 자료의 핵심 내용을 말할 수 있다"]  # "1부의 핵심 내용…"은 어색하다
    named = _sources_of(tmp_path / "b", "보안규정.txt", body)
    assert {s.title for s in mock_outline("보안", None, budget(5), named).sections} == {"보안규정"}


def test_does_not_overwrite_outline_md(tmp_path, sources_path):
    run_outline(topic="t", out_dir=tmp_path / "o", sources_path=sources_path, minutes=5, say=lambda s: None)
    with pytest.raises(OutlineInputError, match="덮어쓰지"):
        run_outline(topic="t", out_dir=tmp_path / "o", sources_path=sources_path, minutes=5, say=lambda s: None)
    run_outline(topic="t", out_dir=tmp_path / "o", sources_path=sources_path, minutes=5, force=True, say=lambda s: None)


def test_bad_sources_file(tmp_path):
    p = tmp_path / "x.json"
    p.write_text('{"version": 2}')
    with pytest.raises(OutlineInputError):
        load_sources(p)


# ---------------------------------------------------------------- dry-run, real 안전장치


def test_dry_run_reports_and_writes_nothing(tmp_path, sources_path, capsys):
    rc = ol.main(["--topic", "보안 수칙", "--sources", str(sources_path), "--minutes", "5",
                  "--out", str(tmp_path / "d"), "--llm", "real", "--dry-run"])  # fmt: skip
    out = capsys.readouterr().out
    assert rc == 0 and not (tmp_path / "d").exists()
    assert "외부 호출 0회" in out and "Claude 호출 1회 (재요청 포함 최대 2회)" in out
    assert "/ 상한 80,000자" in out and "claude-sonnet-5-5" in out


def test_real_needs_confirm_when_not_tty(tmp_path, sources_path, monkeypatch):
    monkeypatch.setattr("sys.stdin.isatty", lambda: False, raising=False)
    llm = FakeLLM(good_outline())
    with pytest.raises(OutlineAborted):
        run_outline(topic="t", out_dir=tmp_path / "o", sources_path=sources_path, minutes=5, llm=llm, say=lambda s: None)
    assert llm.calls == []


def test_real_user_declines(tmp_path, sources_path):
    llm = FakeLLM(good_outline())
    with pytest.raises(OutlineAborted):
        run_outline(topic="t", out_dir=tmp_path / "o", sources_path=sources_path, minutes=5, llm=llm,
                    confirm=lambda: False, say=lambda s: None)  # fmt: skip
    assert llm.calls == []


def test_input_limit_checked_before_call(tmp_path, sources_path):
    llm = FakeLLM(good_outline())
    with pytest.raises(OutlineLimitError):
        run_outline(topic="t", out_dir=tmp_path / "o", sources_path=sources_path, minutes=5, llm=llm,
                    max_input_chars=1000, yes=True, say=lambda s: None)  # fmt: skip
    assert llm.calls == []


def test_outline_llm_raises_limits_only_here():
    s = Settings(anthropic_api_key="sk-test", _env_file=None)
    llm = make_outline_llm(s, "claude-haiku-5-5")
    assert isinstance(llm, ClaudeLLM)
    assert (llm.max_input_chars, llm.max_tokens) == (80000, 4000)
    assert (s.llm_max_input_chars, s.llm_max_tokens) == (5000, 600)  # 전체 설정은 그대로


def test_claude_path_uses_cache(tmp_path, sources_path):
    """ClaudeLLM 을 가짜 http_post 로: 두 번째 실행은 캐시에서 (호출 1회)."""
    posts = []

    def post(url, headers, body):
        posts.append(body)
        text = json.dumps(skip_uncited(good_outline(), json.loads(body)["messages"][0]["content"]), ensure_ascii=False)
        resp = {"content": [{"type": "text", "text": text}], "stop_reason": "end_turn", "usage": {"input_tokens": 5000, "output_tokens": 900}}
        return 200, json.dumps(resp).encode()

    s = Settings(anthropic_api_key="sk-test", _env_file=None)
    llm = ClaudeLLM("sk-test", max_tokens=s.llm_outline_max_tokens, max_input_chars=s.llm_outline_max_input_chars,
                    cache_dir=tmp_path / "cache", cost_log_path=tmp_path / "cost.jsonl", http_post=post)  # fmt: skip
    for name in ("a", "b"):
        run_outline(topic="보안 수칙", out_dir=tmp_path / name, sources_path=sources_path, minutes=5, llm=llm,
                    model_label="claude-haiku-5-5", yes=True, say=lambda s: None)  # fmt: skip
    assert len(posts) == 1
    assert json.loads(posts[0])["max_tokens"] == 4000
    assert (tmp_path / "a" / "outline.json").read_bytes() == (tmp_path / "b" / "outline.json").read_bytes()

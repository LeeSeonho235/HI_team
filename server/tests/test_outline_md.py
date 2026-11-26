"""pipeline.outline_md: outline.md 쓰기·읽기, apply, 승인, load_approved_outline, 규칙 점검 스크립트."""

import importlib.util
import json

import pytest

from core.config import REPO_ROOT
from pipeline.outline import content_sha256, run_outline
from pipeline.outline_md import ApplyError, OutlineNotApproved, apply_md, load_approved_outline, main, parse_md
from pipeline.sources import write_sources
from tests.test_outline import L20, L72, SAMPLES, FakeLLM, good_outline

SERVER = REPO_ROOT / "server"


@pytest.fixture(scope="module")
def sources_path(tmp_path_factory):
    return write_sources([SAMPLES / "security_rules.md", SAMPLES / "security_rules_cp949.txt"], tmp_path_factory.mktemp("src"))


@pytest.fixture
def made(tmp_path, sources_path):
    """good_outline 으로 만든 outline.json + outline.md 폴더."""
    run_outline(topic="보안 수칙", out_dir=tmp_path / "o", sources_path=sources_path, minutes=5, llm=FakeLLM(good_outline()),
                model_label="claude-haiku-5-5", yes=True, say=lambda s: None)  # fmt: skip
    return tmp_path / "o"


def _edit(md_dir, old, new):
    p = md_dir / "outline.md"
    text = p.read_text(encoding="utf-8")
    assert old in text
    p.write_text(text.replace(old, new), encoding="utf-8")


def test_md_shows_sources_next_to_points(made):
    md = (made / "outline.md").read_text(encoding="utf-8")
    assert f"- 비밀번호는 90일마다 바꾼다. [{L20}]" in md
    assert '  > security_rules.md 20줄 · 2.2 비밀번호 바꾸기와 전달: "비밀번호는 90일마다 바꾼다.' in md
    assert "- 확인: 미완료" in md and "## 1. 계정과 비밀번호" in md and "## 학습 목표" in md


def test_roundtrip_unchanged(made, sources_path):
    before = json.loads((made / "outline.json").read_text(encoding="utf-8"))
    md_before = (made / "outline.md").read_bytes()
    after = apply_md(made / "outline.md", sources_path=sources_path)
    assert content_sha256(after) == content_sha256(before)
    assert after["llm"] == before["llm"]  # 생성 정보는 이어 간다
    assert (made / "outline.md").read_bytes() == md_before


def test_apply_edits_renumbers(made, sources_path):
    _edit(made, f"- 비밀번호는 90일마다 바꾼다. [{L20}]\n", "")  # 첫 핵심 내용 지움
    _edit(made, "## 3. 전송과 신고", "## 9. 전송과 신고 (고침)")
    _edit(made, "- 대상: 신입 사원", "- 대상: 경력 입사자")
    o = apply_md(made / "outline.md", sources_path=sources_path)
    assert o["audience"] == "경력 입사자"
    assert o["sections"][0]["points"][0]["id"] == "S1.P1"
    assert o["sections"][0]["points"][0]["text"].startswith("비밀번호는 '모래톡'")
    assert o["sections"][2]["title"] == "전송과 신고 (고침)"
    assert "## 3. 전송과 신고 (고침)" in (made / "outline.md").read_text(encoding="utf-8")


def test_apply_reports_line_numbers(made, sources_path):
    _edit(made, f"- 비밀번호는 90일마다 바꾼다. [{L20}]", "- 비밀번호는 90일마다 바꾼다.\n아무 글")
    before = (made / "outline.json").read_bytes()
    with pytest.raises(ApplyError) as ei:
        apply_md(made / "outline.md", sources_path=sources_path)
    lines = (made / "outline.md").read_text(encoding="utf-8").splitlines()
    n1 = lines.index("- 비밀번호는 90일마다 바꾼다.") + 1
    assert f"outline.md:{n1}: 핵심 내용은 '- 한 문장 [조각id, …]' 형식입니다" in ei.value.messages[0]
    assert ei.value.messages[1].startswith(f"outline.md:{n1 + 1}: ")
    assert (made / "outline.json").read_bytes() == before  # 아무것도 쓰지 않음


@pytest.mark.parametrize(
    "text, msg",
    [
        ("- 주제: t\n", "첫 줄은 '# 강의 제목'"),
        ("# t\n- 주제: t\n- 분량: 5분\n- 색깔: 빨강\n## 학습 목표\n- a\n## 1. s\n- p [출처 없음(AI 지식)]\n", "머리 줄은"),
        ("# t\n- 주제: t\n- 분량: 5분\n## 학습 목표\n- a\n## 1. s\n", "이 섹션에 핵심 내용이 없습니다"),
        ("# t\n- 주제: t\n- 분량: 5분\n## 학습 목표\n- a\n## 1. s\n  - p [x]\n", "들여쓴 줄"),
        ("# t\n- 주제: t\n- 분량: 5분\n## 학습 목표\n- a\n## 1. s\n- p []\n", "대괄호 안에"),
    ],
)
def test_parse_errors(text, msg):
    _, errors = parse_md(text)
    assert any(msg in e for _, e in errors), errors


def test_view_only_lines_ignored():
    md, errors = parse_md("# t\n- 주제: t\n- 분량: 5분\n- 확인: 완료 (누구)\n<!-- c -->\n## 학습 목표\n- a\n"
                          "## 1. s\n- p [출처 없음(AI 지식)]\n  > 발췌\n  > ⚠ 경고\n")  # fmt: skip
    assert errors == []
    assert md.sections == [{"title": "s", "line": 8, "points": [{"text": "p", "sources": [], "line": 9}]}]


def test_bad_minutes_line(made, sources_path):
    _edit(made, "- 분량: 5분", "- 분량: 30분")
    with pytest.raises(ApplyError, match=r"outline.md:5: --minutes 는 2~10"):
        apply_md(made / "outline.md", sources_path=sources_path)


def test_apply_needs_same_sources(made, sources_path, tmp_path):
    with pytest.raises(ApplyError, match="--sources"):
        apply_md(made / "outline.md")
    other = write_sources([SAMPLES / "security_rules.md"], tmp_path / "other")
    with pytest.raises(ApplyError, match="sources.json 이 목차를 만들 때와 다릅니다"):
        apply_md(made / "outline.md", sources_path=other)


def test_apply_validates_and_warns(made, sources_path):
    _edit(made, "유출이 의심되면 30분 안에 내선 7700으로 알린다.", "유출이 의심되면 10분 안에 내선 7700으로 알린다.")
    o = apply_md(made / "outline.md", sources_path=sources_path)
    assert [(w["code"], w["where"]) for w in o["warnings"]] == [("point_ungrounded", "S3.P3")]
    assert "> ⚠ point_ungrounded: 인용한 조각 글에 없는 낱말: '10분'" in (made / "outline.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------- 승인


def test_approve_and_load(made, sources_path):
    o = apply_md(made / "outline.md", sources_path=sources_path, approve=True, by="선호")
    assert o["review"] == {"status": "approved", "content_sha256": content_sha256(o), "by": "선호"}
    assert "- 확인: 완료 (선호)" in (made / "outline.md").read_text(encoding="utf-8")
    assert load_approved_outline(made / "outline.json", sources_path)["title"] == o["title"]


def test_load_rejects_draft(made):
    with pytest.raises(OutlineNotApproved, match="확인되지 않은"):
        load_approved_outline(made / "outline.json")


def test_load_rejects_change_after_approval(made, sources_path):
    apply_md(made / "outline.md", sources_path=sources_path, approve=True, by="선호")
    p = made / "outline.json"
    o = json.loads(p.read_text(encoding="utf-8"))
    o["sections"][0]["points"][0]["text"] = "비밀번호는 30일마다 바꾼다."
    p.write_text(json.dumps(o, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(OutlineNotApproved, match="승인 뒤"):
        load_approved_outline(p)


def test_load_rejects_other_sources(made, sources_path, tmp_path):
    apply_md(made / "outline.md", sources_path=sources_path, approve=True, by="선호")
    other = write_sources([SAMPLES / "security_rules.md"], tmp_path / "other")
    with pytest.raises(OutlineNotApproved, match="자료와 다릅니다"):
        load_approved_outline(made / "outline.json", other)


def test_apply_without_approve_resets_to_draft(made, sources_path):
    apply_md(made / "outline.md", sources_path=sources_path, approve=True, by="선호")
    o = apply_md(made / "outline.md", sources_path=sources_path)
    assert o["review"]["status"] == "draft"


def test_approve_refused_with_unknown_id(made, sources_path):
    _edit(made, f"[{L72}]", "[sd9c7d9aa:l999:1]")
    before = (made / "outline.json").read_bytes()
    with pytest.raises(ApplyError, match="승인하지 않았습니다. 자료에 없는 조각 id: S3.P3 sd9c7d9aa:l999:1"):
        apply_md(made / "outline.md", sources_path=sources_path, approve=True, by="선호")
    assert (made / "outline.json").read_bytes() == before


def test_approve_needs_by(made, sources_path, capsys):
    rc = main(["apply", str(made / "outline.md"), "--sources", str(sources_path), "--approve"])
    assert rc == 1 and "--by" in capsys.readouterr().err


def test_cli_apply_to_other_folder(made, sources_path, tmp_path, capsys):
    rc = main(["apply", str(made / "outline.md"), "--sources", str(sources_path), "--out", str(tmp_path / "x"),
               "--approve", "--by", "선호"])  # fmt: skip
    assert rc == 0 and "확인 완료 (선호)" in capsys.readouterr().out
    load_approved_outline(tmp_path / "x" / "outline.json", sources_path)


def test_ai_knowledge_roundtrip(tmp_path):
    run_outline(topic="정보 보안 기초", out_dir=tmp_path / "o", minutes=3, say=lambda s: None)
    o = apply_md(tmp_path / "o" / "outline.md", approve=True, by="선호")
    assert o["grounding"] == "ai_knowledge" and o["warnings"] == []
    load_approved_outline(tmp_path / "o" / "outline.json")


# ---------------------------------------------------------------- 규칙 점검 스크립트


def _checker():
    spec = importlib.util.spec_from_file_location("check_outline_rules", SERVER / "scripts" / "check_outline_rules.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_rule_checker(made, sources_path, tmp_path, capsys):
    chk = _checker()
    rc = chk.main([str(made / "outline.json"), str(sources_path)])
    out = capsys.readouterr().out
    # good_outline 에는 1~4, 8 이 있고 5(MS-GUEST), 6(파쇄함), 7(승인 번호)은 없다
    assert rc == 1 and "PASS 5/8" in out
    assert "| 8 | 유출 의심 시 30분 안에 내선 7700 신고 | PASS | S3.P3 |" in out
    assert "| 5 | 방문객 기기는 게스트망 'MS-GUEST'에만 | MISSING | - |" in out
    assert "인용 조각에 없는 숫자: 없음" in out


def test_rule_checker_source_mismatch_and_numbers():
    chk = _checker()
    outline = {"sections": [{"points": [
        {"id": "S1.P1", "text": "방문객 기기는 'MS-GUEST'에만 연결한다.", "sources": ["c1"]},
        {"id": "S1.P2", "text": "유출은 40분 안에 내선 7700으로 신고한다.", "sources": ["c2"]},
    ]}]}  # fmt: skip
    chunks = {"c1": "비밀번호는 90일마다 바꾼다.", "c2": "정보 유출이 의심되면 30분 안에 내선 7700 으로 알린다."}
    rules = json.loads((SAMPLES / "expected_rules.json").read_text(encoding="utf-8"))["rules"]
    res = chk.check(outline, chunks, rules)
    by_id = {r["id"]: r["status"] for r in res["rules"]}
    assert by_id[5] == "SOURCE_MISMATCH" and by_id[8] == "MISSING"
    assert res["unsupported_numbers"] == [{"point": "S1.P2", "numbers": ["40분"]}]


def test_lock_rule_is_not_incident_rule():
    """2.3 계정 잠금(30분, 7700)은 8번 규칙(유출 신고)으로 세지 않는다."""
    chk = _checker()
    outline = {"sections": [{"points": [{"id": "S1.P1", "text": "계정이 30분 잠기면 내선 7700으로 푼다.", "sources": ["c"]}]}]}
    rules = json.loads((SAMPLES / "expected_rules.json").read_text(encoding="utf-8"))["rules"]
    res = chk.check(outline, {"c": "30분 동안 잠긴다. 내선 7700"}, rules)
    assert res["rules"][7]["status"] == "MISSING"



def test_numbered_section_named_like_the_objectives_heading_stays_a_section():
    """번호 없는 "## 학습 목표"만 학습 목표 칸이다. 문서 제목이 "학습 목표"인 섹션("## 1. 학습 목표")은 섹션으로 남는다.
    예전에는 학습 목표로 읽혀 승인할 때 그 섹션이 사라졌다 (2026-11-26)."""
    md, errors = parse_md("# 파이썬\n- 주제: 파이썬\n- 분량: 3\n\n## 학습 목표\n\n- 변수를 안다\n\n## 1. 학습 목표\n\n- 무엇을 배우나 [s1]\n\n## 2. 변수\n\n- 변수는 상자 [s2]\n")
    assert errors == []
    assert md.objectives == ["변수를 안다"]
    assert [s["title"] for s in md.sections] == ["학습 목표", "변수"]

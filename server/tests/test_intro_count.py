"""도입 항목 수 코드 보장 (outline_to_scenes.fix_intro, points_intro). 다시 부르지 않고, 프롬프트는 그대로다. 실제 API 호출 없음."""

from pipeline import outline_to_scenes as ots
from pipeline.outline_to_scenes import load_context
from tests.test_outline_to_scenes import SECTIONS, FakeLLM, S, good_response, make_outline, read_out, real, run, write_outline
from tests.test_outline_to_scenes import no_network, sources_path  # noqa: F401  (fixture)

DEVICES = SECTIONS[1]  # ("기기와 문서", 핵심 내용 4개)
ONE_SECTION = [(DEVICES[0], DEVICES[1][:3])]  # 외부 USB / 방문객 기기 / 퇴근할 때 출력물


def with_intro(intro: dict) -> dict:
    """good_response 의 도입만 바꾼다 (본문 첫 장면이 explain_lines 라 도입은 lines 가 아닌 것으로: 이웃 반복 재요청이 생기지 않게)."""
    r = good_response()
    r["scenes"][0] = intro
    return r


def test_llm_intro_with_fewer_items_is_replaced(tmp_path, sources_path):  # noqa: F811
    p = write_outline(tmp_path, make_outline(sources_path))
    llm = FakeLLM(with_intro(S("intro", [], "explain_callout", "모래시계소프트 보안 기본", ["보안 수칙을 함께 봐요"], badge="중요", tone="info")))
    real(tmp_path, p, sources_path, llm)
    scenes, plan = read_out(tmp_path)
    intro = scenes[0]
    assert intro["template"] == "explain_fanout" and intro["bullets"] == ["계정과 비밀번호", "기기와 문서"] and intro["guide"] == "preview"
    assert plan["scenes"][0]["origin"] == "rule_intro" and len(llm.calls) == 1  # 다시 부르지 않는다
    assert {"code": "intro_count_fixed", "items": 1, "sections": 2} in plan["warnings"]


def test_llm_intro_with_more_items_is_replaced(tmp_path, sources_path):  # noqa: F811
    p = write_outline(tmp_path, make_outline(sources_path))
    llm = FakeLLM(with_intro(S("intro", [], "explain_fanout", "모래시계소프트 보안 기본", ["계정과 비밀번호", "기기와 문서", "보안 수칙"], hub="보안 수칙")))
    real(tmp_path, p, sources_path, llm)
    scenes, plan = read_out(tmp_path)
    assert scenes[0]["bullets"] == ["계정과 비밀번호", "기기와 문서"] and plan["scenes"][0]["origin"] == "rule_intro"
    assert len(llm.calls) == 1


def test_llm_intro_with_matching_items_is_kept(tmp_path, sources_path):  # noqa: F811
    p = write_outline(tmp_path, make_outline(sources_path))
    llm = FakeLLM(good_response())
    real(tmp_path, p, sources_path, llm)
    scenes, plan = read_out(tmp_path)
    assert scenes[0]["hub"] == "보안 수칙" and plan["scenes"][0]["origin"] == "llm"
    assert "intro_count_fixed" not in [w["code"] for w in plan["warnings"]]


def test_point_subject():
    assert ots.point_subject("외부 USB는 보안팀의 노란 스티커가 붙은 것만 꽂는다") == "외부 USB"
    assert ots.point_subject("퇴근할 때 출력물은 파쇄함 B에 넣는다") == "퇴근할 때 출력물"
    assert ots.point_subject("정보 유출이 의심되면 30분 안에 신고한다") is None  # 앞 네 낱말 안에 주제어 없음
    assert ots.point_subject("할 수 있는 일을 한다") is None
    assert ots.point_subject("회의를 짧게 줄이는 것만큼 중요한 것이 있다") is None  # 꾸밈말·동사구는 주제어가 아니다
    assert ots.point_subject("소비자는 절약 비율을 함께 고려함.") == "소비자"


def test_one_section_mock_intro_shows_point_subjects(tmp_path):
    p = write_outline(tmp_path, make_outline(None, sections=ONE_SECTION))
    run(tmp_path, p, None)
    scenes, plan = read_out(tmp_path)
    intro = scenes[0]
    assert intro["template"] == "explain_fanout" and intro["bullets"] == ["외부 USB", "방문객 기기", "퇴근할 때 출력물"]
    assert intro["hub"] == "모래시계소프트 정보 보안 수칙" and "guide" not in intro  # 섹션 제목 목록이 아니라 preview 아님
    assert intro["target_chars"] == ots.INTRO_TARGET_CHARS[3]  # 항목마다 한 문장이 들어갈 만큼


def test_one_section_llm_intro_is_replaced_by_point_subjects(tmp_path):
    p = write_outline(tmp_path, make_outline(None, sections=ONE_SECTION))
    resp = {"scenes": [
        S("intro", [], "explain_lines", "기기와 문서 규칙", ["기기와 문서"]),
        S("body", ["S1.P1"], "explain_callout", "외부 USB", ["노란 스티커가 붙은 USB만 꽂아요"], badge="주의", tone="warn"),
        S("body", ["S1.P2"], "explain_fanout", "방문객 기기", ["MS-GUEST"], hub="방문객"),
        S("body", ["S1.P3"], "explain_flow", "퇴근할 때", ["출력물 모으기", "파쇄함 B에 넣기"]),
        S("outro", [], "explain_lines", "오늘의 정리", ["기기와 문서 규칙을 말할 수 있다"]),
    ]}  # fmt: skip
    llm = FakeLLM(resp, resp)
    real(tmp_path, p, None, llm)
    scenes, plan = read_out(tmp_path)
    assert scenes[0]["bullets"] == ["외부 USB", "방문객 기기", "퇴근할 때 출력물"] and plan["scenes"][0]["origin"] == "rule_intro"
    assert scenes[0]["title"] == "기기와 문서 규칙"  # LLM 도입 제목을 이어 쓴다
    assert "intro_count_fixed" not in [w["code"] for w in plan["warnings"]]


def test_one_section_single_point_keeps_current_intro(tmp_path):
    p = write_outline(tmp_path, make_outline(None, sections=[(DEVICES[0], DEVICES[1][:1])]))
    run(tmp_path, p, None)
    scenes, _ = read_out(tmp_path)
    assert scenes[0]["template"] == "explain_lines" and scenes[0]["bullets"] == ["기기와 문서"]  # 지금과 같다


def test_one_section_without_subject_keeps_current_intro(tmp_path):
    p = write_outline(tmp_path, make_outline(None, sections=[(DEVICES[0], DEVICES[1][2:4])]))  # "정보 유출이 ..." 은 주제어가 없다
    run(tmp_path, p, None)
    scenes, _ = read_out(tmp_path)
    assert scenes[0]["bullets"] == ["기기와 문서"]


def test_one_section_too_many_points_keeps_current_intro(tmp_path):
    pts = [(f"항목{k}은 규칙{k}을 따른다", []) for k in range(1, 6)]
    ctx = load_context(write_outline(tmp_path, make_outline(None, sections=[("규칙", pts)])), None)
    assert ots.points_intro(ctx) is None  # 5개 이상은 자르지 않고 지금 방식


def test_long_subject_falls_back_to_lines_not_cut(tmp_path):
    long = "아주아주긴이름의사내보안점검도구모음"  # explain_fanout 항목 한 줄에 안 들어간다
    pts = [(f"{long}는 매주 실행한다", []), ("외부 USB는 노란 스티커가 붙은 것만 쓴다", [])]
    ctx = load_context(write_outline(tmp_path, make_outline(None, sections=[("점검", pts)])), None)
    sc = ots.points_intro(ctx)
    assert sc["template"] == "explain_lines" and sc["bullets"] == [long, "외부 USB"]  # 잘라내지 않는다


def test_five_sections_are_not_forced(tmp_path):
    secs = [(f"섹션 {k}", [(f"핵심{k}은 내용{k}이다", [])]) for k in range(1, 6)]
    ctx = load_context(write_outline(tmp_path, make_outline(None, sections=secs)), None)
    slot = ots.Slot("intro", [], scene={"title": "t", "template": "explain_lines", "bullets": ["섹션 1", "섹션 2", "섹션 3", "섹션 4"]})
    warnings: list[dict] = []
    ots.fix_intro(ctx, slot, warnings)
    assert slot.scene["bullets"] == ["섹션 1", "섹션 2", "섹션 3", "섹션 4"] and not warnings  # 템플릿 한도(4개) 때문에 그대로

"""서버 2: PPT 경로에서 설명형 장면 고르기(--style explainer), 아이콘 자동 선택, 강의 하나에 색 하나. 실제 호출 없음."""

import json
import socket
import urllib.request
from pathlib import Path

import pytest

from media import icon_pick
from media import text_budget as tb
from media.explainer import icon_names
from pipeline import slides_to_scenes as s2s
from pipeline.deck_to_video import DeckAborted, run_deck_to_video
from pipeline.script_gen import validate_slides
from providers.llm.claude import LLMError

REPO = Path(__file__).resolve().parents[2]
GOOD = REPO / "samples" / "good_deck.pptx"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("테스트에서 실제 네트워크 접근 시도")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)


def _el(x, y, paras, w=1600, h=80):
    return {"type": "text", "box": [x, y, w, h], "paragraphs": paras, "text": "\n".join(p["text"] for p in paras)}


def _p(text, kind=None):
    return {"text": text, "level": 0, "bullet": kind is not None, "bullet_kind": kind, "font_pt": 28}


def slide(index, title, bullets=None, columns=None, plain=None):
    els = [_el(160, 100, [_p(title)])]
    if bullets:
        els.append(_el(160, 300, [_p(b, "char") for b in bullets], h=500))
    if columns:
        els.extend(_el(160 + i * 560, 300, [_p(c)], w=480) for i, c in enumerate(columns))
    if plain:
        els.append(_el(160, 300, [_p(t) for t in plain], h=500))
    return {"index": index, "notes": "", "elements": els, "stats": {}}


COVER = {"index": 1, "notes": "", "elements": [_el(160, 400, [_p("API 이해하기")])], "stats": {}}
TAIL = slide(99, "꼬리 슬라이드", plain=["꼬리의 첫 문장입니다. 꼬리의 둘째 문장입니다."])


def convert(slides, style="explainer"):
    deck = {"slides": [COVER, *slides, TAIL]}
    outcomes, scenes = s2s.convert_deck(json.loads(json.dumps(deck)), s2s.Chooser(), None, style)
    plan = s2s.build_plan(outcomes, scenes, {"model": "mock", "calls": 0, "eligible": 0}, style)
    return scenes, plan


def rows(plan):
    out = {}
    for e in plan["slides"]:
        for j, i in enumerate(e.get("scene_indexes", [])):
            out[i] = {k: e[k][j] for k in ("explainer_from", "explainer_rejects", "icons", "icon_source")}
    return out


# ---------------------------------------------------------------- classic 보호


def test_classic_default_is_unchanged_and_has_no_explainer_keys():
    slides = [slide(2, "구성 요소", columns=["클라이언트", "서버", "데이터베이스"]), slide(3, "핵심 정리", bullets=["가", "나다라"])]
    default_scenes, default_plan = convert(slides, style="classic")
    outcomes, scenes = s2s.convert_deck(json.loads(json.dumps({"slides": [COVER, *slides, TAIL]})), s2s.Chooser())
    assert scenes == default_scenes
    assert s2s.build_plan(outcomes, scenes, {"model": "mock", "calls": 0, "eligible": 0}) == default_plan
    assert "style" not in default_plan and "explainer" not in default_plan["constants"]
    assert "explainer" not in default_plan["summary"]
    assert all("explainer_from" not in e and "icons" not in e for e in default_plan["slides"])
    assert {sc["theme"] for sc in default_scenes} >= {"burgundy"}


def test_unknown_style_is_refused():
    with pytest.raises(s2s.SlidesInputError):
        s2s.convert_deck({"slides": [COVER]}, s2s.Chooser(), None, "fancy")


# ---------------------------------------------------------------- 템플릿 옮기기


def test_title_bullets_become_lines_with_unshortened_originals():
    long = "프로그램끼리 정해진 규칙대로 데이터를 주고받는 창구"  # 15자 넘음: classic 은 줄인다
    scenes, plan = convert([slide(2, "API는 무엇일까", bullets=[long, "사람이 아니라 프로그램이 쓰는 통로"])])
    sc = scenes[1]
    assert sc["template"] == "explain_lines" and sc["bullets"][0] == long
    assert rows(plan)[1]["explainer_from"] == "title_bullets"
    assert not any(e["scene"] == 0 for e in plan["slides"][1]["shortened_keywords"])  # 설명형 씬은 줄인 기록이 없다
    validate_slides({"scenes": scenes})


def test_cards_become_fanout_with_title_hub():
    scenes, plan = convert([slide(2, "요청 구성", columns=["메서드", "주소", "인증 키"])])
    sc = scenes[1]
    assert sc["template"] == "explain_fanout" and sc["hub"] == "요청 구성" and sc["bullets"] == ["메서드", "주소", "인증 키"]
    assert list(sc)[:6] == ["section", "title", "template", "bullets", "hub", "icons"]


def test_cards_with_long_title_fall_back_to_lines_and_record_hub_code():
    title = "애플리케이션프로그래밍인터페이스 구성"  # 띄어쓰기 없는 긴 덩어리: 중심 상자에서 단어 중간이 끊긴다
    assert tb.title_fits(title) and not tb.hub_step(title)["ok"]
    scenes, plan = convert([slide(2, title, columns=["메서드", "주소", "인증 키"])])
    assert scenes[1]["template"] == "explain_lines" and "hub" not in scenes[1]
    assert rows(plan)[1]["explainer_rejects"] == ["hub_too_long"]


def test_steps_become_flow_without_number_prefix():
    scenes, plan = convert([slide(2, "요청 흐름", bullets=["1. 요청 보내기", "2. 서버 처리", "3. 응답 받기"])])
    assert scenes[1]["template"] == "explain_flow" and scenes[1]["bullets"] == ["요청 보내기", "서버 처리", "응답 받기"]
    assert rows(plan)[1]["explainer_from"] == "steps"


def test_definition_becomes_one_line_with_term_mark():
    scenes, plan = convert([slide(2, "용어", plain=["API: 프로그램끼리 정해진 규칙대로 주고받는 창구"])])
    sc = scenes[1]
    assert rows(plan)[1]["explainer_from"] == "definition"
    assert sc["template"] == "explain_lines" and sc["bullets"] == ["API: 프로그램끼리 정해진 규칙대로 주고받는 창구"]
    assert sc["marks"] == ["API"]


@pytest.mark.parametrize(("title", "badge", "tone"), [("한 문장", "핵심", "info"), ("주의할 점", "주의", "warn")])
def test_big_statement_becomes_callout_with_fixed_badge(title, badge, tone):
    filler = slide(2, "앞 슬라이드", bullets=["어두운 표지와 떨어지게", "한 장을 둔다"])  # 표지 옆이면 classic swap_dark 가 바꾼다
    scenes, plan = convert([filler, slide(3, title, plain=["API 키는 비밀번호처럼 다뤄야 한다."])])
    sc = scenes[2]
    assert rows(plan)[2]["explainer_from"] == "big_statement"
    assert sc["template"] == "explain_callout" and sc["badge"] == badge and sc["tone"] == tone
    assert sc["bullets"] == ["API 키는 비밀번호처럼 다뤄야 한다."]


def test_too_long_stays_classic_with_reason_code_and_no_cut():
    long = ["첫 번째 항목은 화면 한 줄에 다 들어가지 않을 만큼 일부러 아주 길게 쓴 설명 문장입니다 정말 길어요 그렇죠",
            "두 번째 항목도 화면 한 줄에 다 들어가지 않을 만큼 일부러 아주 길게 쓴 설명 문장입니다 정말 길어요 그렇죠",
            "세 번째 항목도 화면 한 줄에 다 들어가지 않을 만큼 일부러 아주 길게 쓴 설명 문장입니다 정말 길어요 그렇죠",
            "네 번째 항목도 화면 한 줄에 다 들어가지 않을 만큼 일부러 아주 길게 쓴 설명 문장입니다 정말 길어요 그렇죠"]  # fmt: skip
    assert not tb.lines_step(long)["ok"]
    classic, _ = convert([slide(2, "긴 글", bullets=long)], style="classic")
    scenes, plan = convert([slide(2, "긴 글", bullets=long)])
    assert scenes[1]["template"] == classic[1]["template"] == "title_bullets"
    assert scenes[1]["bullets"] == classic[1]["bullets"]  # classic 결과 그대로 (설명형을 위해 자르지 않는다)
    assert rows(plan)[1]["explainer_rejects"] == ["lines_too_long"]
    assert plan["summary"]["explainer"]["classic_reasons"]["lines_too_long"] == 1


def test_one_theme_for_whole_lecture_including_cover_and_divider():
    scenes, plan = convert([slide(2, "구간 나누기"), slide(3, "요청 구성", columns=["메서드", "주소", "인증 키"])])
    assert scenes[0]["template"] == scenes[1]["template"] == "section_title"
    assert {sc["theme"] for sc in scenes} == {"navy"}
    assert plan["summary"]["explainer"]["classic_reasons"]["section_title_kept"] == 2


def test_explainer_run_of_three_is_broken_within_candidates():
    s = [slide(i, f"제목 {i}", bullets=[f"첫 항목 {i}번", f"둘째 항목 {i}번"]) for i in range(2, 5)]
    scenes, plan = convert(s)
    body = [sc["template"] for sc in scenes[1:4]]
    assert "explain_fanout" in body and "explain_lines" in body
    assert any(r["explainer_from"] for r in rows(plan).values())
    assert not [w for w in plan["warnings"] if w.get("template") in ("explain_lines", "explain_fanout")]


def test_plan_has_codes_and_icon_names_only():
    scenes, plan = convert([slide(2, "요청 구성", columns=["결제 수단", "주소", "인증 키"])])
    r = rows(plan)[1]
    assert r["icons"] == ["credit-card", None, None] and r["icon_source"] == "rule"
    assert plan["style"] == "explainer" and plan["constants"]["explainer"]["theme"] == "navy"
    blob = json.dumps(plan, ensure_ascii=False)
    assert "결제 수단" not in blob and "요청 구성" not in blob  # 본문·제목 없음


# ---------------------------------------------------------------- 아이콘 규칙


@pytest.mark.parametrize(("text", "icon"), [
    ("결제 수단", "credit-card"),
    ("키는 비밀번호", "key-round"),
    ("사람들", "users"),  # 긴 뜻이 안에 든 짧은 뜻을 이긴다
    ("데이터베이스와 서버", None),  # 둘 다 맞으면 확실하지 않다
    ("공개 금지 — 코드·문서에 붙여 넣지 않기", None),  # 설명 부분의 낱말은 보지 않는다
    ("상태 코드", None),  # 뜻이 넓은 낱말
    ("옆 터미널로", None),
    ("서버(server)", "server"),
    ("API", None),
])  # fmt: skip
def test_rule_icon(text, icon):
    assert icon_pick.rule_icon(text) == icon


def test_rule_icons_are_always_in_catalog():
    names = icon_names()
    for name, kos in icon_pick.catalog():
        for ko in kos:
            got = icon_pick.rule_icon(ko)
            assert got is None or got in names


# ---------------------------------------------------------------- 아이콘 LLM (가짜)


class FakeIconLLM:
    max_input_chars = None

    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.calls, self.prompts = answer, error, 0, []

    def generate_json(self, system, prompt, schema, images=None):
        self.calls += 1
        self.prompts.append((system, prompt))
        if self.error:
            raise self.error
        return schema.model_validate(self.answer)


def _write_deck(tmp_path, slides):
    p = tmp_path / "slides.json"
    p.write_text(json.dumps({"slides": [COVER, *slides, TAIL]}, ensure_ascii=False), encoding="utf-8")
    return p


def test_llm_icons_one_call_per_deck_and_outside_names_become_null(tmp_path):
    src = _write_deck(tmp_path, [slide(2, "요청 구성", columns=["메서드", "주소", "인증 키"]),
                                 slide(3, "응답", bullets=["상태 코드", "데이터"])])  # fmt: skip
    answer = {"icons": [{"id": "2.1", "icon": "settings"}, {"id": "2.2", "icon": "link"}, {"id": "2.3", "icon": "key"},
                        {"id": "3.1", "icon": "made-up-icon"}, {"id": "3.2", "icon": None}]}  # fmt: skip
    llm = FakeIconLLM(answer)
    plan = s2s.run_slides_to_scenes(src, tmp_path / "out", llm=None, model_label="mock", max_calls=None,
                                    say=lambda m: None, style="explainer", icon_llm=llm)  # fmt: skip
    assert llm.calls == 1
    system, prompt = llm.prompts[0]
    assert "null 이 낫습니다" in system and "credit-card 결제" in system and "2.1 | 요청 구성 | 메서드" in prompt
    scenes = json.loads((tmp_path / "out" / "scenes_input.json").read_text(encoding="utf-8"))["scenes"]
    assert scenes[1]["icons"] == ["settings", "link", "key"] and scenes[2]["icons"] == [None, None]
    assert plan["llm"]["icon_calls"] == 1 and plan["llm"]["icon_outside_catalog"] == 1
    assert rows(plan)[1]["icon_source"] == "llm" and rows(plan)[1]["icons"] == ["settings", "link", "key"]


def test_llm_icon_failure_keeps_rule_icons(tmp_path):
    src = _write_deck(tmp_path, [slide(2, "결제", columns=["결제 수단", "주소", "인증 키"])])
    plan = s2s.run_slides_to_scenes(src, tmp_path / "out", llm=None, model_label="mock", max_calls=None,
                                    say=lambda m: None, style="explainer", icon_llm=FakeIconLLM(error=LLMError("boom")))  # fmt: skip
    assert rows(plan)[1]["icon_source"] == "rule_fallback" and rows(plan)[1]["icons"] == ["credit-card", None, None]
    assert plan["llm"]["icon_fallback"] is True


# ---------------------------------------------------------------- deck_to_video


def test_deck_dry_run_explainer_reports_rows_and_icon_call(tmp_path):
    res = run_deck_to_video(GOOD, tmp_path / "out", dry_run=True, style="explainer", llm_mode="real", say=lambda m: None)
    assert res["style"] == "explainer" and res["explainer"]["explainer_scenes"] == 6  # 6번 표 슬라이드도 글 칸 표(explain_table)
    assert res["estimate"]["llm"]["icon_calls"] == 1
    assert res["estimate"]["llm"]["min_calls"] == res["estimate"]["scenes"] + 1
    assert [r["from"] for r in res["scenes"]][:2] == ["section_title", "cards"]


def test_deck_classic_dry_run_has_no_icon_calls(tmp_path):
    res = run_deck_to_video(GOOD, tmp_path / "out", dry_run=True, llm_mode="real", say=lambda m: None)
    assert "icon_calls" not in res["estimate"]["llm"] and "style" not in res


def test_deck_explainer_real_confirm_no_makes_zero_icon_calls(tmp_path):
    llm = FakeIconLLM({"icons": []})
    with pytest.raises(DeckAborted):
        run_deck_to_video(GOOD, tmp_path / "out", style="explainer", llm_mode="real", llm=llm, confirm=lambda est: False,
                          say=lambda m: None)  # fmt: skip
    assert llm.calls == 0


def test_bad_style_is_refused_before_any_stage(tmp_path):
    from pipeline.deck_to_video import DeckParamError

    with pytest.raises(DeckParamError):
        run_deck_to_video(GOOD, tmp_path / "out", style="fancy", say=lambda m: None)
    assert not (tmp_path / "out").exists()

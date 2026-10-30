"""반복 글(푸터, 쪽 번호)과 제목 중복을 본문에서 빼는 규칙. 합성 slides.json 만 쓴다. 실제 호출 없음.

규칙: (1) 같은 글(숫자열은 #으로 치환)이 거의 같은 위치에 3장 이상 나오는 아래쪽 띠의 짧은 글은 `repeated_footer`로 제외,
(2) 본문 문단이 제목과 같거나 제목 앞부분이면 `title_duplicate_removed`로 제외. 둘 다 plan.json 에는 코드와 개수만 남는다.
"""

import json
import socket
import urllib.request

import pytest

from pipeline import slides_to_scenes as s2s


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("테스트에서 실제 네트워크 접근 시도")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)


FOOT_Y = 982  # 1080 높이에서 아래쪽 띠 (세로 중심 1001 >= 918)


def tx(text, y, x=128, pt=None, bullet=False, w=400, h=38):
    return {
        "type": "text", "name": "t", "box": [x, y, w, h], "text": text,
        "paragraphs": [{"text": text, "level": 0, "bullet": bullet, "font_pt": pt}],
    }  # fmt: skip


def slide(n, *elements):
    return {"index": n, "notes": "", "elements": list(elements), "stats": {"empty_shape_count": 0}}


def foot(text, x=78, y=FOOT_Y):
    return tx(text, y, x=x, pt=12, w=1714)


def bullets_slide(n, title, items, *extra):
    """제목 + 글머리 목록 한 요소 + 추가 요소."""
    lst = {
        "type": "text", "name": "t", "box": [128, 300, 800, 300], "text": "\n".join(items),
        "paragraphs": [{"text": t, "level": 0, "bullet": True, "font_pt": 20} for t in items],
    }  # fmt: skip
    return slide(n, tx(title, 100, pt=36), lst, *extra)


def cover():
    return slide(1, tx("표지 제목", 300, pt=60))


def convert(*slides):
    outcomes, scenes = s2s.convert_deck({"slides": list(slides)}, s2s.Chooser())
    return outcomes, scenes


def plan_of(outcomes, scenes):
    return s2s.build_plan(outcomes, scenes, {"model": "mock", "calls": 0, "eligible": 0})


def codes(outcome):
    return {w["code"]: w.get("count") for w in outcome.warnings}


def all_bullets(scenes):
    return [b for sc in scenes for b in sc["bullets"]]


def three_pages(footer_for=lambda n: f"덱 이름 · {n:02d}", pages=(2, 3, 4)):
    return [bullets_slide(n, f"제목 {n}번", [f"항목 {n}-가", f"항목 {n}-나"], foot(footer_for(n))) for n in pages]


# ---------------------------------------------------------------- 키 정규화


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("API 이해하기 · 02", "API 이해하기 · #"),
        ("API 이해하기 · 09", "API 이해하기 · #"),
        ("2 / 10", "# / #"),
        ("- 2 -", "- # -"),
        ("02", "#"),
        ("85%", None),  # 본문 숫자: 글자도 쪽 번호 꼴도 아니다
        ("3.5", None),
        ("SECTION 2 · 이름", None),  # 섹션 라벨은 대상이 아니다
        ("가" * 41, None),  # 40자 초과
    ],
)
def test_footer_key(text, key):
    assert s2s.footer_key(text) == key
    assert s2s.footer_key("가" * 40) == "가" * 40  # 40자는 후보


# ---------------------------------------------------------------- 반복 글


def test_digit_only_difference_over_three_slides_is_removed():
    outcomes, scenes = convert(cover(), *three_pages())
    for oc in outcomes[1:]:
        assert codes(oc)["repeated_footer"] == 1
    assert not any("덱 이름" in b for b in all_bullets(scenes))
    assert not any("덱 이름" in sc["source_text"] for sc in scenes)
    assert [sc["bullets"] for sc in scenes[1:]] == [[f"항목 {n}-가", f"항목 {n}-나"] for n in (2, 3, 4)]


def test_two_slides_stay_below_threshold():
    s = three_pages(pages=(2, 3))
    s.append(bullets_slide(4, "제목 4번", ["항목 4-가", "항목 4-나"]))  # 푸터 없음
    outcomes, scenes = convert(cover(), *s)
    assert all("repeated_footer" not in codes(oc) for oc in outcomes)
    # 푸터가 글머리가 아닌 별도 요소라 항목으로 끼어든다 (옛 동작 유지): 2장 모두 푸터가 본문에 남는다
    assert sum("덱 이름" in " ".join(sc["bullets"]) + sc["source_text"] for sc in scenes) == 2


def test_identical_phrase_over_three_slides_is_removed():
    outcomes, scenes = convert(cover(), *three_pages(footer_for=lambda n: "© 회사 이름"))
    assert [codes(oc).get("repeated_footer") for oc in outcomes[1:]] == [1, 1, 1]
    assert not any("회사" in b for b in all_bullets(scenes))


def test_same_phrase_at_different_positions_is_kept():
    s = [
        bullets_slide(2, "제목 2번", ["항목 가", "항목 나"], foot("© 회사 이름", x=78)),
        bullets_slide(3, "제목 3번", ["항목 가", "항목 나"], foot("© 회사 이름", x=500)),  # 24px 넘게 다른 위치
        bullets_slide(4, "제목 4번", ["항목 가", "항목 나"], foot("© 회사 이름", x=900)),
    ]
    outcomes, _ = convert(cover(), *s)
    assert all("repeated_footer" not in codes(oc) for oc in outcomes)


def test_position_within_tolerance_counts_as_same():
    s = [
        bullets_slide(n, f"제목 {n}번", ["항목 가", "항목 나"], foot("© 회사 이름", x=78 + d, y=FOOT_Y + d))
        for n, d in ((2, 0), (3, 10), (4, s2s.FOOTER_POS_TOL_PX))
    ]
    outcomes, _ = convert(cover(), *s)
    assert [codes(oc).get("repeated_footer") for oc in outcomes[1:]] == [1, 1, 1]


def test_repeated_text_outside_the_bottom_band_is_kept():
    """같은 위치에 반복돼도 본문 한가운데(통계 값, 제목 줄)는 푸터가 아니다."""
    s = [slide(n, tx(f"예제 {n}", 100, pt=36), tx(f"{n * 10}분 소요", 500, pt=20, bullet=True)) for n in (2, 3, 4)]
    outcomes, scenes = convert(cover(), *s)
    assert all("repeated_footer" not in codes(oc) for oc in outcomes)
    assert [sc["title"] for sc in scenes[1:]] == ["예제 2", "예제 3", "예제 4"]  # 제목은 그대로 남는다


def test_section_label_is_never_a_footer():
    s = [
        slide(n, tx("SECTION 1 · 소개", FOOT_Y, pt=10), tx(f"제목 {n}번", 100, pt=36), tx("항목 가", 300, pt=20, bullet=True))
        for n in (2, 3, 4)
    ]
    outcomes, _ = convert(cover(), *s)
    assert all("repeated_footer" not in codes(oc) for oc in outcomes)


def test_plan_has_only_code_and_count_not_text():
    outcomes, scenes = convert(cover(), *three_pages())
    plan = json.dumps(plan_of(outcomes, scenes), ensure_ascii=False)
    assert "repeated_footer" in plan and "덱 이름" not in plan
    entry = next(w for sl in plan_of(outcomes, scenes)["slides"] for w in sl["warnings"] if w["code"] == "repeated_footer")
    assert set(entry) == {"code", "count"}


def test_repeated_footer_on_cover_is_not_counted_as_cover_text():
    """표지에도 푸터가 있으면 표지 글 요소 수(5개 이하)와 title 판정에 들어가지 않는다."""
    c = slide(1, tx("표지 제목", 300, pt=60), foot("덱 이름 · 01"))
    outcomes, scenes = convert(c, *three_pages(pages=(2, 3, 4)))
    assert scenes[0]["title"] == "표지 제목" and scenes[0]["source_text"] == ""
    assert codes(outcomes[0])["repeated_footer"] == 1


# ---------------------------------------------------------------- 제목 중복


def test_item_equal_to_title_is_removed():
    outcomes, scenes = convert(cover(), bullets_slide(2, "API란 무엇인가요?", ["API란 무엇인가요?", "둘째 항목", "셋째 항목"]))
    assert scenes[1]["bullets"] == ["둘째 항목", "셋째 항목"]
    assert codes(outcomes[1])["title_duplicate_removed"] == 1


def test_item_that_is_a_title_prefix_is_removed_including_15_char_cut():
    title = "아주 긴 제목이라서 열다섯 글자를 넘어갑니다"
    cut = title[:15].strip()
    assert len(cut) <= 15 and title.startswith(cut)
    outcomes, scenes = convert(cover(), bullets_slide(2, title, [cut, "둘째 항목", "셋째 항목"]))
    assert scenes[1]["bullets"] == ["둘째 항목", "셋째 항목"]
    assert codes(outcomes[1])["title_duplicate_removed"] == 1


def test_item_that_only_partly_overlaps_the_title_is_kept():
    title = "클라이언트와 서버"
    items = ["클라이언트가 요청합니다", "서버와 클라이언트", "클라이언트와 서버의 차이"]  # 제목의 부분 문자열이거나 제목을 포함해도 앞부분이 아니다
    outcomes, scenes = convert(cover(), bullets_slide(2, title, items))
    assert len(scenes[1]["bullets"]) == 3
    assert "title_duplicate_removed" not in codes(outcomes[1])


def test_short_prefix_of_the_title_is_kept():
    """제목 앞 두세 글자와 같은 짧은 항목(약어 등)은 중복이 아니다 (TITLE_PREFIX_MIN_CHARS 미만)."""
    outcomes, scenes = convert(cover(), bullets_slide(2, "API란 무엇인가요?", ["API", "둘째 항목", "셋째 항목"]))
    assert scenes[1]["bullets"][0] == "API"
    assert "title_duplicate_removed" not in codes(outcomes[1])


def eyebrow_slide(n=2, eyebrow_pt=13, title_pt=36):
    """api_adult 꼴: 위치상 첫 요소는 작은 소제목, 진짜 제목(큰 글씨)은 그 바로 아래, 카드 3개."""
    cards = [
        tx(h, 360, x=x, pt=20) for h, x in (("카드 하나", 177), ("카드 둘", 742), ("카드 셋", 1307))
    ]
    return slide(n, tx("01 · 정의", 128, pt=eyebrow_pt), tx("API란 무엇인가요?", 180, pt=title_pt), *cards)


def test_screen_title_under_a_small_eyebrow_becomes_the_scene_title():
    """진짜 제목이 씬 title 이 되고 본문에서는 빠진다. section 은 위치상 첫 글(소제목)을 그대로 쓴다 (강의 묶기 유지)."""
    s = eyebrow_slide()
    outcomes, scenes = convert(cover(), s, bullets_slide(3, "다음 제목", ["항목 가", "항목 나"]))  # 마지막 슬라이드는 checklist 로 승격되므로 뒤에 하나 더
    assert scenes[1]["title"] == "API란 무엇인가요?"
    assert scenes[1]["section"] == "01 · 정의"
    assert scenes[1]["bullets"] == ["카드 하나", "카드 둘", "카드 셋"] and scenes[1]["template"] == "cards"
    assert codes(outcomes[1])["title_duplicate_removed"] == 1
    assert codes(outcomes[1])["eyebrow_title_replaced"] == 1


def test_small_size_gap_keeps_the_top_text_as_title():
    """크기 차이가 EYEBROW_FONT_RATIO(1.5배) 미만이면 소제목으로 보지 않는다."""
    outcomes, scenes = convert(cover(), eyebrow_slide(eyebrow_pt=30, title_pt=36), bullets_slide(3, "다음 제목", ["항목 가", "항목 나"]))
    assert scenes[1]["title"] == "01 · 정의"
    assert "eyebrow_title_replaced" not in codes(outcomes[1])


def test_explainer_uses_the_screen_title():
    """설명형에서도 진짜 제목이 쓰인다 (fanout 가운데 상자에 작은 소제목이 나오던 문제)."""
    _, scenes = s2s.convert_deck(
        {"slides": [cover(), eyebrow_slide(), bullets_slide(3, "다음 제목", ["항목 가", "항목 나"])]}, s2s.Chooser(), style="explainer"
    )
    assert scenes[1]["template"] == "explain_fanout"
    assert scenes[1]["title"] == scenes[1]["hub"] == "API란 무엇인가요?"


def test_big_first_body_element_is_kept_when_title_is_not_small():
    """통계 숫자처럼 큰 요소가 제목 바로 아래에 있어도, 제목이 소제목 크기가 아니면 화면 제목으로 보지 않는다."""
    s = slide(2, tx("매출 현황", 100, pt=36), tx("이번 분기 매출 성장", 200, pt=48), tx("항목 가", 400, pt=20, bullet=True))
    outcomes, scenes = convert(cover(), s)
    assert "title_duplicate_removed" not in codes(outcomes[1])
    assert "이번 분기 매출 성장" in scenes[1]["source_text"]  # 글머리가 아닌 요소라 source_text 로 남는다 (지워지지 않는다)


def test_unknown_font_size_never_triggers_screen_title():
    s = slide(2, tx("01 · 정의", 128), tx("API란 무엇인가요?", 180), tx("항목 가", 400, bullet=True))
    outcomes, scenes = convert(cover(), s)
    assert "title_duplicate_removed" not in codes(outcomes[1])
    assert "eyebrow_title_replaced" not in codes(outcomes[1]) and scenes[1]["title"] == "01 · 정의"


# ---------------------------------------------------------------- 제외 뒤 항목이 1개 이하일 때


def test_footer_only_body_becomes_a_divider_scene():
    """푸터와 제목 중복만 남은 슬라이드는 본문이 없는 것이므로 구분 씬(section_title)이 된다 (건너뛰지 않는다)."""
    s = [slide(n, tx(f"제목 {n}번", 100, pt=36), foot(f"덱 이름 · {n:02d}")) for n in (2, 3)]
    s += [bullets_slide(4, "제목 4번", ["항목 가", "항목 나"], foot("덱 이름 · 04")), bullets_slide(5, "제목 5번", ["항목 다", "항목 라"])]
    outcomes, scenes = convert(cover(), *s)
    assert [oc.action for oc in outcomes] == ["converted"] * 5
    assert [sc["template"] for sc in scenes[:3]] == ["section_title"] * 3 and scenes[1]["bullets"] == []
    assert codes(outcomes[1])["repeated_footer"] == 1


def test_title_duplicate_only_body_becomes_a_divider_scene():
    s = [slide(2, tx("개요", 100, pt=36), tx("개요", 300, pt=20, bullet=True)), bullets_slide(3, "다음", ["항목 가", "항목 나"])]
    outcomes, scenes = convert(cover(), *s)
    assert scenes[1]["template"] == "section_title" and scenes[1]["bullets"] == []
    assert codes(outcomes[1])["title_duplicate_removed"] == 1


def test_single_remaining_item_stays_a_one_bullet_scene():
    outcomes, scenes = convert(cover(), bullets_slide(2, "제목 하나", ["제목 하나", "남은 항목입니다"]))
    assert outcomes[1].action == "converted"
    assert scenes[1]["template"] == "title_bullets" and scenes[1]["bullets"] == ["남은 항목입니다"]


def test_single_remaining_sentence_can_be_a_big_statement():
    # 표지(어두운 배경) 바로 옆에는 big_statement 를 두지 않으므로(swap_dark) 본문 슬라이드를 하나 끼운다
    outcomes, scenes = convert(
        cover(), bullets_slide(2, "앞 제목", ["항목 가", "항목 나"]),
        bullets_slide(3, "제목 하나", ["제목 하나", "핵심은 이것 하나입니다."]), bullets_slide(4, "뒤 제목", ["항목 다", "항목 라"]),
    )  # fmt: skip
    assert scenes[2]["template"] == "big_statement" and scenes[2]["bullets"] == ["핵심은 이것 하나입니다."]
    assert codes(outcomes[2])["title_duplicate_removed"] == 1


def test_footer_removal_can_turn_a_column_layout_into_a_single_row_item():
    """푸터가 x 열 하나를 차지해 내용 열 2개가 열 3개(cards)로 읽히던 슬라이드: 푸터가 빠지면 열이 2개라 행 배치로 읽혀 항목 1개가 된다.
    항목 1개가 되어도 건너뛰지 않고 title_bullets 1개 글머리 씬이 되며, 나머지 요소는 source_text 에 남는다."""
    cols = [tx(h, 300, x=x, pt=20) for h, x in (("왼쪽", 200), ("오른쪽", 900))]
    s = [slide(n, tx(f"제목 {n}번", 100, pt=36), *cols, foot(f"덱 이름 · {n:02d}")) for n in (2, 3, 4)]
    outcomes, scenes = convert(cover(), *s)
    assert all(oc.action == "converted" for oc in outcomes)
    for sc in scenes[1:]:
        assert sc["template"] == "title_bullets" and sc["bullets"] == ["왼쪽"] and sc["source_text"] == "왼쪽 오른쪽"


# ---------------------------------------------------------------- 원문 보존


def test_every_keyword_is_a_substring_of_the_source_and_nothing_was_skipped():
    s = three_pages() + [
        bullets_slide(5, "아주 긴 제목이라서 열다섯 글자를 넘어갑니다", ["아주 긴 제목이라서 열다섯 글자를", "둘째 항목입니다", "셋째 항목입니다"])
    ]
    deck = {"slides": [cover(), *s]}
    outcomes, scenes = s2s.convert_deck(deck, s2s.Chooser())
    corpus = [s2s.norm(e["text"]) for sl in deck["slides"] for e in sl["elements"]]
    assert all(oc.action == "converted" for oc in outcomes)
    for kw in all_bullets(scenes):
        assert any(s2s.norm(kw) in c for c in corpus)


def test_no_scene_source_text_contains_removed_text():
    _, scenes = convert(cover(), *three_pages(), bullets_slide(5, "제목 하나", ["제목 하나", "남은 항목입니다"]))
    for sc in scenes:
        assert "덱 이름" not in sc["source_text"]
    assert scenes[-1]["source_text"] == "남은 항목입니다"

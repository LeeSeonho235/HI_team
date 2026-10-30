"""키워드 품질: 번호·소제목 라벨("첫 번째", "STEP 02", "현 상황")과 손으로 친 글머리 기호("- ")가 키워드가 되지 않는다.

합성 slides.json 만 쓴다. 실제 호출 없음.
"""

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


def tx(paras, y, x=128, pt=None, bullet=False, level=0, w=400):
    paras = [paras] if isinstance(paras, str) else paras
    return {
        "type": "text", "name": "t", "box": [x, y, w, 38], "text": "\n".join(paras),
        "paragraphs": [{"text": p, "level": level, "bullet": bullet, "font_pt": pt} for p in paras],
    }  # fmt: skip


def slide(n, *elements):
    return {"index": n, "notes": "", "elements": list(elements), "stats": {"empty_shape_count": 0}}


def cover():
    return slide(1, tx("표지 제목", 300, pt=60))


def tail():
    """마지막 슬라이드는 checklist 로 승격될 수 있으므로 확인할 슬라이드 뒤에 하나 더 둔다."""
    return slide(9, tx("마무리", 100), tx(["정리 하나", "정리 둘"], 300, bullet=True))


def convert(s):
    outcomes, scenes = s2s.convert_deck({"slides": [cover(), s, tail()]}, s2s.Chooser())
    return outcomes[1], scenes[1]


def codes(outcome):
    return {w["code"]: w.get("count") for w in outcome.warnings}


# ---------------------------------------------------------------- 라벨 판별과 줄이기


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("첫 번째", "ordinal"), ("두번째", "ordinal"), ("STEP 02", "ordinal"), ("Step 1.", "ordinal"), ("02", "ordinal"),
        ("③", "ordinal"), ("3단계", "ordinal"), ("현 상황", "generic"), ("문제점:", "generic"),
        ("API", None), ("첫 번째 고객", None), ("단계별 계획", None),
    ],
)  # fmt: skip
def test_label_kind(text, kind):
    assert s2s.label_kind(text) == kind


@pytest.mark.parametrize(
    ("text", "keyword"),
    [
        ("첫 번째, 사용자가 원하는 상품을 찾기 어렵다", "사용자가 원하는 상품을 찾기"),
        ("STEP 02. 콘텐츠 기획과 촬영 일정 정하기", "기획과 촬영 일정 정하기"),
        ("현 상황: 매장 방문 고객이 해마다 줄어든다", "매장 방문 고객이 해마다"),
    ],
)
def test_long_item_skips_the_label_before_punctuation(text, keyword):
    kw, _ = s2s.shorten(text)
    assert kw == keyword and kw in s2s.norm(text)


def test_term_before_colon_is_still_the_keyword():
    """라벨이 아닌 용어는 그대로 콜론 앞부분이 키워드다 (옛 동작)."""
    assert s2s.shorten("API: 프로그램끼리 대화하는 약속입니다") == ("API", "before_punct")


def test_short_item_with_label_is_kept_as_is():
    assert s2s.shorten("문제: 결제 지연") == ("문제: 결제 지연", "as_is")


# ---------------------------------------------------------------- 배치별 라벨 처리


def test_card_label_above_heading_is_not_the_keyword():
    """카드 맨 위의 "STEP 0n" 라벨 대신 그 아래 제목이 키워드. 순서 라벨이라 steps 가 된다."""
    cards = [
        el
        for i, (x, head) in enumerate(((177, "기획"), (742, "개발"), (1307, "배포")), start=1)
        for el in (tx(f"STEP 0{i}", 300, x=x), tx(head, 360, x=x), tx(f"{head} 단계 설명", 420, x=x))
    ]
    oc, sc = convert(slide(2, tx("진행 방법", 100), *cards))
    assert sc["bullets"] == ["기획", "개발", "배포"] and sc["template"] == "steps"
    assert oc.reasons == ["numbered_prefix"] and codes(oc)["label_as_item_head"] == 3
    assert "STEP 01 기획 기획 단계 설명" in sc["source_text"]  # 라벨은 대본 근거에 남는다


def test_card_label_in_the_same_box_uses_the_next_paragraph():
    cards = [tx(["첫 번째", head, "설명 문장입니다."], 300, x=x) for x, head in ((177, "고객 정의"), (742, "기능 설계"), (1307, "출시 준비"))]
    oc, sc = convert(slide(2, tx("세 가지 과정", 100), *cards))
    assert sc["bullets"] == ["고객 정의", "기능 설계", "출시 준비"] and codes(oc)["label_as_item_head"] == 3


def test_generic_card_label_is_skipped_but_not_counted_as_order():
    cards = [tx([label, head], 300, x=x) for x, label, head in ((177, "현 상황", "고객 감소"), (742, "원인", "긴 대기"), (1307, "해결", "예약제"))]
    oc, sc = convert(slide(2, tx("매장 개선", 100), *cards))
    assert sc["bullets"] == ["고객 감소", "긴 대기", "예약제"] and sc["template"] == "cards"


def test_row_label_on_the_left_uses_the_right_element():
    rows = [el for i, (y, head) in enumerate(((300, "자료 모으기"), (420, "대본 쓰기")), start=1)
            for el in (tx(f"STEP {i}", y, x=128, w=200), tx(head, y, x=400, w=600))]  # fmt: skip
    oc, sc = convert(slide(2, tx("만드는 순서", 100), *rows))
    assert sc["bullets"] == ["자료 모으기", "대본 쓰기"] and sc["template"] == "steps"


def test_label_paragraph_is_merged_with_the_next_paragraph():
    oc, sc = convert(slide(2, tx("두 가지", 100), tx(["첫 번째", "고객 정의", "두 번째", "기능 설계"], 300)))
    assert sc["bullets"] == ["고객 정의", "기능 설계"] and codes(oc)["label_as_item_head"] == 2


def test_list_of_labels_alone_is_not_merged():
    """모두 라벨이면 묶을 내용이 없으므로 그대로 항목이다."""
    oc, sc = convert(slide(2, tx("세 단어", 100), tx(["문제", "원인", "해결"], 300)))
    assert sc["bullets"] == ["문제", "원인", "해결"] and "label_as_item_head" not in codes(oc)


def test_label_bullet_with_sub_bullet_uses_the_sub_bullet():
    paras = (("첫 번째", 0), ("고객 문제 정의", 1), ("두 번째", 0), ("해결책 설계", 1))
    body = {
        "type": "text", "name": "t", "box": [128, 300, 800, 300], "text": "\n".join(t for t, _ in paras),
        "paragraphs": [{"text": t, "level": lv, "bullet": True, "font_pt": 20} for t, lv in paras],
    }  # fmt: skip
    oc, sc = convert(slide(2, tx("진행", 100), body))
    assert sc["bullets"] == ["고객 문제 정의", "해결책 설계"] and sc["template"] == "steps"


# ---------------------------------------------------------------- 손으로 친 글머리 기호


def test_typed_dash_bullets_are_removed_from_keywords():
    oc, sc = convert(slide(2, tx("장점", 100), tx(["- 빠른 배송", "• 쉬운 결제", "-5% 할인"], 300)))
    assert sc["bullets"] == ["빠른 배송", "쉬운 결제", "-5% 할인"]  # 기호 뒤에 공백이 없으면 글머리가 아니다
    assert codes(oc)["manual_bullet_removed"] == 2


def test_typed_dash_on_real_bullet_is_also_removed():
    oc, sc = convert(slide(2, tx("장점", 100), tx(["- 빠른 배송", "- 쉬운 결제"], 300, bullet=True)))
    assert sc["bullets"] == ["빠른 배송", "쉬운 결제"]


# ---------------------------------------------------------------- 조각 키워드 (중간발표 8·9쪽 "화면을 그리고", "검토하고 수정할 수 있어야")


@pytest.mark.parametrize(
    ("text", "keyword"),
    [
        ("AI가 강의 화면을 그리고 음성까지 만들어 준다", "강의 화면"),  # 예전: "그리고 음성까지 만들어"
        ("사람은 결과를 검토하고 수정할 수 있어야 한다", "결과를 검토하고 수정"),  # 예전: "검토하고 수정할 수 있어야"
        ("슬라이드를 올리면 대본과 음성이 자동으로 만들어진다", "대본과 음성"),  # 예전: "올리면 대본과 음성이 자동"
        ("사용자가 원하는 상품을 쉽게 찾을 수 있어야 함", "원하는 상품"),  # 예전: "상품을 쉽게 찾을 수 있어야"
        ("네트워크를 이해하기 위해서는 반드시 알아야 한다.", "네트워크를 이해하기"),  # 예전: "위해서는 반드시 알아야"
        ("상위 계층으로 갈수록 소프트웨어에 가깝고 하위 계층으로 갈수록 하드웨어에 가깝다", "하드웨어"),
    ],
)
def test_fragment_keyword_is_replaced_by_a_noun_phrase(text, keyword):
    kw, method = s2s.shorten(text)
    assert (kw, method) == (keyword, "noun_phrase") and kw in s2s.norm(text) and len(kw) <= s2s.MAX_BULLET_CHARS


@pytest.mark.parametrize(
    "text",
    [
        "각 장비는 서로 다른 계층까지만 이해해요.",  # "까지만"은 연결 어미가 아니다
        "6계층 표현 계층: 데이터의 형식을 변환하고 암호화 및 압축을 담당한다",
        "API: 프로그램끼리 대화하는 약속입니다",
    ],
)
def test_complete_keywords_are_left_alone(text):
    assert s2s.shorten(text)[1] != "noun_phrase"


@pytest.mark.parametrize(
    ("kw", "fragment"),
    [("화면을 그리고", True), ("검토하고 수정할 수 있어야", True), ("그리고 음성까지 만들어", True), ("강의 영상이", True),
     ("강의 화면", False), ("광고 효과", False), ("장비는 서로 다른 계층까지만", False), ("하드웨어", False)],
)  # fmt: skip
def test_is_fragment_keyword(kw, fragment):
    assert s2s.is_fragment_keyword(kw) is fragment

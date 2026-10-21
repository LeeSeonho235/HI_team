"""열 배치에서 폭이 넓고 긴 글(요약, 참고 문장)을 항목에서 빼고 source_text 에만 남기는 규칙. 합성 slides.json 만 쓴다. 실제 호출 없음.

규칙: box 폭이 캔버스 폭의 60% 이상이고 글자 수가 20자 이상이면 열 항목이 아니다 (`wide_text_to_source`, plan.json 에는 코드와 개수만).
뺀 문장은 extras 로 source_text 에 남고, 키워드는 계속 원문의 부분 문자열이다.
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


CANVAS_W = 1920
SENTENCE = "API 는 프로그램끼리 정해진 규칙으로 주고받는 창구입니다"  # 20자 이상
assert len(SENTENCE) >= s2s.WIDE_TEXT_MIN_CHARS
WIDE_W = int(CANVAS_W * s2s.WIDE_TEXT_MIN_WIDTH_RATIO)  # 1152 = 60%


def tx(text, y, x=160, w=400, pt=20):
    return {
        "type": "text", "name": "t", "box": [x, y, w, 40], "text": text,
        "paragraphs": [{"text": text, "level": 0, "bullet": False, "font_pt": pt}],
    }  # fmt: skip


def slide(n, title, *elements):
    return {"index": n, "notes": "", "elements": [tx(title, 100, x=128, w=1600, pt=36), *elements], "stats": {"empty_shape_count": 0}}


def cols(*names, y=300, w=400):
    return [tx(t, y, x=160 + i * 560, w=w) for i, t in enumerate(names)]


def wide(text=SENTENCE, w=1664, x=60, y=700):
    return tx(text, y, x=x, w=w, pt=18)


COVER = slide(1, "표지 제목")
TAIL = slide(99, "꼬리", tx("꼬리의 첫 문장입니다. 꼬리의 둘째 문장입니다.", 300))  # 마지막 슬라이드 checklist 승격을 막는다 (문단형)


def convert(*slides, size=None):
    data = {"slides": [COVER, *slides, TAIL]}
    if size:
        data["slide_size"] = size
    outcomes, scenes = s2s.convert_deck(data, s2s.Chooser())
    return outcomes, scenes[1:-1], data


def codes(outcome):
    return {w["code"]: w.get("count") for w in outcome.warnings}


# ---------------------------------------------------------------- 제외, 유지


def test_wide_long_sentence_is_excluded_from_items_but_kept_in_source_text():
    outcomes, scenes, _ = convert(slide(2, "세 가지", *cols("빠르다", "가볍다", "저렴하다"), wide()))
    assert len(scenes) == 1 and scenes[0]["template"] == "cards"
    assert scenes[0]["bullets"] == ["빠르다", "가볍다", "저렴하다"]
    assert SENTENCE in scenes[0]["source_text"]  # 대본 근거에서 사라지지 않는다
    assert codes(outcomes[1])["wide_text_to_source"] == 1


def test_wide_but_short_item_is_kept():
    """폭이 넓어도 19자 이하이면 항목으로 남는다 (첫 열)."""
    short = "가" * (s2s.WIDE_TEXT_MIN_CHARS - 1)
    outcomes, scenes, _ = convert(slide(2, "세 가지", *cols("빠르다", "가볍다", "저렴하다"), wide(short)))
    assert scenes[0]["bullets"][0] == s2s.shorten(short)[0] and len(scenes[0]["bullets"]) == 4  # 15자 한도로 줄지만 항목이다
    assert "wide_text_to_source" not in codes(outcomes[1])


def test_narrow_long_item_is_kept():
    long_item = "폭이 좁은 긴 항목도 열의 첫 줄이면 그대로 항목이 됩니다"
    outcomes, scenes, _ = convert(slide(2, "세 가지", *cols("빠르다", "가볍다", "저렴하다"), wide(long_item, w=800)))
    assert len(scenes[0]["bullets"]) == 4 and scenes[0]["bullets"][0] == s2s.shorten(long_item)[0]
    assert "wide_text_to_source" not in codes(outcomes[1])


@pytest.mark.parametrize(("width", "excluded"), [(WIDE_W - 1, False), (WIDE_W, True)])
def test_width_boundary_59_vs_60_percent(width, excluded):
    outcomes, scenes, _ = convert(slide(2, "세 가지", *cols("빠르다", "가볍다", "저렴하다"), wide(w=width)))
    assert ("wide_text_to_source" in codes(outcomes[1])) is excluded
    assert len(scenes[0]["bullets"]) == (3 if excluded else 4)


@pytest.mark.parametrize(("n_chars", "excluded"), [(s2s.WIDE_TEXT_MIN_CHARS - 1, False), (s2s.WIDE_TEXT_MIN_CHARS, True)])
def test_char_boundary_19_vs_20(n_chars, excluded):
    outcomes, scenes, _ = convert(slide(2, "세 가지", *cols("빠르다", "가볍다", "저렴하다"), wide("가" * n_chars)))
    assert ("wide_text_to_source" in codes(outcomes[1])) is excluded
    assert len(scenes[0]["bullets"]) == (3 if excluded else 4)


def test_canvas_width_comes_from_slide_size():
    """캔버스가 1000 이면 폭 600 이 60% 다 (1920 기준으로는 31%)."""
    els = [*cols("빠르다", "가볍다", "저렴하다", w=200), wide(w=600)]
    _, scenes, _ = convert(slide(2, "세 가지", *els), size={"canvas": [1000, 600]})
    assert scenes[0]["bullets"] == ["빠르다", "가볍다", "저렴하다"]
    _, scenes, _ = convert(slide(2, "세 가지", *els))  # 기본 캔버스 1920: 31% 라 항목으로 남는다
    assert len(scenes[0]["bullets"]) == 4


def test_unknown_width_is_never_wide():
    assert not s2s.is_wide_text(s2s._El(0, 0, [s2s._Para(SENTENCE, False, 0)]), CANVAS_W)  # w 기본 0


# ---------------------------------------------------------------- 제외 뒤 항목 수가 바뀔 때


def test_checklist_is_restored_when_the_only_over_limit_item_was_the_wide_sentence():
    """요약 슬라이드: 넓은 문장이 첫 항목이면 24자를 넘어 checklist 에서 cards 로 밀렸다. 빼면 checklist 로 돌아온다."""
    sl = slide(2, "정리", *cols("정해진 창구", "요청과 응답", "키는 비밀번호"), wide("API 를 알면, 서비스들이 어떻게 연결되는지 보이기 시작합니다."))
    outcomes, scenes, _ = convert(sl)
    assert scenes[0]["template"] == "checklist" and scenes[0]["bullets"] == ["정해진 창구", "요청과 응답", "키는 비밀번호"]
    assert outcomes[1].reasons == ["summary_title"] and "서비스들이" in scenes[0]["source_text"]


def test_two_columns_plus_wide_sentence_falls_back_to_the_row_layout_with_one_item():
    """열이 3개로 읽힌 것이 넓은 문장 때문이었다면 뺀 뒤엔 열이 2개라 행 배치다 (항목 1개, 나머지는 source_text). 건너뛰지 않는다."""
    outcomes, scenes, _ = convert(slide(2, "두 가지", *cols("왼쪽", "오른쪽"), wide()))
    assert outcomes[1].action == "converted" and len(scenes) == 1
    assert scenes[0]["template"] == "title_bullets" and scenes[0]["bullets"] == ["왼쪽"]
    assert all(t in scenes[0]["source_text"] for t in ("왼쪽", "오른쪽", SENTENCE))
    assert codes(outcomes[1])["wide_text_to_source"] == 1


def test_four_columns_plus_wide_sentence_stay_one_scene():
    _, scenes, _ = convert(slide(2, "네 가지", *cols("가가", "나나", "다다", "라라"), wide()))
    assert len(scenes) == 1 and scenes[0]["bullets"] == ["가가", "나나", "다다", "라라"]
    # 5개(열 4 + 넓은 문장)였다면 3+2 로 나뉘었다: 빼면 한 씬이다


def test_when_every_element_is_wide_nothing_is_excluded():
    els = [tx(SENTENCE + str(i), 300 + i * 100, x=60 + i * 40, w=1700) for i in range(3)]
    outcomes, scenes, _ = convert(slide(2, "전부 넓다", *els))
    assert "wide_text_to_source" not in codes(outcomes[1]) and outcomes[1].action == "converted"


def test_single_wide_paragraph_slide_is_untouched():
    """열 배치가 아닌 곳(문단형 한 요소)에는 적용하지 않는다."""
    p = tx("첫 문장은 이렇습니다. 둘째 문장은 이렇습니다. 셋째 문장도 있습니다.", 300, x=60, w=1700)
    outcomes, scenes, _ = convert(slide(2, "문단", p))
    assert "wide_text_to_source" not in codes(outcomes[1]) and outcomes[1].action == "converted"


# ---------------------------------------------------------------- 원문 보존, plan


def test_every_keyword_is_a_substring_of_the_source():
    sl = slide(2, "세 가지", *cols("빠르다", "가볍다", "저렴하다"), wide())
    outcomes, scenes, data = convert(sl)
    corpus = [s2s.norm(e["text"]) for s in data["slides"] for e in s["elements"]]
    assert outcomes[1].action == "converted"
    assert all(any(s2s.norm(kw) in c for c in corpus) for sc in scenes for kw in sc["bullets"])


def test_plan_has_only_code_and_count_not_text():
    outcomes, scenes = s2s.convert_deck({"slides": [COVER, slide(2, "세 가지", *cols("빠르다", "가볍다", "저렴하다"), wide()), TAIL]}, s2s.Chooser())
    plan = s2s.build_plan(outcomes, scenes, {"model": "mock", "calls": 0, "eligible": 0})
    text = json.dumps(plan, ensure_ascii=False)
    assert "wide_text_to_source" in text and "프로그램끼리" not in text
    entry = next(w for sl in plan["slides"] for w in sl["warnings"] if w["code"] == "wide_text_to_source")
    assert entry == {"code": "wide_text_to_source", "count": 1}

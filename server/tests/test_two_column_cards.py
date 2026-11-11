"""2열 카드 격자(2x2, Nx2) 읽기 (slides_to_scenes._two_column_cards). 합성 슬라이드만 쓴다."""

import pytest

from pipeline import slides_to_scenes as s2s


def el(text, x, y, pt, w=900, h=40, bullet=False):
    return s2s._El(x, y, [s2s._Para(text, bullet, 0, None, pt)], w, h)


def grid(rows=2, title_pt=15.0, desc_pt=13.5, xr=1020, gap=12, desc_x_shift=0):
    """rows 줄 x 2열 카드 격자. 읽는 순서: 줄마다 왼쪽, 오른쪽 카드."""
    out = []
    for r in range(rows):
        y = 400 + r * 200
        for col, x in enumerate((138, xr)):
            out.append(el(f"제목{r}{col}", x, y, title_pt))
            out.append(el(f"설명{r}{col}.", x + desc_x_shift, y + 40 + gap, desc_pt, h=36))
    return out


def extract(els):
    return s2s._extract_items(els)[0]


def test_2x2_cards_become_four_items_by_title():
    items = extract(grid(2))
    assert [i.kw_source for i in items] == ["제목00", "제목01", "제목10", "제목11"]
    assert items[1].parts == ["제목01", "설명01."] and items[1].origin == "column"


def test_nx2_three_rows_gives_six_cards():
    assert len(extract(grid(3))) == 6


@pytest.mark.parametrize(
    "kwargs",
    [
        {"title_pt": 13.5},  # 제목이 설명보다 크지 않다 (이름 | 값 행 배치)
        {"gap": 90},  # 제목과 설명이 붙어 있지 않다
        {"desc_x_shift": 80},  # 제목과 설명의 x 가 어긋난다
    ],
)
def test_not_cards_keeps_row_layout(kwargs):
    items = extract(grid(2, **kwargs))
    assert len(items) == 4 and all(i.origin == "row" for i in items)
    assert items[0].kw_source == "제목00"  # 행 배치: 왼쪽 요소가 제목 (왼쪽 열 제목과 설명이 번갈아 나온다)
    assert items[1].kw_source == "설명00."


def test_one_card_row_is_not_cards():
    # 좌우 비교(제목 + 내용 상자 한 줄)는 카드가 아니다
    assert s2s._two_column_cards(grid(1), [0, 1, 0, 1]) is None


def test_row_with_missing_cell_is_not_cards():
    els = grid(2)[:-1]
    assert all(i.origin != "column" for i in extract(els))


def test_unknown_font_is_not_cards():
    assert s2s._two_column_cards(grid(2, title_pt=None, desc_pt=None), [0, 1] * 4) is None


def test_bullets_are_not_cards():
    els = grid(2)
    els[1] = el("설명00.", 138, 452, 13.5, bullet=True)
    assert all(i.origin != "column" for i in extract(els))


def test_two_column_name_value_rows_unchanged():
    # 이름 | 값 줄마다 한 항목 (같은 글자 크기, 간격이 일정): 기존 행 배치
    els = [el(f"{n}", 100, 300 + i * 80, 15.0, w=300) for i, n in enumerate(["가", "나", "다", "라"])]
    els += [el(f"{n}값", 900, 300 + i * 80, 15.0, w=300) for i, n in enumerate(["가", "나", "다", "라"])]
    items = extract(els)
    assert [i.origin for i in items] == ["row"] * 4 and items[0].parts == ["가", "가값"]


def test_three_columns_unchanged():
    els = [el(f"제목{c}", 100 + c * 600, 400, 15.0, w=500) for c in range(3)]
    els += [el(f"설명{c}", 100 + c * 600, 452, 13.5, w=500) for c in range(3)]
    items = extract(els)
    assert [i.origin for i in items] == ["column"] * 3 and items[0].parts == ["제목0", "설명0"]

from pathlib import Path

import pytest

from media.pptx_parse import parse_pptx

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
GOOD = SAMPLES / "good_deck.pptx"
BAD = SAMPLES / "bad_deck.pptx"

pytestmark = pytest.mark.skipif(not (GOOD.exists() and BAD.exists()), reason="samples/ missing")


@pytest.fixture(scope="module")
def good():
    return parse_pptx(GOOD)


@pytest.fixture(scope="module")
def bad():
    return parse_pptx(BAD)


def slide(deck, n):
    return deck.data["slides"][n - 1]


def of_type(sl, t):
    return [e for e in sl["elements"] if e["type"] == t]


def test_slide_counts(good, bad):
    assert len(good.data["slides"]) == 7
    assert len(bad.data["slides"]) == 8


def test_notes_extracted_from_good_deck(good):
    assert all(s["notes"].strip() for s in good.data["slides"])


def test_bad_deck_notes_are_really_empty(bad):
    # 샘플 파일 자체에 노트 텍스트가 없다 (XML의 <a:t></a:t>)
    assert all(s["notes"] == "" for s in bad.data["slides"])


def test_bad_slide3_many_small_bullets(bad):
    st = slide(bad, 3)["stats"]
    assert st["min_font_pt"] == 12
    assert st["bullet_count"] == 9


def test_bad_slide4_image(bad):
    img = of_type(slide(bad, 4), "image")[0]
    assert img["pixel_size"] == [60, 40]
    assert img["display_size_emu"] == [6858000, 4572000]
    assert bad.media[img["path"]][:8] == b"\x89PNG\r\n\x1a\n"


def test_bad_slide6_table(bad):
    t = of_type(slide(bad, 6), "table")[0]
    assert (t["n_rows"], t["n_cols"]) == (6, 3)  # 헤더 1행 + 데이터 5행
    assert t["rows"][0] == ["항목", "TCP", "UDP"]
    assert t["min_font_pt"] < 16


def test_good_slide5_table(good):
    t = of_type(slide(good, 5), "table")[0]
    assert (t["n_rows"], t["n_cols"]) == (5, 3)
    assert t["rows"][0] == ["구분", "TCP", "UDP"]


def test_good_slide6_image(good):
    assert len(of_type(slide(good, 6), "image")) == 1


def test_bad_slide7_title_only(bad):
    els = slide(bad, 7)["elements"]
    assert len(els) == 1
    assert els[0]["type"] == "text" and els[0]["text"] == "실제 사례"


def test_text_is_preserved_verbatim(bad):
    first = of_type(slide(bad, 2), "text")[0]
    assert first["text"] == "OSI 7계층이란?"


def test_ids_unique_and_boxes_in_canvas(good, bad):
    for deck in (good, bad):
        ids = [e["id"] for s in deck.data["slides"] for e in s["elements"]]
        assert len(ids) == len(set(ids))
        for s in deck.data["slides"]:
            for e in s["elements"]:
                assert e["box"] is not None
                x, y, w, h = e["box"]
                assert 0 <= x and 0 <= y and x + w <= 1920 + 1 and y + h <= 1080 + 1


def test_deterministic():
    assert parse_pptx(BAD).data == parse_pptx(BAD).data

"""슬라이드가 씬 여러 개로 나뉠 때 노트 문장을 그 문장이 말하는 항목이 있는 씬으로 보내기. 합성 slides.json, 실제 호출 없음."""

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


def tx(paras, y, bullet=False):
    paras = [paras] if isinstance(paras, str) else paras
    return {
        "type": "text", "name": "t", "box": [128, y, 800, 38], "text": "\n".join(paras),
        "paragraphs": [{"text": p, "level": 0, "bullet": bullet, "font_pt": None} for p in paras],
    }  # fmt: skip


def slide(n, *elements, notes=""):
    return {"index": n, "notes": notes, "elements": list(elements), "stats": {"empty_shape_count": 0}}


SIX = ["빠른 배송", "쉬운 결제", "친절한 상담", "넓은 매장", "편한 주차", "늦은 영업"]  # 씬 2개 (3 + 3)


def convert(notes, items=SIX):
    deck = [slide(1, tx("표지", 300)), slide(2, tx("여섯 가지 장점", 100), tx(items, 300, bullet=True), notes=notes),
            slide(3, tx("마무리", 100), tx(["정리 하나", "정리 둘"], 300, bullet=True))]  # fmt: skip
    outcomes, scenes = s2s.convert_deck({"slides": deck}, s2s.Chooser())
    return outcomes[1], [sc for sc in scenes if sc["title"] == "여섯 가지 장점"]


def test_note_sentences_follow_the_items_they_mention():
    notes = "배송은 하루 만에 옵니다. 매장은 백 평입니다. 주차는 무료입니다. 영업은 밤 열 시까지입니다."
    oc, (a, b) = convert(notes)
    assert a["bullets"] == SIX[:3] and b["bullets"] == SIX[3:]
    assert a["source_text"].startswith("배송은 하루 만에 옵니다.") and "매장은" not in a["source_text"]
    assert b["source_text"].startswith("매장은 백 평입니다. 주차는 무료입니다. 영업은 밤 열 시까지입니다.")
    assert {"code": "notes_split_by_items", "count": 2} in oc.warnings


def test_sentence_without_items_stays_with_the_previous_one():
    notes = "배송은 하루 만에 옵니다. 정말 빠르죠. 그래서 다들 좋아합니다. 매장도 넓습니다."
    _, (a, b) = convert(notes)
    assert a["source_text"].startswith("배송은 하루 만에 옵니다. 정말 빠르죠. 그래서 다들 좋아합니다.")
    assert b["source_text"].startswith("매장도 넓습니다.")


def test_order_is_kept_even_if_an_earlier_item_comes_back():
    notes = "배송부터 봅니다. 매장은 넓습니다. 배송 이야기를 다시 하면 하루 만에 옵니다."
    _, (a, b) = convert(notes)
    assert b["source_text"].startswith("매장은 넓습니다. 배송 이야기를 다시 하면 하루 만에 옵니다.")


def test_notes_without_item_words_are_split_evenly_as_before():
    notes = "첫 문장입니다. 둘째 문장입니다. 셋째 문장입니다. 넷째 문장입니다."
    oc, (a, b) = convert(notes)
    assert a["source_text"].startswith("첫 문장입니다. 둘째 문장입니다.") and b["source_text"].startswith("셋째 문장입니다.")
    assert all(w["code"] != "notes_split_by_items" for w in oc.warnings)


def test_word_shared_by_both_scenes_does_not_decide():
    items = ["고객 배송", "고객 결제", "고객 상담", "고객 매장", "고객 주차", "고객 영업"]
    notes = "고객이 중요합니다. 고객을 봅니다. 고객 이야기입니다. 고객 마무리입니다."
    oc, (a, b) = convert(notes, items)
    assert all(w["code"] != "notes_split_by_items" for w in oc.warnings)  # "고객"은 두 씬 모두에 있어 근거가 아니다

"""PPTX 본문은 파일에 저장된 도형 순서로 읽는다 (위치로 다시 정렬하면 카드·흐름도 순서가 깨진다)."""

from pathlib import Path

import pytest

from media.pptx_parse import parse_pptx
from media.source_parse import pptx_sections

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
GOOD = SAMPLES / "good_deck.pptx"
BAD = SAMPLES / "bad_deck.pptx"
pytestmark = pytest.mark.skipif(not GOOD.exists() or not BAD.exists(), reason="samples/ missing")


def _body(path: Path, slide_no: int) -> list[str]:
    secs = pptx_sections(parse_pptx(path).data)
    (sec,) = [s for s in secs if s.loc == {"slide": slide_no} and s.origin == "body"]
    return [p.text for p in sec.paras]


def test_cards_with_arrows_keep_description_in_each_card():
    assert _body(GOOD, 4) == [
        "SECTION 2 · 비유", "택배로 보는 데이터 전달",
        "1", "포장", "전송 계층", "물건을 나눠 담고 번호표를 붙여요", "›",
        "2", "주소 확인", "네트워크 계층", "목적지까지 가는 길을 정해요", "›",
        "3", "옆 터미널로", "데이터 링크 계층", "바로 옆 물류센터로 넘겨요", "›",
        "4", "트럭 운송", "물리 계층", "실제 도로 위를 달려요",
    ]  # fmt: skip


def test_zigzag_flow_keeps_encapsulation_order():
    assert _body(BAD, 5) == [
        "캡슐화 과정", "데이터", "+TCP헤더", "+IP헤더", "+MAC헤더", "비트",
        "송신측 → 수신측 (역순으로 제거됨) ※중요※ 시험에 나옴!!",
    ]  # fmt: skip

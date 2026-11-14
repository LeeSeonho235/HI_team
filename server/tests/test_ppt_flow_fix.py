"""PPT 흐름 설명형 고침: (a) 번호·라벨 제목은 fanout 가운데 상자에 쓰지 않는다, (b) 한도에 안 맞는 글은 원문의 연속 부분 문자열로만 줄인다.

원문에 없는 말을 만들지 않는다. 실제 호출 없음.
"""

import pytest

from media import text_budget as tb
from media.explainer import check_explainer
from pipeline import slides_to_scenes as s2s
from test_explainer_from_ppt import convert, rows, slide

LONG = [
    "첫째 계층: 사용자와 가장 가까운 계층으로 여러 응용 프로그램이 네트워크를 쓰게 해주는 아주 중요한 역할을 맡고 있으며 모든 통신의 출발점이 된다",
    "둘째 계층: 데이터의 형식을 바꾸고 암호화와 압축을 담당하며 상대 장치가 읽을 수 있는 모양으로 만들어 주는 일까지 도맡아서 처리한다",
    "셋째 계층: 통신 장치 사이의 연결을 설정하고 유지하고 종료하는 일을 맡아서 끝까지 관리하고 책임지며 문제가 생기면 다시 연결한다",
]


@pytest.mark.parametrize("label", ["01 · 정의", "STEP 02", "현 상황"])
def test_label_title_is_not_a_fanout_hub(label):
    scenes, _ = convert([slide(2, label, columns=["요청과 응답", "서버와 클라이언트", "주소와 경로"])])
    assert scenes[1]["template"] == "explain_lines" and "hub" not in scenes[1]
    assert scenes[1]["bullets"] == ["요청과 응답", "서버와 클라이언트", "주소와 경로"]


def test_real_title_keeps_fanout_hub():
    scenes, _ = convert([slide(2, "API 정의", columns=["요청과 응답", "서버와 클라이언트", "주소와 경로"])])
    assert scenes[1]["template"] == "explain_fanout" and scenes[1]["hub"] == "API 정의"


@pytest.mark.parametrize(("text", "ok"), [("01 · 정의", True), ("STEP 02", True), ("SECTION 2 · 개요", True), ("3단계 - 준비", True), ("API 정의", False), ("정의", False), ("2026 매출", False)])
def test_is_label_title(text, ok):
    assert s2s.is_label_title(text) is ok


def test_too_long_is_trimmed_to_source_substrings_and_fits():
    assert not tb.lines_step(LONG)["ok"]
    classic, _ = convert([slide(2, "계층의 역할", bullets=LONG)], style="classic")
    scenes, plan = convert([slide(2, "계층의 역할", bullets=LONG)])
    assert classic[1]["template"] == "title_bullets"
    sc = scenes[1]
    assert sc["template"].startswith("explain_") and len(sc["bullets"]) == 3
    for b, o in zip(sc["bullets"], LONG, strict=True):  # 원문에 없는 말 없음: 앞쪽 온전한 조각
        assert b in o and o.startswith(b) and len(b) < len(o)
    assert not check_explainer(sc["template"], {"title": sc["title"], "bullets": sc["bullets"], **({"hub": sc["hub"]} if "hub" in sc else {})}).error
    assert [a for e in plan["slides"] for a in e.get("explainer_adjust", []) if a] == ["shorten_to_fit"]
    assert plan["summary"]["explainer"]["classic_reasons"] == {"section_title_kept": 1}  # 표지 말고는 classic 이 남지 않는다


def test_bad_pieces_stay_classic_with_reason_code():
    """뒤쪽 어절만 남기는 줄임(문장 중간 조각)은 쓰지 않고 classic 으로 둔다 (이유 코드 유지)."""
    long = [f"{n} 항목은 화면 한 줄에 다 들어가지 않을 만큼 일부러 아주 길게 쓴 설명 문장입니다 정말 길어요 그렇죠" for n in ("첫 번째", "두 번째", "세 번째", "네 번째")]
    assert not tb.lines_step(long)["ok"]
    scenes, plan = convert([slide(2, "긴 글", bullets=long)])
    assert scenes[1]["template"] == "title_bullets"
    assert rows(plan)[1]["explainer_rejects"] == ["lines_too_long"]
    assert plan["summary"]["explainer"]["classic_reasons"]["lines_too_long"] == 1


@pytest.mark.parametrize(("orig", "short", "ok"), [
    (["가나다라 마바사: 설명이 길게 이어진다"], ["가나다라 마바사"], True),
    (["가나다라 마바사 아자차카 타파하는 중"], ["타파하는 중"], False),  # 뒤쪽 조각
    (["가나다 라마바 사아자: 설명"], ["가나다"], False),  # 너무 짧음 (3자)
    (["호출될 때마다 인수는 달라질 수 있다, 그리고"], ["호출될 때마다 인수는"], False),  # 구두점 앞 조각이 아님
    (["글이 짧다"], ["글이 짧다"], True),
])
def test_trim_ok(orig, short, ok):
    assert s2s._trim_ok(orig, short) is ok

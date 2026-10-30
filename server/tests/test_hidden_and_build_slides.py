"""숨긴 슬라이드와 쌓아 보여 주기(애니메이션 대신 슬라이드를 복사해 한 줄씩 늘린 것) 처리. 실제 호출 없음.

숨긴 슬라이드는 슬라이드쇼처럼 건너뛰고(hidden_slide), 다음 슬라이드가 내용을 모두 가진 앞 슬라이드는 건너뛴다(build_step).
"""

import socket
import urllib.request

import pytest

from media.pptx_parse import parse_pptx
from pipeline import slides_to_scenes as s2s


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("테스트에서 실제 네트워크 접근 시도")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)


def tx(paras, y, x=128, bullet=False, w=800):
    paras = [paras] if isinstance(paras, str) else paras
    return {
        "type": "text", "name": "t", "box": [x, y, w, 38], "text": "\n".join(paras),
        "paragraphs": [{"text": p, "level": 0, "bullet": bullet, "font_pt": None} for p in paras],
    }  # fmt: skip


def slide(n, *elements, notes="", hidden=False):
    s = {"index": n, "notes": notes, "elements": list(elements), "stats": {"empty_shape_count": 0}}
    return {**s, "hidden": True} if hidden else s


def bullets(n, title, items, notes="", **kw):
    return slide(n, tx(title, 100), tx(items, 300, bullet=True), notes=notes, **kw)


def cover():
    return slide(1, tx("표지 제목", 300))


def end(n=9):
    return bullets(n, "마무리", ["정리 하나", "정리 둘"])


def convert(*slides, base_dir=None):
    return s2s.convert_deck({"slides": list(slides)}, s2s.Chooser(), base_dir=base_dir)


def reasons(outcomes):
    return {o.index: o.reason for o in outcomes if o.action == "skipped"}


# ---------------------------------------------------------------- 숨긴 슬라이드


def test_parser_marks_only_hidden_slides(tmp_path):
    from pptx import Presentation

    prs = Presentation()
    for t in ("하나", "둘", "셋"):
        prs.slides.add_slide(prs.slide_layouts[5]).shapes.title.text = t
    prs.slides[1]._element.set("show", "0")
    prs.save(tmp_path / "h.pptx")
    slides = parse_pptx(tmp_path / "h.pptx").data["slides"]
    assert [s.get("hidden") for s in slides] == [None, True, None]
    assert "hidden" not in slides[0]  # 숨기지 않은 슬라이드는 키가 없다 (기존 slides.json 바이트 유지)


def test_hidden_slide_is_skipped():
    outcomes, scenes = convert(cover(), bullets(2, "보이는 슬라이드", ["항목 가", "항목 나"]),
                               bullets(3, "예비 자료", ["숨긴 항목", "숨긴 내용"], hidden=True), end())  # fmt: skip
    assert reasons(outcomes) == {3: "hidden_slide"}
    assert all(sc["title"] != "예비 자료" for sc in scenes)


def test_first_visible_slide_can_be_the_cover():
    outcomes, scenes = convert(bullets(1, "숨긴 첫 장", ["메모 하나", "메모 둘"], hidden=True), slide(2, tx("진짜 표지", 300)),
                               bullets(3, "본문", ["항목 가", "항목 나"]), end())  # fmt: skip
    assert reasons(outcomes) == {1: "hidden_slide"} and outcomes[1].cover and scenes[0]["title"] == "진짜 표지"


def test_hidden_slide_between_build_steps_is_ignored():
    """보이는 순서로 비교한다: 숨긴 슬라이드를 사이에 두어도 쌓아 보여 주기다."""
    outcomes, _ = convert(cover(), bullets(2, "장점", ["빠름"]), bullets(3, "메모", ["숨김"], hidden=True),
                          bullets(4, "장점", ["빠름", "쌈"]), end())  # fmt: skip
    assert reasons(outcomes) == {2: "build_step", 3: "hidden_slide"}


# ---------------------------------------------------------------- 쌓아 보여 주기


def test_build_steps_keep_only_the_last_slide_and_carry_notes():
    outcomes, scenes = convert(
        cover(),
        bullets(2, "세 가지 장점", ["빠른 배송"], notes="먼저 배송입니다."),
        bullets(3, "세 가지 장점", ["빠른 배송", "쉬운 결제"], notes="다음은 결제입니다."),
        bullets(4, "세 가지 장점", ["빠른 배송", "쉬운 결제", "친절한 상담"], notes="마지막은 상담입니다."),
        end(),
    )
    assert reasons(outcomes) == {2: "build_step", 3: "build_step"}
    sc = next(s for s in scenes if s["title"] == "세 가지 장점")
    assert sc["bullets"] == ["빠른 배송", "쉬운 결제", "친절한 상담"]
    assert sc["source_text"].startswith("먼저 배송입니다. 다음은 결제입니다. 마지막은 상담입니다.")
    assert sum(s["title"] == "세 가지 장점" for s in scenes) == 1


def test_same_notes_are_not_repeated():
    outcomes, scenes = convert(cover(), bullets(2, "장점", ["빠름"], notes="같은 노트."),
                               bullets(3, "장점", ["빠름", "쌈"], notes="같은 노트."), end())  # fmt: skip
    sc = next(s for s in scenes if s["title"] == "장점")
    assert sc["source_text"].count("같은 노트.") == 1


@pytest.mark.parametrize(
    ("a", "b"),
    [
        (["빠름", "쌈"], ["빠름", "쌈"]),  # 같은 슬라이드 반복 (목차 되풀이 등): 더 많지 않다
        (["빠름", "쌈"], ["쌈", "빠름", "튼튼"]),  # 순서가 다르다
        (["빠름", "쌈"], ["빠름", "튼튼"]),  # 앞 내용이 빠졌다
    ],
)
def test_not_a_build_step(a, b):
    outcomes, _ = convert(cover(), bullets(2, "장점", a), bullets(3, "장점", b), end())
    assert reasons(outcomes) == {}


def test_different_title_is_not_a_build_step():
    outcomes, _ = convert(cover(), bullets(2, "장점", ["빠름"]), bullets(3, "단점", ["빠름", "비쌈"]), end())
    assert reasons(outcomes) == {}


def test_first_slide_is_never_a_build_step():
    outcomes, scenes = convert(slide(1, tx("API 이해하기", 300)), bullets(2, "API 이해하기", ["정의", "예시"]), end())
    assert reasons(outcomes) == {} and outcomes[0].cover


def _png(tmp_path, name, color):
    from PIL import Image

    (tmp_path / "media").mkdir(exist_ok=True)
    Image.new("RGB", (800, 600), color).save(tmp_path / "media" / name)
    return {"type": "image", "name": name, "box": [1000, 300, 800, 600], "path": f"media/{name}", "pixel_size": [800, 600],
            "display_size_emu": [1, 1]}  # fmt: skip


def test_picture_only_on_the_earlier_slide_keeps_it(tmp_path):
    a = slide(2, tx("장점", 100), tx(["빠름"], 300, bullet=True), _png(tmp_path, "a.png", (1, 1, 1)))
    b = slide(3, tx("장점", 100), tx(["빠름", "쌈"], 300, bullet=True), _png(tmp_path, "b.png", (2, 2, 2)))
    outcomes, _ = convert(cover(), a, b, end(), base_dir=tmp_path)
    assert reasons(outcomes) == {}


def test_same_picture_on_both_slides_is_a_build_step(tmp_path):
    a = slide(2, tx("장점", 100), tx(["빠름"], 300, bullet=True), _png(tmp_path, "a.png", (1, 1, 1)))
    b = slide(3, tx("장점", 100), tx(["빠름", "쌈"], 300, bullet=True), _png(tmp_path, "b.png", (1, 1, 1)))  # 같은 바이트
    outcomes, _ = convert(cover(), a, b, end(), base_dir=tmp_path)
    assert reasons(outcomes) == {2: "build_step"}


def test_table_on_the_earlier_slide_keeps_it():
    table = {"type": "table", "box": [800, 500, 900, 300], "rows": [["가", "나"], ["다", "라"], ["마", "바"]]}
    outcomes, _ = convert(cover(), slide(2, tx("장점", 100), tx(["빠름"], 300, bullet=True), table),
                          bullets(3, "장점", ["빠름", "쌈"]), end())  # fmt: skip
    assert reasons(outcomes) == {}


def test_page_number_footer_does_not_block_build_steps():
    """쪽 번호처럼 슬라이드마다 다른 반복 푸터는 비교에서 뺀다."""
    foot = lambda n: tx(f"덱 이름 · {n:02d}", 982, x=78, w=1714)  # noqa: E731
    s = [slide(n, tx("장점", 100), tx(items, 300, bullet=True), foot(n))
         for n, items in ((2, ["빠름"]), (3, ["빠름", "쌈"]), (4, ["빠름", "쌈", "튼튼"]))]  # fmt: skip
    outcomes, _ = convert(cover(), *s, end())
    assert reasons(outcomes) == {2: "build_step", 3: "build_step"}

"""D1a: 슬라이드 내용에 따른 템플릿 선택(steps, cards, title_bullets), 이유 코드, 3연속 방지. 합성 slides.json 으로 확인한다. 실제 호출 없음."""

import json
import socket
import urllib.request

import pytest

from media.templates import TEMPLATES
from pipeline import script_gen as sg
from pipeline import slides_to_scenes as s2s


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("테스트에서 실제 네트워크 접근 시도")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)


def _el(x, y, paras, w=1600, h=80):
    return {
        "type": "text",
        "box": [x, y, w, h],
        "paragraphs": paras,
        "text": "\n".join(p["text"] for p in paras),
    }


def _p(text, kind=None, level=0):
    return {"text": text, "level": level, "bullet": kind is not None, "bullet_kind": kind, "font_pt": 28}


def slide(index, title, bullets=None, kind="char", columns=None, plain=None):
    """bullets: 글머리 목록, columns: 열 3개 이상(각 열의 글), plain: 글머리 없는 문단 목록."""
    els = [_el(160, 100, [_p(title)])]
    if bullets:
        els.append(_el(160, 300, [_p(b, kind) for b in bullets], h=500))
    if columns:
        for i, c in enumerate(columns):
            els.append(_el(160 + i * 560, 300, [_p(c)], w=480))
    if plain:
        els.append(_el(160, 300, [_p(t) for t in plain], h=500))
    return {"index": index, "notes": "", "elements": els, "stats": {}}


# 표지 제목이 30자를 넘으면 옛 동작(첫 본문 씬에 합침)이라 본문 단언이 표지 씬에 흔들리지 않는다 (표지 section_title 경로는 test_section_title_scenes.py)
COVER_TITLE = "표지 제목이 서른 글자를 넘도록 일부러 아주 길게 쓴 강의 이름입니다 정말로"
assert len(COVER_TITLE) > s2s.COVER_TITLE_MAX_CHARS
COVER = {"index": 1, "notes": "", "elements": [_el(160, 400, [_p(COVER_TITLE)])], "stats": {}}
LONG = ["첫 번째 긴 항목입니다", "두 번째 긴 항목입니다", "세 번째 긴 항목입니다"]  # 11자 이상: 짧은 항목이 아니다


def run(slides, tmp_path):
    data = {"slides": [COVER, *slides]}
    src = tmp_path / "in.json"
    src.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    plan = s2s.run_slides_to_scenes(src, tmp_path / "o", llm=None, model_label="mock", say=lambda m: None)
    scenes = json.loads((tmp_path / "o" / "scenes_input.json").read_text(encoding="utf-8"))["scenes"]
    return plan, scenes


def entry(plan, index):
    return next(s for s in plan["slides"] if s["index"] == index)


# ---------------------------------------------------------------- 선택 규칙


def test_auto_numbered_bullets_make_steps(tmp_path):
    plan, scenes = run([slide(2, "설치 안내", ["열기", "고치기", "저장"], kind="autonum")], tmp_path)
    assert scenes[0]["template"] == "steps" and scenes[0]["bullets"] == ["열기", "고치기", "저장"]
    assert entry(plan, 2)["template_reasons"] == ["numbered_auto"]


def test_one_auto_numbered_item_is_not_enough(tmp_path):
    items = [_p("하나", "autonum"), _p("둘", "char"), _p("셋", "char")]
    s = slide(2, "안내")
    s["elements"].append(_el(160, 300, items, h=500))
    plan, scenes = run([s], tmp_path)
    assert entry(plan, 2)["template_reasons"] != ["numbered_auto"]


def test_numeric_prefix_makes_steps_and_prefix_is_removed(tmp_path):
    plan, scenes = run([slide(2, "작업 안내", ["1. 파일 열기", "2) 내용 고치기", "3. 저장하기"])], tmp_path)
    sc = scenes[0]
    assert sc["template"] == "steps" and sc["bullets"] == ["파일 열기", "내용 고치기", "저장하기"]
    assert entry(plan, 2)["template_reasons"] == ["numbered_prefix"]
    assert {s["method"] for s in entry(plan, 2)["shortened_keywords"]} == {"number_prefix_removed"}
    assert "1. 파일 열기" in sc["source_text"]  # 원문(접두어 포함)은 source_text 에 그대로 남는다


def test_plain_number_without_delimiter_is_not_a_prefix(tmp_path):
    plan, scenes = run([slide(2, "매출 현황", ["2026 매출 증가", "2027 매출 전망", "2028 매출 목표"])], tmp_path)
    assert entry(plan, 2)["template_reasons"] != ["numbered_prefix"]


def test_title_keyword_alone_makes_steps_with_separate_reason(tmp_path):
    plan, scenes = run([slide(2, "설치 절차", LONG)], tmp_path)
    assert scenes[0]["template"] == "steps"
    assert entry(plan, 2)["template_reasons"] == ["title_keyword"]  # 오탐을 따로 셀 수 있게 이유 코드가 분리된다


def test_steps_needs_two_to_four_items(tmp_path):
    plan, scenes = run([slide(2, "설치 절차", ["하나만 있는 항목"])], tmp_path)
    assert scenes[0]["template"] == "title_bullets"


def test_more_than_four_numbered_items_is_not_steps(tmp_path):
    plan, scenes = run([slide(2, "절차", [f"{i}. 항목 번호 {i}" for i in range(1, 6)])], tmp_path)
    assert [s["template"] for s in scenes] == ["title_bullets", "title_bullets"]  # 3 + 2 로 나뉘어도 번호가 다시 시작하는 steps 를 쓰지 않는다
    assert entry(plan, 2)["template_adjust"] == [None, None]  # 순서형은 후처리도 바꾸지 않는다


def test_column_layout_makes_cards(tmp_path):
    plan, scenes = run([slide(2, "세 가지 특징", columns=["빠르다", "가볍다", "저렴하다"])], tmp_path)
    assert scenes[0]["template"] == "cards" and entry(plan, 2)["template_reasons"] == ["columns"]


def test_short_items_make_cards(tmp_path):
    plan, scenes = run([slide(2, "핵심 정리", ["가", "나다", "라마바사아자차카타"], kind="char")], tmp_path)
    assert scenes[0]["template"] == "cards" and entry(plan, 2)["template_reasons"] == ["short_items"]


@pytest.mark.parametrize(
    "bullets",
    [
        ["가", "나다"],  # 2개: 짧은 항목 규칙은 3~4개
        ["가", "나다", "다라마바사아자차카타하"],  # 11자
        ["가", "나다", "참고: 보조 항목"],  # 보조 항목 접두어
        ["가나", "나다", "다라", "라마", "마바"],  # 5개
    ],
)
def test_short_items_rule_boundaries(tmp_path, bullets):
    plan, scenes = run([slide(2, "핵심 정리", bullets)], tmp_path)
    assert "short_items" not in entry(plan, 2)["template_reasons"]  # 선택 이유 기준 (나뉜 씬은 후처리가 cards 로 바꿀 수 있다)


def test_image_takes_priority_over_steps(tmp_path):
    import struct
    import zlib

    def png(w, h):
        raw = b"".join(b"\x00" + b"\xff\x00\x00" * w for _ in range(h))
        chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)  # noqa: E731
        return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")

    (tmp_path / "media").mkdir()
    (tmp_path / "media" / "p.png").write_bytes(png(600, 400))
    s = slide(2, "설치 절차", ["1. 열기", "2. 고치기", "3. 저장"])
    s["elements"].append({"type": "image", "box": [900, 300, 800, 500], "path": "media/p.png", "pixel_size": [600, 400],
                          "display_size_emu": [8000000, 5000000]})
    s["stats"] = {}
    plan, scenes = run([s], tmp_path)
    assert scenes[0]["template"] == "image_focus" and entry(plan, 2)["template_reasons"] == ["image"]


def test_prose_is_title_bullets(tmp_path):
    plan, scenes = run([slide(2, "설치 절차", plain=["첫 문장입니다. 둘째 문장입니다. 셋째 문장입니다."])], tmp_path)
    assert scenes[0]["template"] == "title_bullets"


def test_all_output_scenes_pass_the_template_contract(tmp_path):
    slides = [slide(2, "설치 절차", LONG), slide(3, "특징", columns=["가", "나", "다", "라"]), slide(4, "정리", ["가", "나", "다"])]
    _, scenes = run(slides, tmp_path)
    assert sg.validate_slides({"scenes": scenes})
    for sc in scenes:
        spec = TEMPLATES[sc["template"]]
        assert spec.min_items <= len(sc["bullets"]) <= spec.max_items


# ---------------------------------------------------------------- 3연속 방지


def _plain(index):
    return slide(index, f"주제 {index}", LONG)


def test_run_of_same_template_is_broken_by_swapping(tmp_path):
    plan, scenes = run([_plain(i) for i in range(2, 8)], tmp_path)  # 6장 모두 title_bullets 로 선택된다
    t = [s["template"] for s in scenes]
    assert not any(t[i] == t[i + 1] == t[i + 2] for i in range(len(t) - 2))
    assert {"title_bullets", "cards"} == set(t)
    adj = [a for e in plan["slides"] for a in e.get("template_adjust", []) if a]
    assert adj and set(adj) == {"swap_run"}
    assert not [w for w in plan["warnings"] if w["code"] == "template_run"]


def test_swap_is_deterministic(tmp_path):
    results = []
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
        results.append(run([_plain(i) for i in range(2, 8)], tmp_path / name)[1])
    assert [s["template"] for s in results[0]] == [s["template"] for s in results[1]]


def test_steps_and_image_runs_are_not_swapped_only_warned(tmp_path):
    slides = [slide(i, f"설치 절차 {i}", LONG) for i in range(2, 6)]  # 4장 모두 title_keyword steps
    plan, scenes = run(slides, tmp_path)
    assert [s["template"] for s in scenes] == ["steps"] * 4
    runs = [w for w in plan["warnings"] if w["code"] == "template_run"]
    assert runs == [{"code": "template_run", "template": "steps", "scenes": [0, 3], "count": 4}]


def test_ordered_slide_is_never_swapped_to_cards(tmp_path):
    ordered = [slide(i, f"설치 절차 {i}", [f"{n}. 항목 번호 {n}" for n in range(1, 6)]) for i in range(2, 4)]  # 5개: steps 불가
    plan, scenes = run([*ordered, _plain(4), _plain(5)], tmp_path)
    t = [s["template"] for s in scenes]
    assert t[:4] == ["title_bullets"] * 4  # 순서형 4씬은 3연속이어도 그대로 (경고만)
    assert [w["count"] for w in plan["warnings"] if w["code"] == "template_run"] == [4]


def test_split_scenes_from_one_slide_alternate(tmp_path):
    plan, scenes = run([slide(2, "긴 목록", [f"항목 {i} 입니다 길게" for i in range(1, 8)])], tmp_path)
    assert [s["template"] for s in scenes] == ["title_bullets", "cards"]  # 4 + 3
    assert entry(plan, 2)["template_adjust"] == [None, "split_alternate"]


def test_split_alternation_respects_card_item_range(tmp_path):
    # 5개 -> 3 + 2: 둘 다 cards 가 받을 수 있는 개수다
    plan, scenes = run([slide(2, "긴 목록", [f"항목 {i} 입니다 길게" for i in range(1, 6)])], tmp_path)
    assert [len(s["bullets"]) for s in scenes] == [3, 2]
    assert [s["template"] for s in scenes] == ["title_bullets", "cards"]


def test_swap_does_not_create_a_new_run(tmp_path):
    # cards cards [tb tb tb]: 3연속의 마지막을 바꾸면 cards 3연속이 되므로 바꾸지 않고 가운데를 바꿔야 한다
    slides = [slide(2, "열 배치 2", columns=["가", "나", "다"]), slide(3, "열 배치 3", columns=["가", "나", "다"]),
              _plain(4), _plain(5), _plain(6)]
    _, scenes = run(slides, tmp_path)
    t = [s["template"] for s in scenes]
    assert not any(t[i] == t[i + 1] == t[i + 2] for i in range(len(t) - 2)), t


# ---------------------------------------------------------------- plan.json

def test_plan_records_templates_without_body_text(tmp_path):
    plan, scenes = run([slide(2, "비밀스러운제목ABC", ["1. 비밀항목하나", "2. 비밀항목둘"])], tmp_path)
    e = entry(plan, 2)
    assert e["templates"] == ["steps"] and e["template_reasons"] == ["numbered_prefix"] and e["template_adjust"] == [None]
    assert plan["template_counts"] == {"steps": 1}
    text = json.dumps(plan, ensure_ascii=False)
    assert "비밀스러운제목ABC" not in text and "비밀항목" not in text  # 본문 없음
    assert "template_selection" in plan["constants"]


def test_skipped_slides_have_no_template_fields(tmp_path):
    s = slide(2, "표", ["가", "나", "다"])
    s["elements"].append({"type": "table", "box": [0, 0, 10, 10], "rows": [["a"]]})
    plan, _ = run([s, _plain(3)], tmp_path)
    assert "templates" not in entry(plan, 2) and entry(plan, 3)["templates"]

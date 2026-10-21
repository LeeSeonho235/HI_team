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


# S2b: 마지막 본문 슬라이드는 checklist 자격을 따지므로, 시험 대상 슬라이드가 마지막이 되지 않게 문단형(자격 없음) 꼬리 슬라이드를 붙이고
# 돌려주는 씬 목록에서는 그 씬을 뺀다 (plan 에는 남는다)
TAIL = slide(99, "꼬리 슬라이드", plain=["꼬리의 첫 문장입니다. 꼬리의 둘째 문장입니다."])


def run(slides, tmp_path, tail=True):
    data = {"slides": [COVER, *slides, *([TAIL] if tail else [])]}
    src = tmp_path / "in.json"
    src.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    plan = s2s.run_slides_to_scenes(src, tmp_path / "o", llm=None, model_label="mock", say=lambda m: None)
    scenes = json.loads((tmp_path / "o" / "scenes_input.json").read_text(encoding="utf-8"))["scenes"]
    return plan, scenes[:-1] if tail else scenes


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
    plan, scenes = run([slide(2, "작은 항목들", ["가", "나다", "라마바사아자차카타"], kind="char")], tmp_path)  # 제목에 요약/정리 등이 있으면 checklist (S2b)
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


# ---------------------------------------------------------------- S2a: 장식 판정, 화살표 신호


@pytest.mark.parametrize(
    ("text", "decor"),
    [("1", True), ("12", True), ("›", True), ("››", True), ("가", True), ("A", True), ("1.", True), ("A1", True), ("포장", False),
     ("UI", False), ("포장지", False), ("", True)],
)
def test_is_decoration(text, decor):
    assert s2s.is_decoration(text) is decor


def _card_slide(index, names, arrows, title="택배 흐름", glyph="›"):
    """열 배치 카드: 열마다 [번호 장식, 제목, 설명]. 카드 사이에 화살표 요소 arrows 개."""
    s = slide(index, title)
    for i, name in enumerate(names):
        x = 160 + i * 440
        s["elements"] += [_el(x, 300, [_p(str(i + 1))], w=60), _el(x, 400, [_p(name)], w=300), _el(x, 500, [_p(f"{name}을 설명하는 한 문장")], w=300)]
    for i in range(arrows):
        s["elements"].append(_el(160 + i * 440 + 330, 420, [_p(glyph)], w=40))
    return s


def test_two_char_card_title_is_kept_and_numbers_are_dropped(tmp_path):
    plan, scenes = run([_card_slide(2, ["포장", "주소", "배송"], 0)], tmp_path)
    assert scenes[0]["bullets"] == ["포장", "주소", "배송"] and scenes[0]["template"] == "cards"
    assert "1" not in scenes[0]["bullets"]


@pytest.mark.parametrize("n", [2 + 1, 4])
def test_arrow_between_cards_makes_steps(tmp_path, n):
    plan, scenes = run([_card_slide(2, ["포장", "주소", "배송", "도착"][:n], n - 1)], tmp_path)
    assert scenes[0]["template"] == "steps" and entry(plan, 2)["template_reasons"] == ["arrow_signal"]


def test_too_few_arrows_do_not_make_steps(tmp_path):
    plan, scenes = run([_card_slide(2, ["포장", "주소", "배송"], 1)], tmp_path)  # 카드 3개에 화살표 1개 (< n - 1)
    assert scenes[0]["template"] == "cards" and entry(plan, 2)["template_reasons"] == ["columns"]


def test_arrow_needs_two_to_four_cards(tmp_path):
    plan, scenes = run([_card_slide(2, ["포장", "주소", "배송", "도착", "완료"], 4)], tmp_path)
    assert "arrow_signal" not in entry(plan, 2)["template_reasons"] and all(s["template"] != "steps" for s in scenes)


def test_number_prefix_beats_arrow_reason(tmp_path):
    s = _card_slide(2, ["1. 포장", "2. 주소", "3. 배송"], 2)
    plan, _ = run([s], tmp_path)
    assert entry(plan, 2)["template_reasons"] == ["numbered_prefix"]


def test_plan_records_body_filter_constants(tmp_path):
    plan, _ = run([_card_slide(2, ["포장", "주소", "배송"], 2)], tmp_path)
    assert plan["constants"]["body_filter"] == {"decor_max_chars": 2, "keep_two_char_words": True,
                                                "arrow_glyph_count": len(s2s.ARROW_GLYPHS)}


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


def _cols(index, n):
    return slide(index, f"열 배치 {index}", columns=[f"항목{i}" for i in range(n)])


def _runs(templates):
    return [i for i in range(len(templates) - 2) if templates[i] == templates[i + 1] == templates[i + 2]]


def test_swap_does_not_leave_a_new_run_behind_a_fixed_one(tmp_path):
    # 열 5개(3+2), 7개(4+3)는 cards, tb 로 나뉘고, default 5개 문장(tb, cards), 열 4개(cards 1씬), 열 5개(cards, tb) 순서다.
    # 나뉜 뒤: c t c t t c c c t  -> cards 6~8 연속. 가운데 default 씬을 tb 로 바꾸면 tb 4~6 이 새로 생기므로 그 바꿈은 거절하고 다른 씬을 바꾼다
    slides = [_cols(2, 5), _cols(3, 7), slide(4, "기본 목록", [f"항목 {i} 입니다 길게" for i in range(1, 6)]), _cols(5, 4), _cols(6, 5)]
    plan, scenes = run(slides, tmp_path)
    t = [s["template"] for s in scenes]
    assert _runs(t) == [] and not [w for w in plan["warnings"] if w["code"] == "template_run"], t
    assert entry(plan, 4)["template_adjust"] == [None, "split_alternate"]  # default 씬은 그대로, 나뉜 번갈아 배정이 유지된다
    adj = [a for e in plan["slides"] for a in e.get("template_adjust", []) if a]
    assert set(adj) <= {"split_alternate", "swap_run", "swap_family"} and "swap_run" in adj


def test_swap_is_still_accepted_when_it_creates_no_new_violation(tmp_path):
    plan, scenes = run([_plain(i) for i in range(2, 8)], tmp_path)  # 기존 동작: 6장 모두 tb -> 일부를 cards 로
    assert _runs([s["template"] for s in scenes]) == [] and {"swap_run"} <= {a for e in plan["slides"] for a in e.get("template_adjust", []) if a}


# ---------------------------------------------------------------- plan.json

def test_plan_records_templates_without_body_text(tmp_path):
    plan, scenes = run([slide(2, "비밀스러운제목ABC", ["1. 비밀항목하나", "2. 비밀항목둘"])], tmp_path)
    e = entry(plan, 2)
    assert e["templates"] == ["steps"] and e["template_reasons"] == ["numbered_prefix"] and e["template_adjust"] == [None]
    assert plan["template_counts"] == {"steps": 1, "title_bullets": 1}  # + 꼬리 슬라이드
    text = json.dumps(plan, ensure_ascii=False)
    assert "비밀스러운제목ABC" not in text and "비밀항목" not in text  # 본문 없음
    assert "template_selection" in plan["constants"]


def test_skipped_slides_have_no_template_fields(tmp_path):
    s = slide(2, "표", ["가", "나", "다"])
    s["elements"].append({"type": "table", "box": [0, 0, 10, 10], "rows": [["a"]]})
    plan, _ = run([s, _plain(3)], tmp_path)
    assert "templates" not in entry(plan, 2) and entry(plan, 3)["templates"]


# ---------------------------------------------------------------- S2b: checklist, definition, big_statement 선택 규칙


def tpl(plan, scenes, index=2):
    return entry(plan, index)["templates"], entry(plan, index)["template_reasons"], entry(plan, index)["template_rejects"]


@pytest.mark.parametrize("kw", s2s.CHECKLIST_TITLE_KEYWORDS)
def test_title_keyword_makes_checklist(tmp_path, kw):
    plan, scenes = run([slide(2, f"오늘의 {kw}", ["첫째 항목입니다", "둘째 항목입니다", "셋째 항목입니다"])], tmp_path)
    assert scenes[0]["template"] == "checklist" and entry(plan, 2)["template_reasons"] == ["summary_title"]
    assert scenes[0]["bullets"] == ["첫째 항목입니다", "둘째 항목입니다", "셋째 항목입니다"]


def test_checklist_items_are_never_cut_to_15_chars(tmp_path):
    item = "가나다라마바사아자차카타하가나다라마바사아자차카타"[:24]
    plan, scenes = run([slide(2, "핵심 정리", [item, "짧은 항목"])], tmp_path)
    assert scenes[0]["template"] == "checklist" and scenes[0]["bullets"][0] == item and len(item) == 24
    assert entry(plan, 2)["shortened_keywords"] == []


def test_checklist_too_long_item_is_rejected_with_a_code_and_falls_back(tmp_path):
    long25 = "가나다라마바사아자차카타하가나다라마바사아자차카타"[:25]
    plan, scenes = run([slide(2, "핵심 정리", [long25, "짧은 항목"])], tmp_path)
    t, reasons, rejects = tpl(plan, scenes)
    assert t == ["title_bullets"] and reasons == ["default"] and rejects == [["checklist_item_too_long"]]
    assert all(len(b) <= 15 for b in scenes[0]["bullets"])


@pytest.mark.parametrize(("n", "code"), [(1, "checklist_item_count"), (5, "checklist_item_count")])
def test_checklist_needs_two_to_four_items(tmp_path, n, code):
    plan, scenes = run([slide(2, "핵심 정리", [f"항목 {i} 입니다" for i in range(n)])], tmp_path)
    assert "checklist" not in [s["template"] for s in scenes] and code in entry(plan, 2)["template_rejects"][0]


def test_checklist_title_keyword_on_prose_is_rejected(tmp_path):
    plan, scenes = run([slide(2, "결론", plain=["첫 문장입니다. 둘째 문장입니다. 셋째 문장입니다."])], tmp_path)
    assert scenes[0]["template"] == "title_bullets" and entry(plan, 2)["template_rejects"] == [["checklist_not_items"]]


def test_last_body_slide_with_short_items_makes_checklist(tmp_path):
    plan, scenes = run([_plain(2), slide(3, "마무리", ["첫째 항목", "둘째 항목", "셋째 항목"])], tmp_path, tail=False)
    assert scenes[-1]["template"] == "checklist" and entry(plan, 3)["template_reasons"] == ["last_slide_short"]
    assert scenes[0]["template"] != "checklist"  # 마지막이 아니고 제목 키워드도 없으면 checklist 가 아니다


def test_not_last_slide_without_keyword_is_not_checklist(tmp_path):
    plan, scenes = run([slide(2, "마무리", ["첫째 항목", "둘째 항목", "셋째 항목"]), _plain(3)], tmp_path, tail=False)
    assert scenes[0]["template"] != "checklist"


def test_last_slide_with_long_item_is_rejected_with_a_code(tmp_path):
    plan, scenes = run([slide(2, "마무리", ["가나다라마바사아자차카타하가나다라마바사아자차카타하", "짧은 항목"])], tmp_path, tail=False)
    assert scenes[-1]["template"] != "checklist" and entry(plan, 2)["template_rejects"] == [["checklist_item_too_long"]]


def test_steps_beats_checklist(tmp_path):
    plan, scenes = run([slide(2, "정리 순서", ["첫째 항목입니다", "둘째 항목입니다", "셋째 항목입니다"])], tmp_path)
    assert scenes[0]["template"] == "steps" and entry(plan, 2)["template_reasons"] == ["title_keyword"]


@pytest.mark.parametrize("colon", [":", "："])
def test_colon_pair_makes_definition(tmp_path, colon):
    plan, scenes = run([slide(2, "용어", [f"프로토콜{colon} 통신을 위해 정해 둔 약속"])], tmp_path)
    assert scenes[0]["template"] == "definition" and scenes[0]["bullets"] == ["프로토콜", "통신을 위해 정해 둔 약속"]
    assert entry(plan, 2)["template_reasons"] == ["term_colon_pair"]


def test_definition_limits_are_inclusive_and_rejects_have_codes(tmp_path):
    term15, term16 = "가" * 15, "가" * 16
    def45, def46 = "나" * 45, "나" * 46
    ok_plan, ok = run([slide(2, "용어", [f"{term15}: {def45}"])], tmp_path)
    assert ok[0]["template"] == "definition" and [len(b) for b in ok[0]["bullets"]] == [15, 45]
    (tmp_path / "t").mkdir()
    plan, scenes = run([slide(2, "용어", [f"{term16}: 정의"])], tmp_path / "t")
    assert scenes[0]["template"] != "definition" and entry(plan, 2)["template_rejects"] == [["definition_term_too_long"]]
    (tmp_path / "d").mkdir()
    plan, scenes = run([slide(2, "용어", [f"용어: {def46}"])], tmp_path / "d")
    assert scenes[0]["template"] != "definition" and entry(plan, 2)["template_rejects"] == [["definition_def_too_long"]]


@pytest.mark.parametrize(
    "bullets",
    [["10:30 시작"], ["http://example.com 주소"], ["참고: 보조 설명입니다"], ["용어: 정의 하나", "용어 둘: 정의 둘"], ["콜론 없는 항목"]],
)
def test_non_pairs_are_not_definitions(tmp_path, bullets):
    plan, scenes = run([slide(2, "용어", bullets)], tmp_path)
    assert "definition" not in [s["template"] for s in scenes]


def test_prose_is_never_split_into_a_definition(tmp_path):
    plan, scenes = run([slide(2, "용어", plain=["프로토콜: 통신 약속입니다. 둘째 문장도 있습니다."])], tmp_path)
    assert scenes[0]["template"] == "title_bullets"


def test_single_sentence_makes_big_statement(tmp_path):
    sentence = "네트워크는 계층으로 나뉘어 있다."
    plan, scenes = run([slide(2, "핵심 한 줄", plain=[sentence])], tmp_path)
    assert scenes[0]["template"] == "big_statement" and scenes[0]["bullets"] == [sentence]
    assert entry(plan, 2)["template_reasons"] == ["single_statement"]


def test_big_statement_length_period_and_sentence_count(tmp_path):
    ok40 = "가" * 39 + "."
    plan, scenes = run([slide(2, "한 줄", plain=[ok40])], tmp_path)
    assert scenes[0]["template"] == "big_statement" and len(scenes[0]["bullets"][0]) == 40
    for name, text, code in (("a", "가" * 40 + ".", ["statement_too_long"]), ("b", "마침표 없는 한 줄", []),
                             ("c", "첫 문장입니다. 둘째 문장입니다.", [])):
        (tmp_path / name).mkdir()
        plan, scenes = run([slide(2, "한 줄", plain=[text])], tmp_path / name)
        assert scenes[0]["template"] == "title_bullets" and entry(plan, 2)["template_rejects"] == [code]


def test_definition_beats_big_statement(tmp_path):
    plan, scenes = run([slide(2, "용어", ["프로토콜: 통신을 위한 약속이다."])], tmp_path)
    assert scenes[0]["template"] == "definition" and entry(plan, 2)["template_reasons"] == ["term_colon_pair"]


def test_big_statement_with_a_usable_picture_stays_image_focus(tmp_path):
    import struct
    import zlib

    raw = b"".join(b"\x00" + b"\xff\x00\x00" * 600 for _ in range(400))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)  # noqa: E731
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 600, 400, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    (tmp_path / "media").mkdir()
    (tmp_path / "media" / "p.png").write_bytes(png)
    s = slide(2, "한 줄", plain=["네트워크는 계층으로 나뉘어 있다."])
    s["elements"].append({"type": "image", "box": [900, 300, 800, 500], "path": "media/p.png", "pixel_size": [600, 400],
                          "display_size_emu": [8000000, 5000000]})
    plan, scenes = run([s], tmp_path)
    assert scenes[0]["template"] == "image_focus"


# ---------------------------------------------------------------- S2b: 후보 목록 안에서만 바꾸는 연속 방지


def _statement(index):
    return slide(index, f"한 줄 {index}", plain=[f"{index}번째 핵심 문장이다."])


def _divider(index):
    return slide(index, f"구분 {index}")


def test_big_statement_next_to_a_section_title_is_swapped_away(tmp_path):
    cols = slide(5, "세 가지", columns=["빠르다", "가볍다", "저렴하다"])
    plan, scenes = run([_plain(2), _divider(3), _statement(4), cols], tmp_path)
    t = [s["template"] for s in scenes]
    assert "big_statement" not in t and t[t.index("section_title") + 1] == "title_bullets"
    assert entry(plan, 4)["template_adjust"] == ["swap_dark"] and entry(plan, 4)["template_reasons"] == ["single_statement"]


def test_dark_neighbor_that_cannot_be_fixed_without_a_new_run_is_only_warned(tmp_path):
    plan, scenes = run([_plain(2), _divider(3), _statement(4), _plain(5), _plain(6)], tmp_path)  # 바꾸면 title_bullets 3연속이 생긴다
    t = [s["template"] for s in scenes]
    assert t[t.index("section_title") + 1] == "big_statement"
    assert {"code": "dark_adjacent", "scenes": [t.index("section_title"), t.index("section_title") + 1]} in plan["warnings"]


def test_two_adjacent_big_statements_are_separated(tmp_path):
    plan, scenes = run([_plain(2), _statement(3), _statement(4), _plain(5)], tmp_path)
    t = [s["template"] for s in scenes]
    assert not any(a == b == "big_statement" for a, b in zip(t, t[1:])) and t.count("big_statement") == 1


def test_big_statement_not_next_to_dark_is_kept(tmp_path):
    plan, scenes = run([_plain(2), _statement(3), _plain(4)], tmp_path)
    assert [s["template"] for s in scenes].count("big_statement") == 1


def test_card_family_run_is_broken_choosing_default_reason_scene_first(tmp_path):
    split = slide(2, "긴 목록", [f"항목 {i} 입니다 길게" for i in range(1, 6)])  # 3 + 2 -> title_bullets, cards (default 근거)
    cols = slide(3, "세 가지", columns=["빠르다", "가볍다", "저렴하다"])  # cards (columns)
    steps = slide(4, "설치 안내", ["1. 파일 열기", "2) 내용 고치기", "3. 저장하기"])  # steps (강한 신호)
    plan, scenes = run([split, cols, steps], tmp_path)
    assert [s["template"] for s in scenes] == ["title_bullets", "title_bullets", "cards", "steps"]
    assert entry(plan, 2)["template_adjust"] == [None, "swap_family"]  # default 근거 씬(나뉜 둘째 씬)이 바뀌고 columns 근거 씬은 그대로
    assert entry(plan, 3)["template_adjust"] == [None] and not [w for w in plan["warnings"] if w["code"] == "template_run"]


def test_strong_scenes_are_only_warned(tmp_path):
    slides = [slide(i, f"설치 절차 {i}", LONG) for i in range(2, 4)] + [slide(4, "핵심 정리", ["첫째 항목입니다", "둘째 항목입니다"])]
    plan, scenes = run(slides, tmp_path)
    assert [s["template"] for s in scenes] == ["steps", "steps", "checklist"]  # 카드형 3연속이지만 모두 강한 신호
    assert [w for w in plan["warnings"] if w["code"] == "template_run"] == [
        {"code": "template_run", "template": "card_family", "scenes": [0, 2], "count": 3}]
    assert entry(plan, 4)["template_adjust"] == [None]


def test_weak_checklist_is_demoted_when_it_would_be_a_third_card_family_scene(tmp_path):
    steps = [slide(i, f"설치 절차 {i}", LONG) for i in range(2, 4)]
    last = slide(4, "마무리", ["첫째 항목", "둘째 항목", "셋째 항목"])  # last_slide_short: 약한 근거
    plan, scenes = run([*steps, last], tmp_path, tail=False)
    assert [s["template"] for s in scenes] == ["steps", "steps", "title_bullets"]
    assert entry(plan, 4)["template_reasons"] == ["last_slide_short"] and entry(plan, 4)["template_adjust"] == ["swap_family"]


def test_candidates_are_recorded_and_swaps_stay_inside_them(tmp_path):
    plan, scenes = run([slide(2, "용어", ["프로토콜: 통신 약속"]), _plain(3)], tmp_path)
    cands = entry(plan, 2)["template_candidates"][0]
    assert cands[0] == "definition" and set(cands) <= {"definition", "title_bullets", "cards"}
    for e in plan["slides"]:
        for t, c in zip(e.get("templates", []), e.get("template_candidates", []), strict=True):
            assert t in c


def test_demotion_uses_the_legacy_keywords_that_fit_the_old_limit(tmp_path):
    # big_statement(40자) 가 title_bullets 로 바뀌면 키워드는 15자 이내 원문 부분 문자열이어야 한다
    sentence = "네트워크는 계층으로 나뉘어 있다는 사실이 핵심이다."
    plan, scenes = run([_plain(2), _divider(3), slide(4, "한 줄", plain=[sentence])], tmp_path)
    sc = scenes[scenes.index(next(s for s in scenes if s["title"] == "한 줄"))]
    assert sc["template"] == "title_bullets" and all(len(b) <= 15 and b in sentence for b in sc["bullets"])
    assert entry(plan, 4)["template_adjust"] == ["swap_dark"]
    assert entry(plan, 4)["shortened_keywords"]  # 줄인 기록도 그 후보의 것으로 바뀐다


# ---------------------------------------------------------------- S2b: 불변식 (원문 부분 문자열, 한도, 본문 없음, 결정성)


def _mixed_deck():
    return [
        slide(2, "오늘의 핵심 요약", ["첫째 항목입니다", "둘째 항목입니다", "셋째 항목입니다"]),
        slide(3, "용어", ["프로토콜: 통신을 위해 정해 둔 약속"]),
        slide(4, "한 줄", plain=["계층으로 나누면 쉬워진다."]),
        slide(7, "목록", columns=["빠르다", "가볍다", "저렴하다"]),
        _divider(5),
        _statement(6),
        slide(8, "설치 절차", LONG),
        slide(9, "마무리", ["가나다라마바사아자차카타하가나다라마바사", "짧은 항목", "또 짧은 항목"]),
    ]


def test_new_template_keywords_are_verbatim_and_within_limits(tmp_path):
    data = {"slides": [COVER, *_mixed_deck()]}
    plan, scenes = run(_mixed_deck(), tmp_path, tail=False)
    corpus = [s2s.norm(e["text"]) for sl in data["slides"] for e in sl["elements"] if e["type"] == "text"]
    assert {"checklist", "definition", "big_statement"} <= {s["template"] for s in scenes}  # 합성 덱은 새 템플릿을 실제로 쓴다
    assert sg.validate_slides({"scenes": scenes})
    for sc in scenes:
        spec = TEMPLATES[sc["template"]]
        assert spec.min_items <= len(sc["bullets"]) <= spec.max_items
        for i, b in enumerate(sc["bullets"]):
            assert len(b) <= spec.max_chars(i) and any(b in c for c in corpus), (sc["template"], b)


def test_new_templates_never_shorten_their_text(tmp_path):
    plan, scenes = run(_mixed_deck(), tmp_path, tail=False)
    for e in plan["slides"]:
        for j, t in enumerate(e.get("templates", [])):
            if t in ("checklist", "definition", "big_statement"):
                assert not [s for s in e["shortened_keywords"] if s["scene"] == j], (e["index"], t)


def test_selection_is_deterministic_and_plan_has_codes_only(tmp_path):
    outs = []
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
        outs.append(run(_mixed_deck(), tmp_path / name, tail=False))
    assert outs[0][1] == outs[1][1] and outs[0][0]["slides"] == outs[1][0]["slides"]
    text = json.dumps(outs[0][0], ensure_ascii=False)
    for secret in ("프로토콜", "통신을 위해", "계층으로 나누면", "첫째 항목입니다", "저렴하다"):
        assert secret not in text
    cons = outs[0][0]["constants"]["template_selection"]
    assert cons["checklist"]["item_max_chars"] == 24 and cons["definition"] == {"term_max_chars": 15, "def_max_chars": 45}
    assert cons["big_statement"]["max_chars"] == 40 and "priority" in cons


def test_scene_prompts_do_not_depend_on_template_except_for_the_three_new_ones(tmp_path):
    """대본 프롬프트(와 TTS·대본 캐시 키)는 title_bullets, cards, steps 에서 같고 새 3종에서만 다르다."""
    plan, scenes = run(_mixed_deck(), tmp_path, tail=False)
    seen = set()
    for sc in scenes:
        sc = {**sc, "role": sc.get("role", "body"), "target_chars": sc.get("target_chars", 200)}
        base = sg.build_prompts({**sc, "template": "title_bullets"})
        same = sg.build_prompts(sc) == base
        seen.add(sc["template"])
        if sc["template"] in ("title_bullets", "cards", "steps", "section_title", "image_focus"):
            assert same, sc["template"]
        elif sc["template"] in ("checklist", "definition", "big_statement"):
            assert not same, sc["template"]  # 이 씬들의 대본 캐시는 새로 만들어진다 (프롬프트에 화면 종류가 들어간다)
    assert {"checklist", "definition", "big_statement"} <= seen

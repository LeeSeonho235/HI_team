"""D1b-2: 표지와 title_only 슬라이드가 section_title 씬이 된다 (label, 번호, 끝 구분 제거, 불변식). 합성 slides.json 만 쓴다. 실제 호출 없음."""

import json
import socket
import urllib.request

import pytest

from core.config import REPO_ROOT
from media.pptx_parse import parse_pptx
from media.templates import MAX_LABEL_CHARS
from pipeline import script_gen as sg
from pipeline import slides_to_scenes as s2s


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("테스트에서 실제 네트워크 접근 시도")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)


def tx(paras, y=100, bullet=False, x=100):
    """paras: 문자열 또는 [(문자열, font_pt)] 목록. 한 요소(text 상자)로 만든다."""
    items = [(paras, None)] if isinstance(paras, str) else [(p, None) if isinstance(p, str) else p for p in paras]
    return {
        "type": "text", "name": "t", "box": [x, y, 800, 100], "text": "\n".join(t for t, _ in items),
        "paragraphs": [{"text": t, "level": 0, "bullet": bullet, "font_pt": pt} for t, pt in items],
    }  # fmt: skip


def slide(n, *elements, notes=""):
    return {"index": n, "notes": notes, "elements": list(elements), "stats": {"empty_shape_count": 0}}


def body(n, title, section=None):
    """본문 슬라이드. section 이 있으면 'SECTION n · 이름' 라벨 요소를 붙인다."""
    els = [tx(title, 60), tx(["첫째 항목", "둘째 항목"], 300, bullet=True)]
    if section:
        els.insert(0, tx(f"SECTION {n} · {section}", 10))
    return slide(n, *els)


def divider(n, title, notes=""):
    return slide(n, tx(title, 60), notes=notes)


def cover(*paras, notes=""):
    return slide(1, *[tx([p], 100 + 150 * i) for i, p in enumerate(paras)], notes=notes)


def convert(*slides):
    outcomes, scenes = s2s.convert_deck({"slides": list(slides)}, s2s.Chooser())
    return outcomes, scenes


def plan_of(outcomes, scenes):
    return s2s.build_plan(outcomes, scenes, {"model": "mock", "calls": 0, "eligible": 0})


def by_index(outcomes):
    return {o.index: o for o in outcomes}


# ---------------------------------------------------------------- 표지


def test_cover_title_is_the_largest_font_paragraph():
    c = cover(("발표자: 홍길동", 14), ("진짜 제목", 48), ("부제목", 24))
    oc, scenes = convert(c, body(2, "본문"))
    sc = scenes[0]
    assert sc["title"] == "진짜 제목" and sc["template"] == "section_title" and sc["bullets"] == []
    assert "image" not in sc and "label" not in sc  # 표지에는 label 을 붙이지 않는다
    assert "발표자: 홍길동." in sc["source_text"] and "부제목." in sc["source_text"] and "진짜 제목" not in sc["source_text"]
    assert (sc["role"], sc["target_chars"]) == ("intro", 100)
    assert by_index(oc)[1].action == "converted" and by_index(oc)[1].reason == "cover"


def test_cover_title_tie_takes_the_first_paragraph():
    _, scenes = convert(cover(("첫 문단", 30), ("둘째 문단", 30), ("셋째 문단", 20)), body(2, "본문"))
    assert scenes[0]["title"] == "첫 문단"


def test_cover_title_unknown_font_comes_after_known_sizes():
    _, scenes = convert(cover(("크기 모름", None), ("크기 아는 문단", 12)), body(2, "본문"))
    assert scenes[0]["title"] == "크기 아는 문단"
    _, scenes = convert(cover(("첫 문단", None), ("둘째 문단", None)), body(2, "본문"))
    assert scenes[0]["title"] == "첫 문단"  # 모두 모르면 첫 문단


def test_cover_notes_go_to_source_text_and_greetings_are_dropped():
    _, scenes = convert(cover(("제목", 40), ("부제", 20), notes="안녕하세요 여러분. 오늘 주제를 소개해요. 감사합니다."), body(2, "본문"))
    src = scenes[0]["source_text"]
    assert "오늘 주제를 소개해요" in src and "부제." in src and "감사합니다" not in src
    assert src.index("오늘 주제를 소개해요") < src.index("부제.")  # 노트가 먼저


def test_cover_section_is_its_title_but_not_numbered_or_normalized():
    # 본문 section 이 표지 제목과 키가 같아도 표지와 합쳐지지 않고, 번호는 표지를 세지 않는다
    oc, scenes = convert(cover(("개요", 40)), divider(2, "소개"), body(3, "개요 슬라이드", section="개 요"))
    assert scenes[0]["section"] == "개요"
    assert scenes[1]["section"] == "개 요"  # 표지가 먼저 나왔지만 첫 철자를 빼앗지 못한다
    assert scenes[1]["label"] == "SECTION 1 · 개 요"  # 표지를 건너뛰고 1부터
    assert sum(o.section_merged for o in oc) == 0


def test_cover_title_over_30_falls_back_to_merge_into_first_body_scene():
    long = "가" * (s2s.COVER_TITLE_MAX_CHARS + 1)
    oc, scenes = convert(cover((long, 40), ("부제", 20)), body(2, "본문 하나"), body(3, "본문 둘"))
    c = by_index(oc)[1]
    assert (c.action, c.reason) == ("merged_into_intro", "cover") and c.scenes == []
    assert {"code": "cover_title_too_long", "chars": 31} in c.warnings
    assert all(sc["template"] != "section_title" for sc in scenes)
    assert scenes[0]["source_text"].startswith(long) and "부제." in scenes[0]["source_text"]
    assert (scenes[0]["role"], scenes[0]["target_chars"]) == ("intro", 230)  # 옛 동작 그대로
    raw = json.dumps(plan_of(oc, scenes), ensure_ascii=False)
    assert long not in raw  # 글자 수만 남는다


def test_cover_title_exactly_30_is_a_scene():
    title = "나" * s2s.COVER_TITLE_MAX_CHARS
    oc, scenes = convert(cover((title, 40)), body(2, "본문"))
    assert scenes[0]["template"] == "section_title" and by_index(oc)[1].warnings == []


def test_cover_makes_the_old_first_body_scene_a_body_scene():
    _, scenes = convert(cover(("제목", 40)), body(2, "본문 하나"), body(3, "본문 둘"))
    assert [(s["role"], s["target_chars"]) for s in scenes] == [("intro", 100), ("body", 200), ("outro", 230)]


def test_cover_picture_is_still_ignored():
    pic = {"type": "image", "box": [0, 0, 100, 100], "path": "media/x.png", "pixel_size": [800, 600]}
    oc, scenes = convert(slide(1, tx("제목", 400), pic), body(2, "본문"))
    assert {"code": "cover_image_ignored", "count": 1} in by_index(oc)[1].warnings and "image" not in scenes[0]


# 표지 판정 완화 (글 요소 최대 5개, 합계 120자, 글머리 없음) 와 줄바꿈된 제목 묶기


def _short_cover(n):
    """짧은 글 요소 n 개짜리 첫 슬라이드 (제목 하나가 가장 크다)."""
    return cover(*[(f"문구 {i}", 60 if i == 1 else 20) for i in range(1, n + 1)])


@pytest.mark.parametrize("n", [1, 3, 4, 5])
def test_cover_accepts_up_to_five_text_elements(n):
    oc, scenes = convert(_short_cover(n), body(2, "본문"))
    assert scenes[0]["template"] == "section_title" and scenes[0]["title"] == "문구 1"
    assert by_index(oc)[1].reason == "cover" and s2s.COVER_MAX_ELEMENTS == 5


def test_cover_rejects_six_text_elements():
    oc, scenes = convert(_short_cover(6), body(2, "본문"))
    assert by_index(oc)[1].reason != "cover" and scenes[0]["template"] != "section_title"


def test_cover_rejects_a_long_prose_paragraph_even_with_few_elements():
    oc, scenes = convert(cover(("제목", 40), ("가" * 120, 20)), body(2, "본문"))  # 합계 122자 > 120
    assert by_index(oc)[1].reason != "cover" and all(s["template"] != "section_title" for s in scenes)
    oc, scenes = convert(cover(("제목", 40), ("가" * 118, 20)), body(2, "본문"))  # 합계 정확히 120자는 표지
    assert by_index(oc)[1].reason == "cover"


def test_cover_total_chars_limit_still_applies_to_five_elements():
    oc, _ = convert(cover(*[("가" * 25, 20 + i) for i in range(5)]), body(2, "본문"))  # 125자
    assert by_index(oc)[1].reason != "cover"


def test_cover_with_bullets_is_not_a_cover():
    first = slide(1, tx("제목", 60), tx(["첫째", "둘째"], 300, bullet=True), tx("부제", 500))
    oc, scenes = convert(first, body(2, "본문"))
    assert by_index(oc)[1].reason != "cover" and scenes[0]["template"] != "section_title"


def test_cover_with_unknown_font_sizes_takes_the_first_paragraph_with_four_elements():
    oc, scenes = convert(cover(("첫 줄", None), ("둘째 줄", None), ("셋째 줄", None), ("넷째 줄", None)), body(2, "본문"))
    assert scenes[0]["title"] == "첫 줄" and by_index(oc)[1].reason == "cover"
    assert "둘째 줄." in scenes[0]["source_text"] and "넷째 줄." in scenes[0]["source_text"]


def test_cover_title_over_30_with_four_elements_falls_back():
    long = "가" * (s2s.COVER_TITLE_MAX_CHARS + 1)
    oc, scenes = convert(cover(("라벨", 14), (long, 60), ("부제", 22), ("발표자", 14)), body(2, "본문"))
    c = by_index(oc)[1]
    assert (c.action, c.reason) == ("merged_into_intro", "cover") and {"code": "cover_title_too_long", "chars": 31} in c.warnings
    assert all(sc["template"] != "section_title" for sc in scenes) and scenes[0]["source_text"].startswith("라벨.")


def api_adult_like_cover(notes=""):
    """상단 라벨, 두 줄(60pt) 큰 제목, 부제, 발표자 줄 + 큰 그림 (4요소, 문단 5개)."""
    pic = {"type": "image", "box": [1040, 220, 720, 640], "path": "media/x.png", "pixel_size": [1440, 1280]}
    return slide(1, tx([("입문 세미나", 14)], 289), tx([("API", 60), ("이해하기", 60)], 360), tx([("부제 한 줄입니다", 22)], 656),
                 tx([("발표자 소개 줄", 14)], 749), pic, notes=notes)


def test_cover_joins_adjacent_paragraphs_with_the_largest_equal_font_into_one_title():
    oc, scenes = convert(api_adult_like_cover(), body(2, "본문"))
    sc, c = scenes[0], by_index(oc)[1]
    assert sc["title"] == "API 이해하기" and sc["section"] == "API 이해하기" and sc["template"] == "section_title"
    assert "입문 세미나." in sc["source_text"] and "부제 한 줄입니다." in sc["source_text"] and "이해하기" not in sc["source_text"]
    assert c.reason == "cover" and {"code": "cover_image_ignored", "count": 1} in c.warnings and "image" not in sc
    assert "label" not in sc and sc["theme"] == "burgundy" and (sc["role"], sc["target_chars"]) == ("intro", 100)


def test_cover_does_not_join_across_elements_or_different_sizes_or_unknown_sizes():
    _, scenes = convert(slide(1, tx([("가", 60)], 100), tx([("나", 60)], 300)), body(2, "본문"))
    assert scenes[0]["title"] == "가"  # 요소가 다르면 묶지 않는다 (기존 규칙)
    _, scenes = convert(slide(1, tx([("가", 60), ("나", 40)], 100)), body(2, "본문"))
    assert scenes[0]["title"] == "가"
    _, scenes = convert(slide(1, tx([("가", None), ("나", None)], 100)), body(2, "본문"))
    assert scenes[0]["title"] == "가"  # 크기를 모르면 묶지 않는다


def test_cover_joined_title_counts_toward_the_30_char_limit():
    half = "가" * 16  # 16 + 공백 + 16 = 33자
    oc, scenes = convert(slide(1, tx([(half, 60), (half, 60)], 100), tx([("부제", 20)], 300)), body(2, "본문"))
    assert by_index(oc)[1].action == "merged_into_intro" and {"code": "cover_title_too_long", "chars": 33} in by_index(oc)[1].warnings
    assert all(sc["template"] != "section_title" for sc in scenes)


def test_relaxed_cover_plan_has_no_body_text():
    oc, scenes = convert(api_adult_like_cover(notes="안녕하세요. 오늘은 API를 소개해요."), body(2, "본문"))
    raw = json.dumps(plan_of(oc, scenes), ensure_ascii=False)
    assert "API 이해하기" not in raw and "입문 세미나" not in raw


# ---------------------------------------------------------------- title_only 구분 슬라이드


def test_title_only_becomes_section_title_with_notes_as_source_text():
    oc, scenes = convert(body(1, "본문 하나"), divider(2, "새 주제", notes="이제 새 주제로 넘어가요."), body(3, "본문 둘"))
    sc = scenes[1]
    assert sc["template"] == "section_title" and sc["bullets"] == [] and sc["title"] == "새 주제"
    assert sc["source_text"] == "이제 새 주제로 넘어가요." and "image" not in sc
    assert (sc["role"], sc["target_chars"]) == ("body", 60)
    assert by_index(oc)[2].reasons == ["title_only"] and by_index(oc)[2].notes_used is True


def test_divider_does_not_change_following_section_and_takes_the_next_one():
    _, scenes = convert(body(1, "본문 하나"), divider(2, "실제 사례"), body(3, "본문 둘"), body(4, "본문 셋"))
    assert [s["section"] for s in scenes] == ["본문 하나", "본문 둘", "본문 둘", "본문 셋"]
    assert "실제 사례" not in {s["section"] for s in scenes}  # 자기 제목은 section 이 아니다


def test_title_only_with_a_label_element_uses_that_section():
    d = slide(2, tx("SECTION 2 · 하위 계층", 10), tx("그림 설명", 60))
    _, scenes = convert(body(1, "본문 하나"), d, body(3, "본문 둘"))
    assert scenes[1]["section"] == "하위 계층" and scenes[1]["label"] == "SECTION 2 · 하위 계층"


def test_title_only_with_a_usable_picture_stays_image_focus(tmp_path):
    from PIL import Image

    (tmp_path / "media").mkdir()
    Image.new("RGB", (800, 600), (1, 2, 3)).save(tmp_path / "media" / "f.png")
    pic = {"type": "image", "box": [0, 500, 1000, 500], "path": "media/f.png", "pixel_size": [800, 600], "display_size_emu": [1, 1]}
    data = {"slide_size": {"canvas": [1920, 1080]}, "slides": [body(1, "본문 하나"), slide(2, tx("그림 제목", 60), pic), body(3, "본문 둘")]}
    _, scenes = s2s.convert_deck(data, s2s.Chooser(), tmp_path)
    assert scenes[1]["template"] == "image_focus" and "label" not in scenes[1]


def test_label_numbers_follow_first_appearance_of_normalized_names():
    # 섹션: A(1) B(2) A 가 다시(1) C(3). 구분 씬은 다음 씬의 섹션 번호를 쓴다
    slides = [body(1, "a 1", "인수 와 값"), divider(2, "구분 둘"), body(3, "b 1", "반환값"), divider(4, "구분 셋"),
              body(5, "a 2", "인수와값"), divider(6, "구분 넷"), body(7, "c 1", "라이브러리")]
    _, scenes = convert(*slides)
    labels = [s.get("label") for s in scenes if s["template"] == "section_title"]
    assert labels == ["SECTION 2 · 반환값", "SECTION 1 · 인수 와 값", "SECTION 3 · 라이브러리"]  # 이름은 정규화(첫 철자) 뒤


def test_label_over_40_chars_falls_back_to_section_n_only():
    name = "긴" * (MAX_LABEL_CHARS - len("SECTION 2 · ") + 1)
    _, scenes = convert(body(1, "앞 본문"), divider(2, "구분"), body(3, "본문", section=name))
    assert scenes[1]["label"] == "SECTION 2"
    ok = "짧" * (MAX_LABEL_CHARS - len("SECTION 2 · "))  # 정확히 40자는 그대로
    _, scenes = convert(body(1, "앞 본문"), divider(2, "구분"), body(3, "본문", section=ok))
    assert len(scenes[1]["label"]) == MAX_LABEL_CHARS and scenes[1]["label"].endswith(ok)


def test_labels_are_valid_for_script_gen():
    _, scenes = convert(cover(("제목", 40)), divider(2, "구분"), body(3, "본문"))
    assert [s.get("label") for s in sg.validate_slides({"scenes": scenes})] == [None, "SECTION 1 · 본문", None]


# ---------------------------------------------------------------- 건너뛰기 사유


def test_slide_without_any_text_is_no_text():
    oc, scenes = convert(body(1, "본문 하나"), slide(2), body(3, "본문 둘"))
    assert (by_index(oc)[2].action, by_index(oc)[2].reason) == ("skipped", "no_text") and len(scenes) == 2


@pytest.mark.parametrize("title", ["감사합니다", "경청해 주셔서 감사합니다", "질문 있으신가요?"])
def test_greeting_title_only_is_greeting_only(title):
    oc, scenes = convert(body(1, "본문 하나"), divider(2, title), body(3, "본문 둘"))
    assert (by_index(oc)[2].action, by_index(oc)[2].reason) == ("skipped", "greeting_only") and len(scenes) == 2


def test_long_title_containing_greeting_words_is_still_a_divider():
    title = "감사합니다 라는 말의 역사와 유래를 알아보는 아주 긴 제목의 구분 슬라이드"
    assert len(title) > s2s.GREETING_MAX_CHARS
    _, scenes = convert(body(1, "본문 하나"), divider(2, title), body(3, "본문 둘"))
    assert scenes[1]["template"] == "section_title"


# ---------------------------------------------------------------- 끝 구분 제거, 불변식


@pytest.mark.parametrize("n_tail", [1, 2])
def test_trailing_dividers_are_removed_and_counted(n_tail):
    tail = [divider(3 + i, f"끝 구분 {i}") for i in range(n_tail)]
    oc, scenes = convert(body(1, "본문 하나"), body(2, "본문 둘"), *tail)
    assert [s["template"] for s in scenes] != [] and scenes[-1]["template"] != "section_title"
    assert scenes[-1]["role"] == "outro" and len(scenes) == 2
    for i in range(n_tail):
        o = by_index(oc)[3 + i]
        assert (o.action, o.reason) == ("skipped", "trailing_divider_skipped") and o.scenes == []
        assert o.warnings == [{"code": "trailing_divider_skipped", "count": 1}]
    plan = plan_of(oc, scenes)
    assert {"code": "trailing_divider_skipped", "count": n_tail} in plan["warnings"]
    assert plan["summary"]["skipped"] == n_tail


def test_middle_dividers_are_kept():
    _, scenes = convert(body(1, "본문 하나"), divider(2, "가운데"), body(3, "본문 둘"))
    assert [s["template"] for s in scenes].count("section_title") == 1


def test_cover_only_deck_keeps_the_old_cover_only_behaviour():
    oc, scenes = convert(cover(("제목", 40), ("부제", 20)))
    assert scenes == [] and (by_index(oc)[1].action, by_index(oc)[1].reason) == ("skipped", "cover_only")
    assert not [w for w in by_index(oc)[1].warnings if w["code"] == "trailing_divider_skipped"]


def test_cover_followed_only_by_a_divider_is_cover_only_plus_trailing_divider():
    oc, scenes = convert(cover(("제목", 40)), divider(2, "구분"))
    assert scenes == []
    assert by_index(oc)[2].reason == "trailing_divider_skipped" and by_index(oc)[1].reason == "cover_only"
    assert plan_of(oc, scenes)["warnings"].count({"code": "trailing_divider_skipped", "count": 1}) == 1  # 표지는 세지 않는다


def test_cover_only_deck_fails_the_run(tmp_path):
    src = tmp_path / "in.json"
    src.write_text(json.dumps({"slides": [cover(("제목", 40))]}, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(s2s.SlidesInputError):
        s2s.run_slides_to_scenes(src, tmp_path / "o", llm=None, model_label="mock", say=lambda m: None)


def test_cover_with_a_divider_then_body_keeps_both():
    _, scenes = convert(cover(("제목", 40)), divider(2, "구분"), body(3, "본문"))
    assert [s["template"] for s in scenes] == ["section_title", "section_title", "checklist"]  # S2b: 마지막 씬은 짧은 두 항목이라 checklist
    # 구분 씬은 노트가 없어 원문이 비므로 한 문장 분량 35 (empty_divider_short, PR #66)
    assert [s["role"] for s in scenes] == ["intro", "body", "outro"] and [s["target_chars"] for s in scenes] == [100, 35, 230]


def test_invariant_raises_if_a_section_title_would_end_the_deck(monkeypatch):
    monkeypatch.setattr(s2s, "drop_trailing_dividers", lambda scenes, owner: None)  # 끝 구분 제거가 고장 난 상황
    with pytest.raises(s2s.SectionTitleInvariantError):
        convert(body(1, "본문"), divider(2, "끝 구분"))


DECKS = {"good": REPO_ROOT / "samples" / "good_deck.pptx", "bad": REPO_ROOT / "samples" / "bad_deck.pptx",
         "ch8": REPO_ROOT / "samples" / "ch8_12slides.pptx"}  # ch8 은 로컬 전용


@pytest.mark.parametrize("key", DECKS)
def test_sample_decks_never_end_with_section_title(key, tmp_path):
    if not DECKS[key].exists():
        pytest.skip("로컬 전용 샘플 없음")
    deck = parse_pptx(DECKS[key])
    for rel, blob in deck.media.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes(blob)
    src = tmp_path / "slides.json"
    src.write_text(json.dumps(deck.data, ensure_ascii=False), encoding="utf-8")
    s2s.run_slides_to_scenes(src, tmp_path / "o", llm=None, model_label="mock", say=lambda m: None)
    scenes = json.loads((tmp_path / "o" / "scenes_input.json").read_text(encoding="utf-8"))["scenes"]
    assert scenes[-1]["template"] != "section_title" and scenes[-1]["role"] == "outro"
    assert sg.validate_slides({"scenes": scenes})


# ---------------------------------------------------------------- 템플릿 다양화, plan.json


def test_section_titles_are_never_swapped_and_not_reported_as_runs():
    slides = [divider(i, f"구분 {i}") for i in range(1, 5)] + [body(5, "본문")]
    oc, scenes = convert(*slides)
    assert [s["template"] for s in scenes] == ["section_title"] * 4 + ["checklist"]  # S2b: 마지막 씬은 checklist
    assert not [w for w in plan_of(oc, scenes)["warnings"] if w["code"] == "template_run"]
    assert s2s.template_runs(scenes) == []


def test_section_title_breaks_a_title_bullets_run_without_swapping():
    _, scenes = convert(body(1, "a"), body(2, "b"), divider(3, "구분"), body(4, "c"), body(5, "d"))
    assert [s["template"] for s in scenes] == ["title_bullets", "title_bullets", "section_title", "title_bullets", "checklist"]  # S2b: 마지막은 checklist


def test_plan_has_constants_and_codes_but_no_labels_or_title_text():
    oc, scenes = convert(cover(("비밀표지제목", 40)), body(1 + 1, "본문", section="비밀섹션"), divider(3, "비밀구분제목", notes="비밀노트."),
                         body(4, "본문 둘"), divider(5, "끝구분"))
    plan = plan_of(oc, scenes)
    raw = json.dumps(plan, ensure_ascii=False)
    assert "비밀" not in raw and "SECTION" not in raw and "끝구분" not in raw
    c = plan["constants"]["section_title"]
    assert c["cover_title_max_chars"] == 30 and c["label_max_chars"] == MAX_LABEL_CHARS
    assert c["target_chars"] == {"first": 100, "other": 60}
    assert {"cover_title_too_long", "trailing_divider_skipped", "no_text", "greeting_only"} <= set(c["warning_codes"])
    assert plan["template_counts"]["section_title"] == 2


def test_deterministic():
    a = convert(cover(("제목", 40)), body(2, "본문", "가 나"), divider(3, "구분"), body(4, "본문 둘", "가나"))[1]
    b = convert(cover(("제목", 40)), body(2, "본문", "가 나"), divider(3, "구분"), body(4, "본문 둘", "가나"))[1]
    assert a == b


# ---------------------------------------------------------------- script_gen mock 보호


def _scene(title, template="section_title", role="body", target=60, **kw):
    return {"section": "s", "title": title, "bullets": [], "template": template, "source_text": "", "role": role,
            "target_chars": target, **kw}  # fmt: skip


@pytest.mark.parametrize("role", ["intro", "body"])
@pytest.mark.parametrize("n", [5, 30, 45, 80])
def test_mock_script_for_section_title_never_breaks_the_sentence_rule(role, n):
    sc = _scene("가나다라마바사아자차" * (n // 10) + "가" * (n % 10), role=role, target=100 if role == "intro" else 60)
    text = sg.template_script(sc)
    for sentence in sg.split_sentences(text):
        assert len(sentence) <= sg.MAX_SENTENCE_CHARS, sentence


def test_mock_protection_applies_only_to_section_title():
    long = "가" * 60
    assert long in sg.template_script(_scene(long, template="title_bullets"))  # 같은 항목 0개라도 다른 템플릿은 그대로
    assert long not in sg.template_script(_scene(long))


def test_full_mock_script_gen_passes_on_a_deck_with_covers_and_dividers(tmp_path):
    long_div = "아주 긴 구분 슬라이드의 제목입니다 " * 3
    oc, scenes = convert(cover(("강의 제목", 40), ("발표자", 20)), divider(2, long_div.strip()), body(3, "본문 하나"), body(4, "본문 둘"))
    src = tmp_path / "scenes_input.json"
    src.write_text(json.dumps({"scenes": scenes}, ensure_ascii=False), encoding="utf-8")
    sg.run_script_gen(src, tmp_path / "sg", llm=None, model_label="mock", max_scenes=None, say=lambda m: None)
    out = json.loads((tmp_path / "sg" / "scenes.json").read_text(encoding="utf-8"))
    assert len(out["scenes"]) == 4

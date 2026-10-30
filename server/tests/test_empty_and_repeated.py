"""PR #66(대본 품질) 요청: 원문 설명이 빈 항목 표시(empty_items)와 같은 제목 연속 장면 처리. 합성 slides.json, 실제 호출 없음."""

import json
import socket
import urllib.request

import pytest

from pipeline import script_gen as sg
from pipeline import slides_to_scenes as s2s


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("테스트에서 실제 네트워크 접근 시도")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)


def tx(paras, y, x=128, pt=None, bullet=False, w=400, h=38):
    paras = [paras] if isinstance(paras, str) else paras
    return {
        "type": "text", "name": "t", "box": [x, y, w, h], "text": "\n".join(paras),
        "paragraphs": [{"text": p, "level": 0, "bullet": bullet, "font_pt": pt} for p in paras],
    }  # fmt: skip


def slide(n, *elements, notes=""):
    return {"index": n, "notes": notes, "elements": list(elements), "stats": {"empty_shape_count": 0}}


def cover():
    return slide(1, tx("표지 제목", 300, pt=60))


def end(n=9):
    return slide(n, tx("마무리", 100, pt=36), tx(["정리 하나", "정리 둘"], 300, bullet=True))


def convert(*slides, style="classic"):
    return s2s.convert_deck({"slides": [cover(), *slides, end()]}, s2s.Chooser(), style=style)


def codes(outcome):
    return {w["code"]: w.get("count") for w in outcome.warnings}


def cards(*cols, title="남은 일", notes=""):
    """카드 3열: (제목, 설명 또는 None)."""
    els = []
    for x, (head, body) in zip((177, 742, 1307), cols, strict=True):
        els.append(tx(head, 300, x=x))
        if body:
            els.append(tx(body, 360, x=x))
    return slide(2, tx(title, 100, pt=36), *els, notes=notes)


# ---------------------------------------------------------------- 빈 항목


def test_card_without_body_is_marked_empty():
    outcomes, scenes = convert(cards(("기획", "요구 사항 정리"), ("개발", "기능 구현"), ("남은 과업", None)))
    assert scenes[1]["bullets"] == ["기획", "개발", "남은 과업"] and scenes[1]["empty_items"] == [2]
    assert codes(outcomes[1])["empty_items"] == 1


def test_short_list_of_headings_only_is_not_empty():
    outcomes, scenes = convert(cards(("기획", None), ("개발", None), ("배포", None)))
    assert "empty_items" not in scenes[1] and "empty_items" not in codes(outcomes[1])


def test_card_described_in_notes_is_not_empty():
    _, scenes = convert(cards(("기획", "요구 사항 정리"), ("개발", "기능 구현"), ("남은 과업", None),
                              notes="남은 과업은 발표 준비입니다."))  # fmt: skip
    assert "empty_items" not in scenes[1]


def test_label_alone_is_not_a_description():
    """"STEP 03" 라벨만 붙은 카드는 설명이 없는 것으로 본다."""
    cols = [("STEP 01", "기획", "요구 사항 정리"), ("STEP 02", "개발", "기능 구현"), ("STEP 03", "배포", None)]
    els = [el for x, (lab, head, body) in zip((177, 742, 1307), cols, strict=True)
           for el in (tx(lab, 300, x=x), tx(head, 340, x=x), *([tx(body, 380, x=x)] if body else []))]  # fmt: skip
    _, scenes = convert(slide(2, tx("진행", 100, pt=36), *els))
    assert scenes[1]["bullets"] == ["기획", "개발", "배포"] and scenes[1]["empty_items"] == [2]


def test_bullets_are_never_marked_empty():
    _, scenes = convert(slide(2, tx("장점", 100, pt=36), tx(["빠른 배송", "쉬운 결제", "친절한 상담"], 300, bullet=True)))
    assert "empty_items" not in scenes[1]


def test_empty_items_survive_explainer_conversion():
    _, scenes = convert(cards(("기획", "요구 사항 정리"), ("개발", "기능 구현"), ("남은 과업", None)), style="explainer")
    assert scenes[1]["template"].startswith("explain_") and scenes[1]["empty_items"] == [2]


# ---------------------------------------------------------------- 대본 프롬프트


SCENE = {"section": "S", "title": "남은 일", "bullets": ["기획", "개발", "남은 과업"], "source_text": "기획: 요구 사항 정리. 개발: 기능 구현.",
         "role": "body", "target_chars": 120}  # fmt: skip


def test_prompt_tags_only_the_empty_item():
    _, user = sg.build_prompts(sg.validate_slides({"scenes": [{**SCENE, "empty_items": [2]}]})[0])
    tag = sg._load_prompt_sections()["items:empty"]
    assert f"e3: 남은 과업 {tag}" in user and f"e1: 기획 {tag}" not in user and user.count(tag) == 1


def test_prompt_without_empty_items_is_unchanged():
    """빈 항목이 없으면 프롬프트가 예전과 글자까지 같다 (프롬프트 해시 보호 테스트와 같은 조건)."""
    plain = sg.build_prompts(sg.validate_slides({"scenes": [SCENE]})[0])
    assert "원문 설명 없음" not in plain[0] + plain[1]


def test_explainer_and_image_prompts_tag_by_bullet_index():
    ex = {**SCENE, "template": "explain_lines", "empty_items": [0]}
    _, user = sg.build_prompts(sg.validate_slides({"scenes": [ex]})[0])
    assert "e1: 기획 (원문 설명 없음" in user


@pytest.mark.parametrize("bad", [[], [3], [1, 1], ["1"], [True], "0"])
def test_invalid_empty_items_are_rejected(bad):
    with pytest.raises(sg.ScriptInputError):
        sg.validate_slides({"scenes": [{**SCENE, "empty_items": bad}]})


def test_script_gen_mock_runs_with_empty_items_and_keeps_them_out_of_scenes_json(tmp_path):
    src = tmp_path / "in.json"
    src.write_text(json.dumps({"scenes": [{**SCENE, "empty_items": [2]}]}, ensure_ascii=False), encoding="utf-8")
    sg.run_script_gen(src, tmp_path / "o", llm=None, model_label="mock", say=lambda m: None)
    out = json.loads((tmp_path / "o" / "scenes.json").read_text(encoding="utf-8"))["scenes"][0]
    assert "empty_items" not in out


# ---------------------------------------------------------------- 같은 제목 연속 장면


def titled(n, sub, items, title="인터뷰 내용 요약"):
    """제목(36pt, box 아래 끝 160) + 부제(18pt, 20px 아래) + 본문 요소 2개."""
    els = [tx(title, 100, pt=36, w=1200, h=60)]
    if sub:
        els.append(tx(sub, 180, pt=18, w=800, h=30))
    els += [tx(items[0], 300, pt=20, w=800), tx(items[1], 420, pt=20, w=800)]
    return slide(n, *els)


def test_same_titles_with_subtitles_become_distinct():
    outcomes, scenes = convert(titled(2, "사용자 A", ["예약이 번거롭다", "알림이 늦다"]),
                               titled(3, "사용자 B", ["가격이 비싸다", "매장이 멀다"]))  # fmt: skip
    titles = [sc["title"] for sc in scenes[1:3]]
    assert titles == ["인터뷰 내용 요약 · 사용자 A", "인터뷰 내용 요약 · 사용자 B"]
    assert all(codes(o)["title_with_subtitle"] == 1 for o in outcomes[1:3])
    assert scenes[1]["section"] == scenes[2]["section"] == "인터뷰 내용 요약"  # 섹션은 그대로 (한 주제 아래 소주제)


def test_same_titles_without_subtitles_are_recorded():
    outcomes, scenes = convert(titled(2, None, ["예약이 번거롭다", "알림이 늦다"]),
                               titled(3, None, ["가격이 비싸다", "매장이 멀다"]))  # fmt: skip
    assert scenes[1]["title"] == scenes[2]["title"] == "인터뷰 내용 요약"
    assert "repeated_title" not in codes(outcomes[1]) and codes(outcomes[2])["repeated_title"] == 1


def test_same_subtitle_on_both_slides_does_not_rename():
    outcomes, scenes = convert(titled(2, "사용자 A", ["예약이 번거롭다", "알림이 늦다"]),
                               titled(3, "사용자 A", ["가격이 비싸다", "매장이 멀다"]))  # fmt: skip
    assert scenes[2]["title"] == "인터뷰 내용 요약" and codes(outcomes[2])["repeated_title"] == 1


def test_split_scenes_of_one_slide_are_not_repeated_titles():
    six = ["빠른 배송", "쉬운 결제", "친절한 상담", "넓은 매장", "편한 주차", "늦은 영업"]
    outcomes, scenes = convert(slide(2, tx("여섯 가지 장점", 100, pt=36), tx(six, 300, bullet=True)))
    assert scenes[1]["title"] == scenes[2]["title"] and "repeated_title" not in codes(outcomes[1])


def test_too_long_combined_title_is_not_renamed():
    long_sub = "가" * 70
    outcomes, scenes = convert(titled(2, long_sub[:40], ["예약이 번거롭다", "알림이 늦다"], title="나" * 45),
                               titled(3, long_sub[:39], ["가격이 비싸다", "매장이 멀다"], title="나" * 45))  # fmt: skip
    assert scenes[1]["title"] == "나" * 45 and codes(outcomes[2])["repeated_title"] == 1


def test_numeric_description_is_not_empty():
    """설명이 숫자뿐("85%")이어도 설명이 있는 것이다 (값을 빈 항목으로 표시하면 대본이 값을 말하지 않는다)."""
    _, scenes = convert(cards(("만족도", "85%"), ("재방문", "높아짐"), ("남은 과업", None)))
    assert scenes[1]["empty_items"] == [2]
    rows = [["항목", "값"], ["사용자 만족도 조사 결과", "85"], ["재방문 의향 조사", "높음"], ["추천 의향 조사 결과", "보통"]]
    _, scenes = convert(slide(2, tx("설문 결과", 60), {"type": "table", "box": [800, 300, 900, 600], "rows": rows}))
    assert "empty_items" not in scenes[1]


def test_step_label_grid_is_read_as_rows():
    """맨 왼쪽 열이 "STEP 1, 2, 3"인 표 모양 배치는 카드가 아니라 행이다 (예전: 첫 카드 제목이 "STEP 1")."""
    els = [tx("진행", 100, pt=36)]
    for y, (lab, head, desc) in zip((300, 420, 540), [("STEP 1", "자료 모으기", "원문 수집"), ("STEP 2", "대본 쓰기", None),
                                                    ("STEP 3", "녹음하기", "음성 생성")]):  # fmt: skip
        els += [tx(lab, y, x=100, w=150), tx(head, y, x=300, w=300), *([tx(desc, y, x=700, w=600)] if desc else [])]
    outcomes, scenes = convert(slide(2, *els))
    assert scenes[1]["template"] == "steps" and scenes[1]["bullets"] == ["자료 모으기", "대본 쓰기", "녹음하기"]
    assert scenes[1]["empty_items"] == [1]

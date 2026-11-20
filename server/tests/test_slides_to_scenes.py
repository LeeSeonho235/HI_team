"""slides_to_scenes 테스트. 실제 호출 없음 (가짜 LLM + 소켓 차단). 샘플 PPTX 를 실제로 import 한 결과를 쓴다."""

import json
import socket
import urllib.request

import pytest

from core.config import REPO_ROOT
from media.pptx_parse import parse_pptx
from media.templates import TEMPLATES, max_item_chars
from pipeline import script_gen as sg
from pipeline import slides_to_scenes as s2s
from providers.llm.claude import LLMResponseError

GOOD = REPO_ROOT / "samples" / "good_deck.pptx"
BAD = REPO_ROOT / "samples" / "bad_deck.pptx"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("테스트에서 실제 네트워크 접근 시도")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)


_MEDIA: dict[str, dict[str, bytes]] = {}  # deck 파일명 -> {상대경로: 바이트} (import_ 가 slides.json 옆에 쓰는 그림)


@pytest.fixture(scope="module")
def decks():
    out = {}
    for key, path in (("good", GOOD), ("bad", BAD)):
        deck = parse_pptx(path)
        _MEDIA[deck.data["source"]] = deck.media
        out[key] = deck.data
    return out


def run(data, tmp_path, name="o", llm=None, max_calls=10, media=None):
    for rel, blob in (media if media is not None else _MEDIA.get(data.get("source"), {})).items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes(blob)
    src = tmp_path / f"{name}.json"
    src.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / name
    plan = s2s.run_slides_to_scenes(src, out, llm=llm, model_label="mock" if llm is None else "fake",
                                    max_calls=max_calls, say=lambda m: None)
    scenes = json.loads((out / "scenes_input.json").read_text(encoding="utf-8"))["scenes"]
    return plan, scenes, out


def by_index(plan):
    return {s["index"]: s for s in plan["slides"]}


class FakeLLM:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = 0

    def generate_json(self, system, prompt, schema, images=None):
        self.calls += 1
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return schema(picks=r)


# ---------------------------------------------------------------- bad_deck


def test_bad_deck_actions(decks, tmp_path):
    plan, scenes, _ = run(decks["bad"], tmp_path)
    s = by_index(plan)
    assert s[1]["action"] == "converted" and s[1]["reason"] == "cover"  # D1b-2: 표지는 section_title 씬 (예전: merged_into_intro)
    assert s[3]["scenes"] == 3  # 글머리 9개 -> 씬 3개
    assert s[3]["action"] == "converted"
    assert s[7]["action"] == "converted" and s[7]["templates"] == ["section_title"]  # 예전: skipped title_only
    assert s[5]["action"] == "skipped" and s[5]["reason"] == "complex_shapes"
    assert s[5]["warnings"] == [
        {"code": "complex_shapes", "empty_shape_count": 11, "threshold": s2s.SKIP_EMPTY_SHAPE_THRESHOLD}
    ]
    assert s[6]["reason"] == "table_slide"
    # 4번의 그림(60x40 png)은 쓸 만하지 않다: image_slide 로 건너뛰지 않고 텍스트 경로로 가서 씬 1개가 된다
    assert s[4]["action"] == "converted" and s[4]["scenes"] == 1
    assert s[4]["image"] == {
        "pictures": 1, "usable": 0, "unsupported_image_format": 0, "image_file_missing": 0,
        "image_repeated_logo": 0, "image_too_small_side": 1, "image_too_small_area": 0,
    }  # fmt: skip
    assert s[4]["warnings"] == [{"code": "image_not_usable", "count": 1}]
    assert [s[i]["action"] for i in (1, 2, 3, 4, 5, 6, 7, 8)] == [
        "converted", "converted", "converted", "converted", "skipped", "skipped", "converted", "converted",
    ]  # fmt: skip
    assert [s[i]["scenes"] for i in (1, 2, 3, 4, 5, 6, 7, 8)] == [1, 1, 3, 1, 0, 0, 1, 1]
    assert plan["constants"]["skip_empty_shape_threshold"] == 10
    assert len(scenes) == 8
    assert plan["summary"] == {"slides": 8, "converted": 6, "merged": 0, "skipped": 2, "scenes": 8, "image_scenes": 0}


def test_bad_deck_roles_and_targets(decks, tmp_path):
    _, scenes, _ = run(decks["bad"], tmp_path)
    assert [s["role"] for s in scenes] == ["intro", *["body"] * 6, "outro"]
    # section_title 은 첫 씬이면 100, 아니면 60. 단 원문(노트)이 없는 구분 씬은 35 (empty_divider_short, PR #66):
    # 표지가 intro 100, 7번 "실제 사례"(제목뿐, 노트 없음)가 35. 옛 첫 본문 씬은 body 200
    assert [s["target_chars"] for s in scenes] == [100, 200, 200, 200, 200, 200, 35, 230]
    assert [len(s["bullets"]) for s in scenes] == [0, 3, 3, 3, 3, 2, 0, 3]
    assert scenes[5]["section"] == "구조도"  # 4번 슬라이드(작은 그림 무시)의 씬
    # D1a: 템플릿은 내용에 따라 고르고(규칙은 test_template_select.py), 3연속 방지로 title_bullets 와 cards 가 섞인다
    assert [s["template"] for s in scenes] == [
        "section_title", "title_bullets", "title_bullets", "cards", "title_bullets", "title_bullets", "section_title",
        "title_bullets",
    ]  # fmt: skip
    assert all("image" not in s for s in scenes)


def test_title_only_slide_is_not_a_section_divider(decks, tmp_path):
    _, scenes, _ = run(decks["bad"], tmp_path)
    assert scenes[-1]["section"] == "결론"  # 7번(제목만)의 제목이 아니라 자기 제목
    assert "실제 사례" not in {s["section"] for s in scenes}


def test_split_scenes_share_section(decks, tmp_path):
    plan, scenes, _ = run(decks["bad"], tmp_path)
    idx = by_index(plan)[3]["scene_indexes"]
    assert len({scenes[i]["section"] for i in idx}) == 1


def test_aux_prefix_warning_counts_only(decks, tmp_path):
    plan, _, _ = run(decks["bad"], tmp_path)
    w = [w for w in by_index(plan)[3]["warnings"] if w["code"] == "aux_item_keywords"]
    assert w == [{"code": "aux_item_keywords", "count": 2}]  # 제외하지 않고 개수만 기록


def test_cover_is_a_section_title_scene_and_greeting_removed(decks, tmp_path):
    _, scenes, _ = run(decks["bad"], tmp_path)
    assert scenes[0]["template"] == "section_title" and scenes[0]["title"] == "OSI 7 계층에 대하여"
    assert "홍길동" in scenes[0]["source_text"] and "홍길동" not in scenes[1]["source_text"]  # 나머지 문단은 표지 씬 source_text
    assert "감사합니다" not in scenes[-1]["source_text"]


# ---------------------------------------------------------------- good_deck


def test_good_deck(decks, tmp_path):
    plan, scenes, _ = run(decks["good"], tmp_path)
    s = by_index(plan)
    assert s[1]["action"] == "converted" and s[1]["reason"] == "cover" and s[1]["scene_indexes"] == [0]  # 예전: merged_into_intro
    assert s[5]["reason"] == "table_slide"
    # 6번의 그림(1200x700 png, 면적 30%)은 쓸 만하다: image_slide 로 건너뛰지 않고 image_focus 씬이 된다
    assert s[6]["action"] == "converted" and s[6]["scenes"] == 1 and s[6]["scene_indexes"] == [5]
    assert s[6]["image"]["usable"] == 1 and s[6]["warnings"] == []
    # 글머리를 3개로 채우지 않는다: 슬라이드 3은 7개 -> 4+3, 슬라이드 4는 4개 -> 한 씬
    assert s[2]["scenes"] == 1 and s[3]["scenes"] == 2 and s[4]["scenes"] == 1 and s[7]["scenes"] == 1
    assert [len(sc["bullets"]) for sc in scenes] == [0, 3, 4, 3, 4, 2, 3]  # 첫 씬은 표지(section_title)
    # 슬라이드 2는 열 배치라 cards, 슬라이드 3은 둘로 나뉘어 번갈아 배정 (title_bullets, cards),
    # 슬라이드 4는 열 배치 + 화살표 3개라 steps (S2a: arrow_signal, 예전: cards)
    assert [sc["template"] for sc in scenes] == [
        "section_title", "cards", "title_bullets", "cards", "steps", "image_focus", "checklist",
    ]  # fmt: skip
    # S2b: 7번("오늘의 핵심 요약", 21자 이하 3항목)은 제목 키워드 때문에 checklist (예전: title_bullets)
    assert s[4]["template_reasons"] == ["arrow_signal"] and s[7]["template_reasons"] == ["summary_title"]
    assert scenes[-1]["bullets"] == ["네트워크는 역할별로 7개 계층으로 나눈다", "1~4계층은 데이터를 실어 나르는 층이다", "TCP는 정확하게, UDP는 빠르게 보낸다"]  # 줄이지 않는다
    assert scenes[4]["bullets"] == ["포장", "주소 확인", "옆 터미널로", "트럭 운송"]  # 2글자 카드 제목("포장")이 장식으로 버려지지 않는다
    assert [sc["role"] for sc in scenes] == ["intro", "body", "body", "body", "body", "body", "outro"]
    assert scenes[5]["image"] == {"path": "media/slide06_img1.png"} and scenes[5]["section"] == "예시"
    assert plan["summary"] == {"slides": 7, "converted": 6, "merged": 0, "skipped": 1, "scenes": 7, "image_scenes": 1}
    assert scenes[0]["title"] == "OSI 7계층, 택배로 이해하기" and "label" not in scenes[0]  # 표지: font_pt 가 가장 큰 문단, label 없음
    assert scenes[1]["section"] == "왜 계층일까"  # SECTION n · 이름 라벨의 이름
    assert scenes[1]["bullets"] == ["역할 분담", "부분 교체", "쉬운 문제 추적"]
    assert s[2]["notes_used"] is True
    assert scenes[-1]["role"] == "outro"


def test_notes_come_before_slide_text(decks, tmp_path):
    _, scenes, _ = run(decks["good"], tmp_path)
    notes = decks["good"]["slides"][1]["notes"].split(".")[0]
    src = scenes[1]["source_text"]  # scenes[0] 은 표지 씬
    assert notes in src and src.index(notes) < src.index("한 계층은 한 가지 일만 맡아요")


# ---------------------------------------------------------------- 공통 보장


@pytest.mark.parametrize("deck", ["good", "bad"])
def test_all_scenes_valid_and_keywords_verbatim(decks, tmp_path, deck):
    plan, scenes, _ = run(decks[deck], tmp_path)
    assert sg.validate_slides({"scenes": scenes})  # script_gen 입력 검증 통과
    for sc in scenes:
        assert all(0 < len(b) <= max_item_chars(sc["template"], i) for i, b in enumerate(sc["bullets"]))
        if sc["template"] == "image_focus":  # 그림 씬: 캡션 0~3개, 그림 필수
            assert len(sc["bullets"]) <= 3 and sc["image"]["path"].startswith("media/")
        elif sc["template"] == "section_title":  # 표지, 구분 씬: 항목 없음, 그림 없음
            assert sc["bullets"] == [] and "image" not in sc
        else:
            assert sc["template"] in ("title_bullets", "cards", "steps", "checklist", "definition", "big_statement") and "image" not in sc
            assert TEMPLATES[sc["template"]].min_items <= len(sc["bullets"]) <= TEMPLATES[sc["template"]].max_items
    corpus = [s2s.norm(e["text"]) for sl in decks[deck]["slides"] for e in sl["elements"] if e["type"] == "text"]
    corpus += [s2s.norm(sl["notes"]) for sl in decks[deck]["slides"]]
    for sc in scenes:
        for b in sc["bullets"]:
            assert any(b in c for c in corpus), b


@pytest.mark.parametrize("deck", ["good", "bad"])
def test_plan_has_no_slide_body(decks, tmp_path, deck):
    plan, _, out = run(decks[deck], tmp_path)
    raw = (out / "plan.json").read_text(encoding="utf-8")
    texts = [p["text"] for sl in decks[deck]["slides"] for e in sl["elements"] if e["type"] == "text"
             for p in e["paragraphs"]]
    texts += [sl["notes"] for sl in decks[deck]["slides"]]
    for t in texts:
        t = t.strip()
        if len(t) >= 4:
            assert t not in raw
            assert t[:8] not in raw if len(t) >= 8 else True


@pytest.mark.parametrize("deck", ["good", "bad"])
def test_deterministic(decks, tmp_path, deck):
    a = run(decks[deck], tmp_path, "a")[1]
    b = run(decks[deck], tmp_path, "b")[1]
    assert a == b


@pytest.mark.parametrize("deck", ["good", "bad"])
def test_script_gen_mock_accepts_output(decks, tmp_path, deck):
    _, _, out = run(decks[deck], tmp_path)
    data = json.loads((out / "scenes_input.json").read_text(encoding="utf-8"))
    assert sg.validate_slides(data)
    # script_gen 입력 검증을 통과하고 mock 대본 생성까지 시작할 수 있어야 한다 (대본 분량 실패는 별개 문제)
    try:
        sg.run_script_gen(out / "scenes_input.json", tmp_path / "sg", llm=None, model_label="mock",
                          max_scenes=None, say=lambda m: None)
    except sg.ScriptGenError:
        pass  # 템플릿 대본의 분량 검증 실패는 이 테스트의 관심사가 아님 (입력 검증은 위에서 통과)


# ---------------------------------------------------------------- 단위


def test_shorten_is_substring_and_within_limit():
    for text in [
        "6계층 표현 계층: 데이터의 형식을 변환하고 암호화 및 압축을 담당한다",
        "네트워크는 역할별로 7개 계층으로 나눈다",
        "가나다라마바사아자차카타파하가나다라마",
        "사용자가 쓰는 서비스 (웹, 메일)",
    ]:
        kw, _ = s2s.shorten(text)
        assert 2 <= len(kw) <= 15 and kw in s2s.norm(text)
    assert s2s.shorten("짧은 키워드") == ("짧은 키워드", "as_is")
    assert s2s.shorten("6계층 표현 계층: 데이터의 형식을 변환하고 암호화 및 압축을 담당한다") == ("6계층 표현 계층", "before_punct")


def test_split_aux():
    assert s2s.split_aux("참고: 일부 교재") == (True, "일부 교재")
    assert s2s.split_aux("※중요※ 시험에") == (True, "중요※ 시험에")
    assert s2s.split_aux("예측은 어렵다")[0] is False


def test_pick_even():
    assert s2s.pick_even(3, 3) == [0, 1, 2]
    assert s2s.pick_even(10, 3) == [0, 4, 9]  # round(4.5) == 4 (짝수 반올림)
    assert s2s.pick_even(2, 3) == [0, 1]


# ---------------------------------------------------------------- 건너뛰기 보장


def test_keyword_not_in_source_skips_slide(decks, tmp_path, monkeypatch):
    monkeypatch.setattr(s2s, "shorten", lambda text, limit=15: ("원문에없는말", "as_is"))
    plan, scenes, _ = _run_allow_empty(decks["bad"], tmp_path)
    assert by_index(plan)[3]["reason"] == "keyword_not_in_source"
    assert by_index(plan)[3]["scenes"] == 0


def _run_allow_empty(data, tmp_path):
    chooser = s2s.Chooser()
    outcomes, scenes = s2s.convert_deck(data, chooser)
    return s2s.build_plan(outcomes, scenes, {"model": "mock", "calls": 0, "eligible": 0}), scenes, None


def _el(i, y, paras, bullet=False, x=58):
    return {"id": f"e{i}", "type": "text", "box": [x, y, 1700, 200], "text": "\n".join(paras),
            "paragraphs": [{"text": t, "bullet": bullet, "level": 0} for t in paras]}


def _slide(*elements, index=2, notes="", **stats):
    return {"index": index, "notes": notes, "stats": {"empty_shape_count": 0, **stats}, "elements": list(elements)}


def _title(text="제목입니다"):
    return _el(0, 29, [text])


def _analyze(slide):
    return s2s.analyze_slide(slide, is_first=False, chooser=s2s.Chooser())


@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_items_become_scene_as_many_as_they_are(n):
    # 3개 미만도 건너뛰지 않고, 채우거나 앞 씬 항목을 되풀이하지 않는다
    words = ["첫째 항목", "둘째 항목", "셋째 항목", "넷째 항목"][:n]
    oc = _analyze(_slide(_title(), _el(1, 200, words, bullet=True)))
    assert oc.action == "converted" and len(oc.scenes) == 1
    assert oc.scenes[0]["bullets"] == words
    assert oc.warnings == []  # keywords_filled / overlap 같은 경고도 없다


@pytest.mark.parametrize(
    ("n", "sizes"),
    [(1, [1]), (2, [2]), (4, [4]), (5, [3, 2]), (6, [3, 3]), (7, [4, 3]), (8, [4, 4]), (9, [3, 3, 3]), (10, [4, 3, 3]), (13, [4, 3, 3, 3])],
)
def test_balanced_sizes(n, sizes):
    assert s2s.balanced_sizes(n) == sizes
    assert sum(sizes) == n and max(sizes) <= 4 and max(sizes) - min(sizes) <= 1


def test_split_scenes_never_repeat_items_and_never_leave_one_alone():
    words = [f"항목{i}번" for i in range(1, 8)]
    oc = _analyze(_slide(_title(), _el(1, 200, words, bullet=True)))
    got = [b for sc in oc.scenes for b in sc["bullets"]]
    assert [len(sc["bullets"]) for sc in oc.scenes] == [4, 3] and got == words  # 중복 없이 순서대로
    codes = {w["code"] for w in oc.warnings}
    assert "overlap" not in codes and "keywords_filled_from_sentences" not in codes and codes == {"split_scenes"}


def test_removed_skip_reasons_and_warnings_are_gone(decks, tmp_path):
    for deck in ("good", "bad"):
        plan, _, out = run(decks[deck], tmp_path, deck)
        raw = (out / "plan.json").read_text(encoding="utf-8")
        for gone in ("too_few_items", "overlap", "keywords_filled_from_sentences", '"bullets_per_scene"'):
            assert gone not in raw, gone


def test_prose_slide_picks_at_most_three_sentences():
    prose = " ".join(f"이것은 {c} 번째로 말하는 서로 다른 문장입니다." for c in "가나다라마바")
    oc = _analyze(_slide(_title(), _el(1, 200, [prose])))
    assert oc.action == "converted" and len(oc.scenes) == 1 and len(oc.scenes[0]["bullets"]) == 3
    w = [w for w in oc.warnings if w["code"] == "keywords_from_sentences"]
    assert w == [{"code": "keywords_from_sentences", "count": 3, "selected_by": "rule"}]


def test_prose_with_two_sentences_gives_two_bullets():
    oc = _analyze(_slide(_title(), _el(1, 200, ["첫 문장은 이렇습니다. 둘째 문장은 저렇습니다."])))
    assert oc.action == "converted" and len(oc.scenes[0]["bullets"]) == 2


# ---- 코드 슬라이드 (임시 휴리스틱) ----------------------------------------------------

C_LINES = ["#include <stdio.h>", "int main() {", "    printf(\"hi\");", "    return 0;", "}"]


def test_code_slide_is_skipped_with_reason_and_numbers_only():
    oc = _analyze(_slide(_title("C 언어 예제"), _el(1, 200, C_LINES)))
    assert oc.action == "skipped" and oc.reason == "code_slide"
    assert oc.warnings == [{"code": "code_slide", "code_units": 5, "other_paragraphs": 0}]


def test_code_slide_with_merged_lines_is_detected():
    # 줄바꿈이 사라져 한 문단이 된 코드 (';' 개수로 센다)
    blob = "int a = 1; int b = 2; int c = a + b; printf(c);"
    oc = _analyze(_slide(_title("합 구하기"), _el(1, 200, [blob])))
    assert oc.reason == "code_slide"


def test_code_slide_plan_records_reason(tmp_path):
    data = {"source": "x", "slides": [_slide(_title("일반"), _el(1, 200, ["첫째 항목", "둘째 항목"], bullet=True), index=1),
                                      _slide(_title("C 언어 예제"), _el(1, 200, C_LINES), index=2)]}
    plan, scenes, _ = run(data, tmp_path)
    s = by_index(plan)
    assert s[2]["action"] == "skipped" and s[2]["reason"] == "code_slide" and s[1]["action"] == "converted"
    assert plan["constants"]["code_slide"]["temporary"] is True
    assert len(scenes) == 1


@pytest.mark.parametrize(
    "lines",
    [
        ["프로토콜(Protocol)은 통신 규칙이에요.", "TCP(Transmission Control Protocol)는 연결형이에요.", "UDP(User Datagram Protocol)는 비연결형이에요."],
        ["데이터는 위에서 아래로 내려가요; 그리고 올라와요.", "각 계층은 한 가지 일만 해요.", "헤더를 붙이는 것을 캡슐화라고 불러요."],
        ["{ } 는 집합을 뜻해요", "(a + b) * c 순서로 계산해요", "함수 f(x) 는 값을 돌려줘요"],
    ],
)
def test_ordinary_text_is_not_code(lines):
    oc = _analyze(_slide(_title(), _el(1, 200, lines, bullet=True)))
    assert oc.action == "converted", lines


def test_two_code_lines_among_prose_is_not_a_code_slide():
    lines = ["이 프로그램은 이렇게 시작해요.", "int x = 1;", "x 는 정수 변수예요.", "값을 바꿀 수도 있어요."]
    assert _analyze(_slide(_title(), _el(1, 200, lines, bullet=True))).action == "converted"


@pytest.mark.parametrize(
    ("text", "units"),
    [("#include <stdio.h>", 1), ("}", 1), ("if (x) { y(); }", 1), ("a(); b(); c();", 3), ("TCP(Transmission)", 0),
     ("그냥 문장이에요.", 0), ("int f(int a) {", 1), ("printf(\"x\")", 0)],
)
def test_code_units(text, units):
    assert s2s.code_units(text) == units


# ---------------------------------------------------------------- LLM (가짜)


def test_mock_never_calls_llm(decks, tmp_path):
    plan, _, _ = run(decks["bad"], tmp_path)
    assert plan["llm"]["calls"] == 0 and plan["llm"]["model"] == "mock"


def test_llm_picks_numbers_only(decks, tmp_path):
    llm = FakeLLM([1, 3, 4])
    plan, scenes, _ = run(decks["bad"], tmp_path, llm=llm)
    assert llm.calls == 1 and plan["llm"]["calls"] == 1  # 후보가 필요한 개수보다 많은 슬라이드만 호출
    w = [w for w in by_index(plan)[2]["warnings"] if w["code"] == "keywords_from_sentences"][0]
    assert w["selected_by"] == "llm"
    assert len(scenes[1]["bullets"]) == 3  # scenes[0] 은 표지 씬


def test_llm_invalid_picks_fall_back_to_rule(decks, tmp_path):
    for bad in ([1, 1, 2], [1, 2], [0, 1, 2], [9, 10, 11], LLMResponseError("x")):
        llm = FakeLLM(bad)
        plan, scenes, _ = run(decks["bad"], tmp_path, llm=llm)
        w = [w for w in by_index(plan)[2]["warnings"] if w["code"] == "keywords_from_sentences"][0]
        assert w["selected_by"] == "llm_fallback"
        rule = run(decks["bad"], tmp_path, "rule")[1]
        assert scenes == rule


def test_llm_call_limit_blocks_before_any_call(decks, tmp_path):
    llm = FakeLLM([1, 2, 3])
    with pytest.raises(s2s.SlidesLimitError):
        run(decks["bad"], tmp_path, llm=llm, max_calls=0)
    assert llm.calls == 0


def test_prompt_contains_candidates_not_markers():
    system, user = s2s.build_prompts("제목", ["가나", "다라"], 1)
    assert "1. 가나" in user and "2. 다라" in user and "{{" not in system + user


def test_cli_mock(decks, tmp_path, capsys):
    src = tmp_path / "slides.json"
    src.write_text(json.dumps(decks["bad"], ensure_ascii=False), encoding="utf-8")
    assert s2s.main([str(src), "--out", str(tmp_path / "o")]) == 0
    out = capsys.readouterr().out
    assert "슬라이드 7 건너뜀" not in out  # D1b-2: title_only 는 section_title 씬이 된다
    assert "슬라이드 5 건너뜀: complex_shapes" in out and "경고" in out
    assert (tmp_path / "o" / "plan.json").exists()


def test_cli_bad_input(tmp_path, capsys):
    src = tmp_path / "x.json"
    src.write_text("{}", encoding="utf-8")
    assert s2s.main([str(src), "--out", str(tmp_path / "o")]) == 1


# ---------------------------------------------------------------- 그림 (image_focus)
# 합성 슬라이드와 우리가 생성한 단색 png 만 쓴다 (실제 PPT 그림 없음).


def _png(path, w, h, color):
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (w, h), color).save(path)


def img(tmp_path, name, w=800, h=600, color=(1, 2, 3), box=(0, 500, 1000, 500), write=True):
    """그림 요소. 기본 box 는 슬라이드 면적의 약 24%. 확장자가 png 가 아니면 바이트만 쓴다."""
    if write:
        if name.endswith(".png"):
            _png(tmp_path / "media" / name, w, h, color)
        else:
            (tmp_path / "media").mkdir(exist_ok=True)
            (tmp_path / "media" / name).write_bytes(b"x" + name.encode())
    return {"type": "image", "name": name, "box": list(box), "path": f"media/{name}", "pixel_size": [w, h],
            "display_size_emu": [1, 1]}  # fmt: skip


def tx(paras, y, bullet=False, x=100):
    paras = [paras] if isinstance(paras, str) else paras
    return {
        "type": "text", "name": "t", "box": [x, y, 800, 100], "text": "\n".join(paras), "min_font_pt": None,
        "paragraphs": [{"text": p, "level": 0, "bullet": bullet, "font_pt": None} for p in paras],
    }  # fmt: skip


def content(n, title, bullets, *pics, notes=""):
    return slide(n, [tx(title, 60), tx(bullets, 300, bullet=True), *pics], notes)


def slide(n, elements, notes="", empty=0):
    return {"index": n, "notes": notes, "elements": elements,
            "stats": {"empty_shape_count": empty, "image_count": sum(e["type"] == "image" for e in elements)}}  # fmt: skip


def deck(*slides):
    return {"source": "synthetic.pptx", "slide_size": {"width_emu": 12192000, "height_emu": 6858000,
            "canvas": [1920, 1080]}, "slides": list(slides)}  # fmt: skip


PLAIN = ["첫째 항목", "둘째 항목"]


def plain(n):
    return content(n, f"본문 {n}", PLAIN)


@pytest.mark.parametrize(("short", "usable"), [(119, False), (120, True)])
def test_short_side_boundary(tmp_path, short, usable):
    d = deck(plain(1), content(2, "그림", PLAIN, img(tmp_path, "a.png", w=800, h=short)), plain(3))
    plan, scenes, _ = run(d, tmp_path)
    im = by_index(plan)[2]["image"]
    assert im["usable"] == int(usable) and im["image_too_small_side"] == int(not usable)
    assert im["image_too_small_area"] == 0
    assert (scenes[1]["template"] == "image_focus") is usable


@pytest.mark.parametrize(("box", "usable"), [((0, 0, 408, 406), False), ((0, 0, 408, 407), True)])
def test_area_boundary(tmp_path, box, usable):
    # 408*406 / (1920*1080) = 7.99%, 408*407 / (1920*1080) = 8.01%
    d = deck(plain(1), content(2, "그림", PLAIN, img(tmp_path, "a.png", box=box)), plain(3))
    plan, scenes, _ = run(d, tmp_path)
    im = by_index(plan)[2]["image"]
    assert im["usable"] == int(usable) and im["image_too_small_area"] == int(not usable)
    assert im["image_too_small_side"] == 0
    assert (scenes[1]["template"] == "image_focus") is usable


def test_area_falls_back_to_emu_when_box_missing(tmp_path):
    el = img(tmp_path, "a.png")
    el["box"] = None
    el["display_size_emu"] = [6096000, 3429000]  # 슬라이드의 25%
    plan, scenes, _ = run(deck(plain(1), content(2, "그림", PLAIN, el), plain(3)), tmp_path)
    assert by_index(plan)[2]["image"]["usable"] == 1 and scenes[1]["template"] == "image_focus"


def test_reason_counts_are_split_and_counted_once(tmp_path):
    pics = [
        img(tmp_path, "ok.png"),
        img(tmp_path, "thin.png", w=800, h=100),  # 짧은 변
        img(tmp_path, "tiny.png", box=(0, 0, 100, 100)),  # 면적
        img(tmp_path, "both.png", w=50, h=50, box=(0, 0, 10, 10)),  # 둘 다 걸리면 짧은 변으로만 센다
        img(tmp_path, "gone.png", write=False),  # 파일 없음
        img(tmp_path, "vec.emf"),
        img(tmp_path, "bmp.bmp"),
    ]
    plan, _, _ = run(deck(plain(1), content(2, "그림", PLAIN, *pics), plain(3)), tmp_path)
    s = by_index(plan)[2]
    assert s["image"] == {
        "pictures": 7, "usable": 1, "unsupported_image_format": 2, "image_file_missing": 1,
        "image_repeated_logo": 0, "image_too_small_side": 2, "image_too_small_area": 1,
    }  # fmt: skip
    assert {w["code"]: w["count"] for w in s["warnings"]} == {"unsupported_image_format": 2, "image_not_usable": 4}


@pytest.mark.parametrize(("slides", "logo"), [(2, False), (3, True)])
def test_repeated_bytes_are_logo_from_three_slides(tmp_path, slides, logo):
    body = [content(i, f"본문 {i}", PLAIN, img(tmp_path, f"logo{i}.png", color=(9, 9, 9))) for i in range(1, slides + 1)]
    plan, scenes, _ = run(deck(*body, plain(slides + 1)), tmp_path)
    for i in range(1, slides + 1):
        im = by_index(plan)[i]["image"]
        assert im["image_repeated_logo"] == int(logo) and im["usable"] == int(not logo)
    assert sum(sc["template"] == "image_focus" for sc in scenes) == (0 if logo else slides)


def test_logo_takes_precedence_over_size_reason(tmp_path):
    body = [content(i, f"본문 {i}", PLAIN, img(tmp_path, f"l{i}.png", w=50, h=50, color=(5, 5, 5))) for i in (1, 2, 3)]
    plan, _, _ = run(deck(*body), tmp_path)
    im = by_index(plan)[1]["image"]
    assert im["image_repeated_logo"] == 1 and im["image_too_small_side"] == 0


def test_largest_picture_is_chosen_and_extras_counted(tmp_path):
    pics = [
        img(tmp_path, "small.png", color=(1, 1, 1), box=(0, 0, 500, 500)),
        img(tmp_path, "big.png", color=(2, 2, 2), box=(0, 0, 900, 600)),
        img(tmp_path, "mid.png", color=(3, 3, 3), box=(0, 0, 700, 600)),
    ]
    plan, scenes, out = run(deck(plain(1), content(2, "그림", PLAIN, *pics), plain(3)), tmp_path)
    assert scenes[1]["image"] == {"path": "media/big.png"}
    assert {"code": "extra_images_dropped", "count": 2} in by_index(plan)[2]["warnings"]
    assert by_index(plan)[2]["image"]["usable"] == 3


def test_tie_breaks_by_pixels_then_order(tmp_path):
    a = img(tmp_path, "a.png", w=400, h=400, color=(1, 1, 1))
    b = img(tmp_path, "b.png", w=900, h=900, color=(2, 2, 2))
    c = img(tmp_path, "c.png", w=900, h=900, color=(3, 3, 3))
    _, scenes, _ = run(deck(plain(1), content(2, "그림", PLAIN, a, b, c), plain(3)), tmp_path)
    assert scenes[1]["image"] == {"path": "media/b.png"}  # 면적 같고 픽셀 같으면 먼저 나온 것


def test_unsupported_format_alone_does_not_skip_slide(tmp_path):
    d = deck(plain(1), content(2, "벡터", PLAIN, img(tmp_path, "v.emf"), img(tmp_path, "w.wmf")), plain(3))
    plan, scenes, _ = run(d, tmp_path)
    s = by_index(plan)[2]
    assert s["action"] == "converted" and scenes[1]["template"] == "title_bullets" and "image" not in scenes[1]
    assert s["warnings"] == [{"code": "unsupported_image_format", "count": 2}]
    assert s["image"]["usable"] == 0 and s["image"]["pictures"] == 2


def test_picture_only_slide_has_no_captions_and_low_target(tmp_path):
    d = deck(plain(1), slide(2, [tx("그림 슬라이드", 60), img(tmp_path, "fig.png")]), plain(3))
    plan, scenes, out = run(d, tmp_path)
    sc = scenes[1]
    assert sc["template"] == "image_focus" and sc["bullets"] == [] and sc["source_text"] == ""
    assert sc["role"] == "body" and sc["target_chars"] == 60
    assert {"code": "image_without_text"} in by_index(plan)[2]["warnings"]
    assert [scenes[0]["target_chars"], scenes[2]["target_chars"]] == [230, 230]
    assert (out / "media" / "fig.png").read_bytes() == (tmp_path / "media" / "fig.png").read_bytes()


def test_picture_only_roles_use_low_targets(tmp_path):
    pic = slide(9, [tx("그림 슬라이드", 60), img(tmp_path, "fig.png")])
    table = slide(1, [tx("표", 60), {"type": "table", "box": [0, 0, 10, 10], "rows": [["a"]]}])
    # 건너뛴 첫 슬라이드 뒤의 유일한 씬 = intro, 마지막 씬 = outro (첫 슬라이드가 그림+제목뿐이면 표지로 본다)
    _, only, _ = run(deck(table, pic), tmp_path, name="i")
    assert [(s["role"], s["target_chars"]) for s in only] == [("intro", 100)]
    _, last, _ = run(deck(plain(1), plain(2), pic), tmp_path, name="o")
    assert [(s["role"], s["target_chars"]) for s in last][-1] == ("outro", 100)


def test_picture_only_with_notes_keeps_normal_target_and_no_warning(tmp_path):
    d = deck(plain(1), slide(2, [tx("그림 슬라이드", 60), img(tmp_path, "fig.png")], notes="이 그림은 구조를 보여 줍니다."), plain(3))
    plan, scenes, _ = run(d, tmp_path)
    assert scenes[1]["target_chars"] == 200 and "구조를 보여 줍니다" in scenes[1]["source_text"]
    assert by_index(plan)[2]["notes_used"] is True
    assert all(w["code"] != "image_without_text" for w in by_index(plan)[2]["warnings"])


def test_title_only_slide_with_picture_becomes_image_focus(tmp_path):
    plan, scenes, _ = run(deck(plain(1), slide(2, [tx("제목뿐", 60), img(tmp_path, "fig.png")]), plain(3)), tmp_path)
    assert by_index(plan)[2]["action"] == "converted" and scenes[1]["title"] == "제목뿐"


def test_captions_are_at_most_three_verbatim_substrings(tmp_path):
    five = ["첫째 항목", "둘째 항목", "셋째 항목", "넷째 항목", "다섯째 항목"]
    d = deck(plain(1), content(2, "그림", five, img(tmp_path, "fig.png")), plain(3))
    plan, scenes, _ = run(d, tmp_path)
    sc = scenes[1]
    assert sc["bullets"] == ["첫째 항목", "셋째 항목", "다섯째 항목"]  # pick_even(5, 3)
    for b in sc["bullets"]:
        assert len(b) <= 15 and b in sc["source_text"]
    for b in five:  # 화면에 안 올린 항목도 대본 근거(source_text)에는 남는다
        assert b in sc["source_text"]
    assert {"code": "captions_trimmed", "count": 2} in by_index(plan)[2]["warnings"]
    assert sg.validate_slides({"scenes": scenes})


def test_one_to_three_items_all_become_captions(tmp_path):
    for n in (1, 2, 3):
        sub = tmp_path / f"n{n}"
        sub.mkdir()
        items = [f"항목 {i}번" for i in range(n)]
        plan, scenes, _ = run(deck(plain(1), content(2, "그림", items, img(sub, "f.png")), plain(3)), sub)
        assert scenes[1]["bullets"] == items
        assert all(w["code"] != "captions_trimmed" for w in by_index(plan)[2]["warnings"])


def test_prose_with_picture_has_no_captions(tmp_path):
    prose = "첫 번째 문장입니다. 두 번째 문장입니다. 세 번째 문장입니다."
    d = deck(plain(1), slide(2, [tx("그림", 60), tx(prose, 300), img(tmp_path, "fig.png")]), plain(3))
    _, scenes, _ = run(d, tmp_path)
    assert scenes[1]["template"] == "image_focus" and scenes[1]["bullets"] == []
    assert "두 번째 문장입니다" in scenes[1]["source_text"]


def test_long_caption_is_shortened_to_a_substring(tmp_path):
    long = "데이터 링크 계층은 프레임 단위로 오류를 검출한다"
    _, scenes, _ = run(deck(plain(1), content(2, "그림", [long], img(tmp_path, "f.png")), plain(3)), tmp_path)
    cap = scenes[1]["bullets"][0]
    assert 0 < len(cap) <= 15 and cap in long


def test_cover_ignores_pictures(tmp_path):
    first = slide(1, [tx("강의 제목", 400), img(tmp_path, "cover.png")])
    plan, scenes, out = run(deck(first, plain(2), plain(3)), tmp_path)
    s = by_index(plan)[1]
    assert s["action"] == "converted" and s["reason"] == "cover"  # 예전: merged_into_intro
    assert s["warnings"] == [{"code": "cover_image_ignored", "count": 1}]
    assert [sc["template"] for sc in scenes] == ["section_title", "title_bullets", "checklist"]  # S2b: 마지막 씬은 짧은 항목이라 checklist
    assert "image" not in scenes[0]
    assert not (out / "media").exists()  # 표지 그림은 복사하지 않는다
    assert scenes[0]["title"] == "강의 제목"


def test_first_slide_with_bullets_and_picture_is_not_a_cover(tmp_path):
    plan, scenes, _ = run(deck(content(1, "첫 슬라이드", PLAIN, img(tmp_path, "f.png")), plain(2)), tmp_path)
    assert by_index(plan)[1]["action"] == "converted" and scenes[0]["template"] == "image_focus"
    assert scenes[0]["role"] == "intro"


@pytest.mark.parametrize("kind", ["complex", "table", "code"])
def test_other_skip_rules_still_win_over_pictures(tmp_path, kind):
    pic = img(tmp_path, "f.png")
    if kind == "complex":
        bad = slide(2, [tx("제목", 60), tx(PLAIN, 300, bullet=True), pic], empty=s2s.SKIP_EMPTY_SHAPE_THRESHOLD)
        reason = "complex_shapes"
    elif kind == "table":
        bad = slide(2, [tx("제목", 60), {"type": "table", "box": [0, 0, 10, 10], "rows": [["a"]]}, pic])
        reason = "table_slide"
    else:
        bad = slide(2, [tx("제목", 60), tx(["int a = 1;", "int b = 2;", "f(a);", "return 0;"], 300), pic])
        reason = "code_slide"
    plan, scenes, _ = run(deck(plain(1), bad, plain(3)), tmp_path)
    assert by_index(plan)[2]["reason"] == reason and len(scenes) == 2


def table(rows):
    return {"type": "table", "box": [800, 300, 900, 600], "rows": rows}


ROLE_ROWS = [["파트", "담당"], ["웹 화면", "윤서"], ["대본", "은석"], ["자막", "찬민"]]


def test_short_two_column_table_becomes_items(tmp_path):
    """2열 짧은 표: 첫 줄은 열 이름(화면에서 뺀다), 나머지 줄은 "이름 · 값" 항목. 표 밖의 글과 열 이름은 source_text 로."""
    d = deck(plain(1), slide(2, [tx("역할 배분", 60), tx("역할을 나누어 개발", 200), table(ROLE_ROWS)]), plain(3))
    plan, scenes, _ = run(d, tmp_path)
    s = by_index(plan)[2]
    assert s["action"] == "converted" and {"code": "table_to_items", "count": 3} in s["warnings"]
    sc = scenes[1]
    assert sc["title"] == "역할 배분" and sc["bullets"] == ["웹 화면 · 윤서", "대본 · 은석", "자막 · 찬민"]
    assert sc["source_text"].startswith("파트 / 담당. 역할을 나누어 개발")
    assert "웹 화면: 윤서." in sc["source_text"] and "자막: 찬민." in sc["source_text"]


def test_long_row_makes_the_whole_table_show_names_only(tmp_path):
    """한 줄이라도 "이름 · 값"이 15자를 넘으면 모든 줄을 이름만 화면에 쓴다 (값 일부만 잘려 보이지 않게). 값은 source_text 에."""
    rows = [["파트", "담당"], ["슬라이드 분석 후 개선", "정민서, 조한울"], ["대본", "은석"]]
    plan, scenes, _ = run(deck(plain(1), slide(2, [tx("역할 배분", 60), table(rows)]), plain(3)), tmp_path)
    assert scenes[1]["bullets"] == ["슬라이드 분석 후 개선", "대본"]
    assert "슬라이드 분석 후 개선: 정민서, 조한울." in scenes[1]["source_text"]


@pytest.mark.parametrize(
    "rows",
    [
        [["구분", "TCP", "UDP"], ["연결", "확인", "바로"], ["속도", "느림", "빠름"]],  # 3열 비교표
        [["파트", "담당"], ["웹", "윤서"]],  # 내용 1줄
        [["파트", "담당"], ["웹", ""], ["대본", "은석"]],  # 빈 칸
        [["파트", "담당"], ["웹", "가" * 31], ["대본", "은석"]],  # 긴 칸
        [["파트", "담당"]] + [[f"항목 {i}", "값"] for i in range(13)],  # 13줄
    ],
)
def test_other_tables_are_still_skipped(tmp_path, rows):
    plan, _, _ = run(deck(plain(1), slide(2, [tx("제목", 60), table(rows)]), plain(3)), tmp_path)
    assert by_index(plan)[2]["action"] == "skipped" and by_index(plan)[2]["reason"] == "table_slide"


def test_two_tables_are_still_skipped(tmp_path):
    plan, _, _ = run(deck(plain(1), slide(2, [tx("제목", 60), table(ROLE_ROWS), table(ROLE_ROWS)]), plain(3)), tmp_path)
    assert by_index(plan)[2]["reason"] == "table_slide"


COMPARE_ROWS = [["", "우리 앱", "A사", "B사"], ["예약 기능", "O", "X", "O"], ["실시간 알림", "○", "○", "×"], ["포인트 적립", "✓", "", "-"]]


def compare_deck(rows=COMPARE_ROWS):
    return deck(plain(1), slide(2, [tx("경쟁 서비스 비교", 60), table(rows)]), plain(3))


def test_ox_compare_table_becomes_row_items_in_classic(tmp_path):
    """O/X 비교표: 행 이름이 항목, 칸 원문은 source_text 로 (classic 화면에는 표시가 없고 대본이 말한다)."""
    plan, scenes, _ = run(compare_deck(), tmp_path)
    s, sc = by_index(plan)[2], scenes[1]
    assert s["action"] == "converted" and {"code": "table_compare", "count": 3} in s["warnings"]
    assert sc["bullets"] == ["예약 기능", "실시간 알림", "포인트 적립"]
    assert sc["source_text"].startswith("우리 앱 / A사 / B사. 예약 기능: 우리 앱 O, A사 X, B사 O.")
    assert "포인트 적립: 우리 앱 ✓, A사 -, B사 -." in sc["source_text"]


def test_ox_compare_table_becomes_explain_table_in_explainer():
    outcomes, scenes = s2s.convert_deck(compare_deck(), s2s.Chooser(), style="explainer")
    sc = scenes[1]
    assert sc["template"] == "explain_table" and sc["bullets"] == ["예약 기능", "실시간 알림", "포인트 적립"]
    assert sc["columns"] == ["우리 앱", "A사", "B사"]
    assert sc["cells"] == [["check", "x", "check"], ["check", "check", "x"], ["check", "none", "none"]]
    assert outcomes[1].ex_from == ["cards"] and outcomes[1].ex_rejects == [[]]


@pytest.mark.parametrize(
    "rows",
    [
        [["", "우리", "A사"], ["예약", "O", "△"], ["알림", "O", "X"]],  # O/X 가 아닌 표시
        [["", "우리", "A사"], ["예약", "", "-"], ["알림", "-", ""]],  # 모두 빈칸
        [["", "우리", "A사"]] + [[f"기능 {i}", "O", "X"] for i in range(5)],  # 5행 (explain_table 최대 4행)
        [["", "가", "나", "다", "라", "마"], ["예약", "O", "X", "O", "X", "O"], ["알림", "O", "X", "O", "X", "O"]],  # 값 열 5개
        [["", "우리", ""], ["예약", "O", "X"], ["알림", "O", "X"]],  # 열 이름 빈칸
    ],
)
def test_other_compare_like_tables_are_still_skipped(tmp_path, rows):
    plan, _, _ = run(compare_deck(rows), tmp_path)
    assert by_index(plan)[2]["reason"] == "table_slide"


TEXT_ROWS = [["방법", "하는 일", "예시"], ["GET", "가져오기", "글 목록 보기"], ["POST", "새로 만들기", "글 쓰기"], ["PUT", "바꾸기", ""]]


def test_text_table_is_still_skipped_in_classic(tmp_path):
    """글 칸 표는 설명형에서만 표 화면이 된다 (classic 결과는 그대로)."""
    plan, _, _ = run(compare_deck(TEXT_ROWS), tmp_path)
    assert by_index(plan)[2]["reason"] == "table_slide"


def test_text_table_becomes_explain_table_with_texts_in_explainer():
    outcomes, scenes = s2s.convert_deck(compare_deck(TEXT_ROWS), s2s.Chooser(), style="explainer")
    sc = scenes[1]
    assert sc["template"] == "explain_table" and sc["bullets"] == ["GET", "POST", "PUT"] and "cells" not in sc
    assert sc["columns"] == ["하는 일", "예시"]
    assert sc["texts"] == [["가져오기", "글 목록 보기"], ["새로 만들기", "글 쓰기"], ["바꾸기", ""]]
    assert {"code": "table_text", "count": 3} in outcomes[1].warnings
    assert "GET: 하는 일 가져오기, 예시 글 목록 보기." in sc["source_text"] and "PUT: 하는 일 바꾸기, 예시 -." in sc["source_text"]


@pytest.mark.parametrize(
    "rows",
    [
        [["방법", "하는 일", "예시"], ["GET", "가나다라 " * 9, "보기"], ["POST", "쓰기", "글"]],  # 칸 글이 32px 에서도 두 줄을 넘는다
        [["방법", "하는 일", "예시"]] + [[f"방법 {i}", "가져오기", "보기"] for i in range(5)],  # 5행
        [["방법", "하는 일", ""], ["GET", "가져오기", "보기"], ["POST", "쓰기", "글"]],  # 열 이름 빈칸
        [["방법", "하는 일", "예시"], ["GET", "", ""], ["POST", "", ""]],  # 칸 글이 모두 빈칸
    ],
)
def test_text_tables_over_the_limit_stay_skipped_in_explainer(rows):
    outcomes, _ = s2s.convert_deck(compare_deck(rows), s2s.Chooser(), style="explainer")
    assert outcomes[1].action == "skipped" and outcomes[1].reason == "table_slide"


# ---------------------------------------------------------------- 아이콘 그림 (주인공 그림에서 뺀다)

ICON_BOX = (100, 400, 450, 450)  # 슬라이드 면적의 약 9.8% (면적 기준 8%는 넘고 아이콘 기준 15% 미만)


def icon(tmp_path, name, w=256, h=256, transparent=True, box=ICON_BOX, color=(20, 120, 200)):
    """가운데에 색 도형이 있고 배경이 투명한(또는 흰) png."""
    from PIL import Image, ImageDraw

    (tmp_path / "media").mkdir(parents=True, exist_ok=True)
    im = Image.new("RGBA" if transparent else "RGB", (w, h), (0, 0, 0, 0) if transparent else (255, 255, 255))
    ImageDraw.Draw(im).ellipse((w // 4, h // 4, w * 3 // 4, h * 3 // 4), fill=color)
    im.save(tmp_path / "media" / name)
    return {"type": "image", "name": name, "box": list(box), "path": f"media/{name}", "pixel_size": [w, h],
            "display_size_emu": [1, 1]}  # fmt: skip


def test_transparent_square_icon_is_not_the_main_picture(tmp_path):
    plan, scenes, _ = run(deck(plain(1), content(2, "장바구니", PLAIN, icon(tmp_path, "cart.png")), plain(3)), tmp_path)
    s = by_index(plan)[2]
    assert scenes[1]["template"] != "image_focus" and "image" not in scenes[1]
    assert s["image"]["image_icon_like"] == 1 and s["image"]["usable"] == 0
    assert {"code": "image_not_usable", "count": 1} in s["warnings"]


def test_opaque_single_small_square_picture_is_still_used(tmp_path):
    """배경이 있는 그림 한 장은 아이콘인지 알 수 없으므로 옛 동작 (작은 사진일 수 있다)."""
    pic = icon(tmp_path, "photo.png", transparent=False)
    plan, scenes, _ = run(deck(plain(1), content(2, "사진", PLAIN, pic), plain(3)), tmp_path)
    assert scenes[1]["template"] == "image_focus" and "image_icon_like" not in by_index(plan)[2]["image"]


def test_two_small_square_pictures_are_icons(tmp_path):
    pics = [icon(tmp_path, "a.png", transparent=False, color=(1, 1, 1)),
            icon(tmp_path, "b.png", transparent=False, color=(2, 2, 2), box=(900, 400, 450, 450))]  # fmt: skip
    plan, scenes, _ = run(deck(plain(1), content(2, "기능 두 개", PLAIN, *pics), plain(3)), tmp_path)
    assert scenes[1]["template"] != "image_focus" and by_index(plan)[2]["image"]["image_icon_like"] == 2


@pytest.mark.parametrize(
    "kw",
    [{"box": (0, 0, 600, 600)},  # 면적 17%: 크게 놓인 그림
     {"w": 512, "h": 256, "box": (0, 0, 600, 300)}],  # 가로로 긴 그림 (다이어그램)
)  # fmt: skip
def test_large_or_wide_transparent_picture_is_still_used(tmp_path, kw):
    plan, scenes, _ = run(deck(plain(1), content(2, "그림", PLAIN, icon(tmp_path, "d.png", **kw)), plain(3)), tmp_path)
    assert scenes[1]["template"] == "image_focus"


def test_icon_next_to_a_real_picture_leaves_the_real_picture(tmp_path):
    pics = [icon(tmp_path, "cam.png"), img(tmp_path, "photo.png")]
    plan, scenes, _ = run(deck(plain(1), content(2, "카메라", PLAIN, *pics), plain(3)), tmp_path)
    assert scenes[1]["image"] == {"path": "media/photo.png"}
    assert by_index(plan)[2]["image"]["image_icon_like"] == 1 and by_index(plan)[2]["image"]["usable"] == 1


def test_picture_slide_without_title_is_still_skipped(tmp_path):
    plan, _, _ = run(deck(plain(1), slide(2, [img(tmp_path, "f.png")]), plain(3)), tmp_path)
    assert by_index(plan)[2]["action"] == "skipped" and by_index(plan)[2]["reason"] == "no_text"


def test_image_scene_media_and_plan_are_relative_and_text_free(tmp_path):
    d = deck(plain(1), content(2, "그림", ["비밀 항목 문장"], img(tmp_path, "fig.png")), plain(3))
    plan, scenes, out = run(d, tmp_path)
    for raw in ((out / "scenes_input.json").read_text(encoding="utf-8"), (out / "plan.json").read_text(encoding="utf-8")):
        assert str(tmp_path) not in raw and "/tmp/" not in raw
    assert scenes[1]["image"]["path"] == "media/fig.png" and (out / scenes[1]["image"]["path"]).is_file()
    assert "비밀 항목 문장" not in (out / "plan.json").read_text(encoding="utf-8")
    assert plan["constants"]["image"]["min_short_px"] == 120 and plan["constants"]["image"]["min_area_ratio"] == 0.08
    assert plan["summary"]["image_scenes"] == 1


def test_image_deck_is_deterministic(tmp_path):
    d = deck(plain(1), content(2, "그림", PLAIN, img(tmp_path, "fig.png")), plain(3))
    _, a, out_a = run(d, tmp_path, name="a")
    _, b, out_b = run(d, tmp_path, name="b")
    assert a == b and (out_a / "plan.json").read_text() == (out_b / "plan.json").read_text()


# ---------------------------------------------------------------- 섹션 이름 정규화 (D1b-1)


def _sections(tmp_path, *titles, name="o"):
    plan, scenes, out = run(deck(*[plain_t(i + 1, t) for i, t in enumerate(titles)]), tmp_path, name=name)
    return plan, [s["section"] for s in scenes], out


def plain_t(n, title):
    return content(n, title, PLAIN)


def test_spacing_difference_is_one_section_with_first_spelling(tmp_path):
    plan, secs, _ = _sections(tmp_path, "인수와 매개변수", "인수와 매개 변수", " 인수와  매개변수 ")
    assert secs == ["인수와 매개변수"] * 3
    assert plan["section_merged_count"] == 1  # 문자열이 바뀐 씬은 둘째뿐 (셋째는 norm 후 첫 철자와 같다)


def test_first_spelling_wins_even_if_spaced(tmp_path):
    _, secs, _ = _sections(tmp_path, "인수와 매개 변수", "인수와 매개변수")
    assert secs == ["인수와 매개 변수"] * 2


def test_case_difference_is_one_section(tmp_path):
    plan, secs, _ = _sections(tmp_path, "OSI Model", "osi model", "Osi  MODEL")
    assert secs == ["OSI Model"] * 3 and plan["section_merged_count"] == 2


def test_same_name_returning_later_keeps_first_spelling(tmp_path):
    plan, secs, _ = _sections(tmp_path, "첫째 장", "둘째 장", "첫째장")
    assert secs == ["첫째 장", "둘째 장", "첫째 장"] and plan["section_merged_count"] == 1


def test_different_names_are_not_merged(tmp_path):
    plan, secs, _ = _sections(tmp_path, "계층 구조", "계층 구조도", "계층")
    assert secs == ["계층 구조", "계층 구조도", "계층"] and plan["section_merged_count"] == 0


def test_punctuation_still_distinguishes(tmp_path):
    plan, secs, _ = _sections(tmp_path, "TCP/IP", "TCP-IP", "TCP/IP?", "TCP IP")
    assert secs == ["TCP/IP", "TCP-IP", "TCP/IP?", "TCP IP"] and plan["section_merged_count"] == 0
    assert s2s.section_key("TCP IP") == s2s.section_key("TCPIP")  # 공백만 다르면 같은 키


def test_section_key_nfc_and_whitespace():
    import unicodedata

    assert s2s.section_key(unicodedata.normalize("NFD", "한글 제목")) == s2s.section_key("한글제목")
    assert s2s.section_key("A\tB  c") == "abc"


def test_normalization_changes_only_section_strings(tmp_path):
    d = deck(plain_t(1, "A B"), plain_t(2, "AB"), plain_t(3, "다른 것"))
    _, scenes, _ = run(d, tmp_path)
    assert [s["title"] for s in scenes] == ["A B", "AB", "다른 것"]  # title 은 그대로
    _, other, _ = run(deck(plain_t(1, "A B"), plain_t(2, "CD"), plain_t(3, "다른 것")), tmp_path, name="p")
    assert [s["template"] for s in scenes] == [s["template"] for s in other] and len(scenes) == 3


def test_label_section_names_are_normalized_too(tmp_path):
    lab = lambda n, t: tx(f"SECTION 1 · {t}", 20)  # noqa: E731
    a = slide(1, [lab(1, "인수와 매개변수"), tx("제목 하나", 60), tx(PLAIN, 300, bullet=True)])
    b = slide(2, [lab(2, "인수와 매개 변수"), tx("제목 둘", 60), tx(PLAIN, 300, bullet=True)])
    _, scenes, _ = run(deck(a, b), tmp_path)
    assert [s["section"] for s in scenes] == ["인수와 매개변수"] * 2


def test_hand_written_input_is_not_normalized(tmp_path):
    src = {"scenes": [{"section": "A B", "title": "t1", "bullets": ["가"], "source_text": "x"},
                      {"section": "AB", "title": "t2", "bullets": ["가"], "source_text": "x"}]}
    assert [s["section"] for s in sg.validate_slides(src)] == ["A B", "AB"]


def test_plan_has_no_section_names(tmp_path):
    plan, _, out = _sections(tmp_path, "비밀섹션이름", "비밀 섹션 이름")
    raw = (out / "plan.json").read_text(encoding="utf-8")
    assert "비밀" not in raw and plan["section_merged_count"] == 1


def paras_box(texts, y, x=980):
    return {
        "type": "text", "name": "t", "box": [x, y, 880, 88], "text": "\n".join(texts), "min_font_pt": 22,
        "paragraphs": [{"text": t, "level": 0, "bullet": False, "font_pt": 22} for t in texts],
    }  # fmt: skip


def test_keyword_across_manual_bullet_paragraphs_passes_the_source_check(tmp_path):
    """손 글머리("- ")를 뗀 두 문단에 걸친 키워드도 원문으로 인정한다 (예전: keyword_not_in_source 로 슬라이드가 빠짐)."""
    box1 = paras_box(["- 슬라이드와 음성의 타이밍을 맞춰 시청은 더 자연스럽게", "- 자연스러운 음성, 핵심이 드러나는 화면 구성으로"], 400)
    box2 = paras_box(["- 기존에 제작한 영상도 다시 수정할 수 있게", "- 원하는 구간을 잘라 길이를 조절하고"], 600)
    plan, scenes, _ = run(deck(plain(1), slide(2, [tx("프로그램 밑그림", 60), box1, box2]), plain(3)), tmp_path)
    s = by_index(plan)[2]
    assert s["action"] == "converted", s.get("reason")
    assert any(w["code"] == "manual_bullet_removed" for w in s["warnings"])
    assert all(not b.startswith("- ") for b in scenes[1]["bullets"])


def soft_box(text, y, x=980):
    """한 문단 안에 줄바꿈(Shift+Enter)이 든 글 상자."""
    return {
        "type": "text", "name": "t", "box": [x, y, 880, 88], "text": text, "min_font_pt": 22,
        "paragraphs": [{"text": text, "level": 0, "bullet": False, "font_pt": 22}],
    }  # fmt: skip


def body_paras(e):
    return [p.text for p in s2s._body_paragraphs(e)]


def test_soft_line_breaks_with_manual_bullets_become_separate_paragraphs():
    assert body_paras(soft_box("- 영상 형식은 자유\n- 제공해 줄 수 있는 자료 없음", 400)) == [
        "- 영상 형식은 자유", "- 제공해 줄 수 있는 자료 없음",
    ]  # fmt: skip
    # 손 글머리가 2줄 이상이면 기호 없는 줄도 따로 (화살표 결론 줄)
    assert body_paras(soft_box("- 도구가 분리됨\n- 비용 부담\n→ 통합 환경 필요", 400)) == ["- 도구가 분리됨", "- 비용 부담", "→ 통합 환경 필요"]


def test_soft_line_breaks_without_two_manual_bullets_are_joined_as_before():
    assert body_paras(soft_box("컴퓨터 → 공유기 → 서버\n각 장비는 서로 다른 역할", 400)) == ["컴퓨터 → 공유기 → 서버 각 장비는 서로 다른 역할"]
    assert body_paras(soft_box("- 하나뿐인 기호 줄\n이어지는 설명", 400)) == ["- 하나뿐인 기호 줄 이어지는 설명"]


def test_no_dash_left_inside_keywords_from_soft_line_breaks(tmp_path):
    """예전: 둘째 줄의 "- "가 남아 "- 제공해 줄 수 있는 자료" 같은 키워드가 됐다."""
    box = soft_box("- 영상 형식은 자유\n- 제공해 줄 수 있는 자료 없음", 300)
    plan, scenes, _ = run(deck(plain(1), slide(2, [tx("기타 정보", 60), box]), plain(3)), tmp_path)
    assert by_index(plan)[2]["action"] == "converted"
    assert scenes[1]["bullets"] and all("- " not in b for b in scenes[1]["bullets"])


def sized_box(texts, y, pt, h, x=980):
    return {
        "type": "text", "name": "t", "box": [x, y, 880, h], "text": "\n".join(texts), "min_font_pt": pt,
        "paragraphs": [{"text": t, "level": 0, "bullet": False, "font_pt": pt} for t in texts],
    }  # fmt: skip


def stacked_slide(n, head_pt=28, gap=8):
    """소제목(한 줄) + 바로 아래 내용 상자(두 줄)가 세 번 쌓인 슬라이드 (중간보고 7쪽 꼴)."""
    els, y = [tx("프로그램 밑그림", 60)], 400
    for head, lines in (
        ("첫 번째. 필요한 모든 도구", ["툴을 하나로", "오가는 번거로움 없이"]),
        ("두 번째. 완성도 높은 영상", ["타이밍을 맞춰 자연스럽게", "자연스러운 음성"]),
        ("세 번째. 언제든 수정 가능", ["다시 수정할 수 있게", "구간을 잘라 조절"]),
    ):
        els += [sized_box([head], y, head_pt, 55), sized_box(lines, y + 55 + gap, 22, 88)]
        y += 200
    return slide(n, els)


def test_heading_over_box_becomes_one_item(tmp_path):
    plan, scenes, _ = run(deck(plain(1), stacked_slide(2), plain(3)), tmp_path)
    s = by_index(plan)[2]
    assert {"code": "heading_box_merged", "count": 3} in s["warnings"] and s["scenes"] == 1
    assert scenes[1]["bullets"] == ["필요한 모든 도구", "완성도 높은 영상", "언제든 수정 가능"]
    assert "타이밍을 맞춰 자연스럽게 자연스러운 음성" in scenes[1]["source_text"]  # 상자 내용은 대본 근거로


@pytest.mark.parametrize(("head_pt", "gap"), [(22, 8), (28, 80)])  # 같은 크기 / 멀리 떨어짐
def test_heading_and_box_are_not_merged_without_size_or_closeness(tmp_path, head_pt, gap):
    plan, scenes, _ = run(deck(plain(1), stacked_slide(2, head_pt=head_pt, gap=gap), plain(3)), tmp_path)
    s = by_index(plan)[2]
    assert all(w["code"] != "heading_box_merged" for w in s["warnings"])
    bullets = [b for i in s["scene_indexes"] for b in scenes[i]["bullets"]]
    assert "자연스럽게 자연스러운 음성" not in bullets  # 여러 문단 상자는 첫 문단으로만 키워드 (두 문단에 걸치지 않는다)


def card_slide(n, gap=38):
    """가운데 정렬 카드 제목 + 그 아래 왼쪽 정렬 내용 상자가 3칸 (중간보고 2쪽 꼴). 제목과 내용의 왼쪽 x 가 다르다."""
    els = [tx("교육용 영상 자동 생성", 60)]
    for (hx, bx), head, lines in zip(
        [(220, 105), (837, 696), (1455, 1324)],
        ["문제점 정리", "핵심 기능", "추가 기능"],
        [["제작에 많은 시간", "수작업으로 다시 제작"], ["대본 자동 작성", "음성으로 변환"], ["아바타 화자", "다국어 버전"]],
        strict=True,
    ):
        els.append({"type": "text", "name": "t", "box": [hx, 559, 247, 56], "text": head,
                    "paragraphs": [{"text": head, "level": 0, "bullet": False, "font_pt": 28}]})  # fmt: skip
        els.append({"type": "text", "name": "t", "box": [bx, 559 + 56 + gap, 551, 96], "text": "\n".join(lines),
                    "paragraphs": [{"text": t, "level": 0, "bullet": False, "font_pt": 22} for t in lines]})  # fmt: skip
    return slide(n, els)


def test_centered_card_heading_and_left_aligned_body_are_one_column(tmp_path):
    """예전: 왼쪽 x 로만 열을 나눠 제목 3개와 내용 3개가 6칸이 됐다. 가로로 겹치고 위아래로 붙으면 같은 카드다."""
    plan, scenes, _ = run(deck(plain(1), card_slide(2), plain(3)), tmp_path)
    s = by_index(plan)[2]
    assert s["scenes"] == 1 and scenes[1]["template"] == "cards"
    assert scenes[1]["bullets"] == ["문제점 정리", "핵심 기능", "추가 기능"]
    src = scenes[1]["source_text"]
    assert src.index("문제점 정리") < src.index("제작에 많은 시간") < src.index("핵심 기능") < src.index("대본 자동 작성")


def test_far_apart_heading_and_body_are_not_merged_into_one_column(tmp_path):
    plan, scenes, _ = run(deck(plain(1), card_slide(2, gap=300), plain(3)), tmp_path)
    bullets = [b for i in by_index(plan)[2]["scene_indexes"] for b in scenes[i]["bullets"]]
    assert len(bullets) > 3  # 합치지 않으면 예전처럼 제목과 내용이 따로 항목이 된다


def test_generic_card_label_is_kept_when_other_cards_have_real_titles(tmp_path):
    """한 카드만 일반 라벨("문제점")이면 바꾸지 않는다 (카드 제목이 어긋나지 않게). 예전: "제작에 많은 시간 / 핵심 기능 / 추가 기능"."""
    s = card_slide(2)
    s["elements"][1]["text"] = s["elements"][1]["paragraphs"][0]["text"] = "문제점"
    plan, scenes, _ = run(deck(plain(1), s, plain(3)), tmp_path)
    assert scenes[1]["bullets"] == ["문제점", "핵심 기능", "추가 기능"]
    assert all(w["code"] != "label_as_item_head" for w in by_index(plan)[2]["warnings"])


def boxed(text, x, y, w, h, pt):
    return {"type": "text", "name": "t", "box": [x, y, w, h], "text": text,
            "paragraphs": [{"text": text, "level": 0, "bullet": False, "font_pt": pt}]}  # fmt: skip


def subtitle_slide(n, sub_y=313, sub_pt=24, beside=False):
    """제목(48pt, y 208~300) + 바로 아래 부제 한 줄 + 아래 항목 3줄 (중간보고 7쪽 꼴)."""
    els = [boxed("프로그램 밑그림", 184, 208, 603, 92, 48), boxed("영상 제작의 복잡함을 간결하게", 141, sub_y, 829, 47, sub_pt)]
    if beside:  # 같은 줄 오른쪽에 다른 요소 (표의 첫 줄)
        els.append(boxed("오른쪽 칸 설명", 1000, sub_y, 600, 47, sub_pt))
    els += [boxed(t, 141, 500 + i * 120, 829, 60, 22) for i, t in enumerate(["하나로 모은 도구", "자연스러운 음성", "언제든 수정"])]
    return slide(n, els)


def test_subtitle_under_the_title_goes_to_source_text(tmp_path):
    plan, scenes, _ = run(deck(plain(1), subtitle_slide(2), plain(3)), tmp_path)
    s = by_index(plan)[2]
    assert {"code": "subtitle_to_source", "count": 1} in s["warnings"]
    assert "영상 제작의 복잡함을 간결하게" not in scenes[1]["bullets"]
    assert scenes[1]["source_text"].startswith("영상 제작의 복잡함을 간결하게")


@pytest.mark.parametrize("kw", [{"sub_y": 400}, {"sub_pt": 40}, {"beside": True}])  # 멀리 / 제목만큼 큼 / 같은 줄에 다른 요소
def test_not_a_subtitle(tmp_path, kw):
    plan, scenes, _ = run(deck(plain(1), subtitle_slide(2, **kw), plain(3)), tmp_path)
    assert all(w["code"] != "subtitle_to_source" for w in by_index(plan)[2]["warnings"])


def test_single_body_paragraph_is_never_a_subtitle(tmp_path):
    """본문이 제목 아래 문단 하나뿐이면 그것이 내용이다 (bad_deck 2쪽 꼴)."""
    s = slide(2, [boxed("OSI 7계층이란?", 100, 29, 800, 101, 30), boxed("OSI 7계층은 통신을 일곱 단계로 나눈 표준 모델", 100, 158, 1600, 60, 15)])
    plan, _, _ = run(deck(plain(1), s, plain(3)), tmp_path)
    assert all(w["code"] != "subtitle_to_source" for w in by_index(plan)[2]["warnings"])

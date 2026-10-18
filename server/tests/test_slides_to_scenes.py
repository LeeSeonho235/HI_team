"""slides_to_scenes 테스트. 실제 호출 없음 (가짜 LLM + 소켓 차단). 샘플 PPTX 를 실제로 import 한 결과를 쓴다."""

import json
import socket
import urllib.request

import pytest

from core.config import REPO_ROOT
from media.pptx_parse import parse_pptx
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


@pytest.fixture(scope="module")
def decks():
    return {"good": parse_pptx(GOOD).data, "bad": parse_pptx(BAD).data}


def run(data, tmp_path, name="o", llm=None, max_calls=10):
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
    assert s[1]["action"] == "merged_into_intro"
    assert s[3]["scenes"] == 3  # 글머리 9개 -> 씬 3개
    assert s[3]["action"] == "converted"
    assert s[7]["action"] == "skipped" and s[7]["reason"] == "title_only"
    assert s[5]["action"] == "skipped" and s[5]["reason"] == "complex_shapes"
    assert s[5]["warnings"] == [
        {"code": "complex_shapes", "empty_shape_count": 11, "threshold": s2s.SKIP_EMPTY_SHAPE_THRESHOLD}
    ]
    assert s[4]["reason"] == "image_slide" and s[6]["reason"] == "table_slide"
    assert plan["constants"]["skip_empty_shape_threshold"] == 10
    assert len(scenes) == 5


def test_bad_deck_roles_and_targets(decks, tmp_path):
    _, scenes, _ = run(decks["bad"], tmp_path)
    assert [s["role"] for s in scenes] == ["intro", "body", "body", "body", "outro"]
    assert [s["target_chars"] for s in scenes] == [230, 200, 200, 200, 230]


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


def test_cover_merged_into_first_scene_and_greeting_removed(decks, tmp_path):
    _, scenes, _ = run(decks["bad"], tmp_path)
    assert "홍길동" in scenes[0]["source_text"]  # 표지 텍스트가 첫 씬 source_text 앞에 합쳐짐
    assert "감사합니다" not in scenes[-1]["source_text"]


# ---------------------------------------------------------------- good_deck


def test_good_deck(decks, tmp_path):
    plan, scenes, _ = run(decks["good"], tmp_path)
    s = by_index(plan)
    assert s[1]["action"] == "merged_into_intro"
    assert s[5]["reason"] == "table_slide" and s[6]["reason"] == "image_slide"
    # 글머리를 3개로 채우지 않는다: 슬라이드 3은 7개 -> 4+3, 슬라이드 4는 4개 -> 한 씬
    assert s[2]["scenes"] == 1 and s[3]["scenes"] == 2 and s[4]["scenes"] == 1 and s[7]["scenes"] == 1
    assert [len(sc["bullets"]) for sc in scenes] == [3, 4, 3, 4, 3]
    assert scenes[0]["section"] == "왜 계층일까"  # SECTION n · 이름 라벨의 이름
    assert scenes[0]["bullets"] == ["역할 분담", "부분 교체", "쉬운 문제 추적"]
    assert s[2]["notes_used"] is True
    assert scenes[-1]["role"] == "outro"


def test_notes_come_before_slide_text(decks, tmp_path):
    _, scenes, _ = run(decks["good"], tmp_path)
    notes = decks["good"]["slides"][1]["notes"].split(".")[0]
    src = scenes[0]["source_text"]
    assert notes in src and src.index(notes) < src.index("한 계층은 한 가지 일만 맡아요")


# ---------------------------------------------------------------- 공통 보장


@pytest.mark.parametrize("deck", ["good", "bad"])
def test_all_scenes_valid_and_keywords_verbatim(decks, tmp_path, deck):
    plan, scenes, _ = run(decks[deck], tmp_path)
    assert sg.validate_slides({"scenes": scenes})  # script_gen 입력 검증 통과
    for sc in scenes:
        assert 1 <= len(sc["bullets"]) <= 4 and all(0 < len(b) <= 15 for b in sc["bullets"])
        assert sc["template"] == "title_bullets"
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
    assert len(scenes[0]["bullets"]) == 3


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
    assert "슬라이드 7 건너뜀: title_only" in out
    assert "슬라이드 5 건너뜀: complex_shapes" in out and "경고" in out
    assert (tmp_path / "o" / "plan.json").exists()


def test_cli_bad_input(tmp_path, capsys):
    src = tmp_path / "x.json"
    src.write_text("{}", encoding="utf-8")
    assert s2s.main([str(src), "--out", str(tmp_path / "o")]) == 1

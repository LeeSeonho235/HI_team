"""웹 문서 흐름의 mock 목차(heading_outline)가 이웃한 짝 문단(나쁜 예/좋은 예, 전/후 등)을 한 덩어리로 넣는지. 실제 API 호출 없음.

짝 판정 3가지: ① 문단 첫머리가 짝 표현 ② ## 아래 작은 제목(heading 경로 마지막 단계)이 짝 표현 ③ 짝 표현만 있는 한 줄 문단이
다음 문단의 머리말. 짝 덩어리는 섹션 몫을 넘어도 섹션 상한(5)까지 통째로, 못 넣으면 그 섹션만 예전처럼 넣고 pair_dropped 경고.
"""

from pathlib import Path

import pytest

from pipeline.outline import PAIR_WORDS, budget, heading_outline, load_sources, pair_label, pair_lead, run_outline
from pipeline.sources import write_sources

# 짝 문단이 빈 줄로 나뉜 섹션 하나 + 세 단계 섹션 하나 (숫자·고유 이름 없음)
EMAIL_PAIRS = """# 업무 메일 다듬기

업무 메일을 더 읽기 쉽게 쓰는 방법을 모았습니다.

## 메일을 쓰기 전에

메일을 쓰기 전에 무엇을 부탁할지 한 줄로 정리해 봅니다.
받는 사람이 이미 아는 내용은 짧게 줄여도 됩니다.

## 첫 문장 정하기

첫 문장에는 이 메일을 보내는 까닭을 바로 적습니다.
인사말은 짧게 두고 용건을 앞으로 당깁니다.

## 이렇게 바꿔 보자

나쁜 예는 긴 인사로 시작해서 용건이 맨 끝에 나오는 메일입니다.
읽는 사람은 무엇을 해야 하는지 끝까지 읽어야 알 수 있습니다.

좋은 예는 첫 줄에 부탁할 일과 답이 필요한 때를 함께 적는 메일입니다.
읽는 사람은 첫 줄만 보고도 무엇을 할지 바로 압니다.

## 보내기 전 세 단계

첫째, 받는 사람 주소가 맞는지 다시 봅니다.
둘째, 첨부 파일이 빠지지 않았는지 살펴봅니다.
셋째, 본문을 소리 내어 읽고 어색한 문장을 고칩니다.

## 답장 기다리기

답이 늦으면 짧고 부드럽게 다시 물어봅니다.
급한 일이라면 메일 말고 다른 방법으로도 알립니다.
"""
BAD = ["나쁜 예는 긴 인사로 시작해서 용건이 맨 끝에 나오는 메일입니다.", "읽는 사람은 무엇을 해야 하는지 끝까지 읽어야 알 수 있습니다."]
GOOD = ["좋은 예는 첫 줄에 부탁할 일과 답이 필요한 때를 함께 적는 메일입니다.", "읽는 사람은 첫 줄만 보고도 무엇을 할지 바로 압니다."]

# ### 작은 제목 짝 + 머리말 한 줄 짝
EMAIL_SHAPES = """# 메일 문장 다듬기

자주 보이는 메일 문장을 고쳐 봅니다.

## 제목 줄 바꾸기

### 나쁜 예

제목 줄에 확인 부탁드립니다만 적어서 보냅니다.
읽는 사람은 무엇을 확인할지 메일을 열어 봐야 압니다.

### 좋은 예

제목 줄에 확인할 내용과 답이 필요한 때를 함께 적습니다.
읽는 사람은 제목만 보고도 해야 할 일을 압니다.

## 첨부 파일 알리기

**나쁜 예**

본문에 첨부 파일 이야기를 한마디도 쓰지 않습니다.
받는 사람은 파일이 붙은 줄 모르고 지나칩니다.

좋은 예:

본문 첫머리에 어떤 파일을 붙였는지 짧게 적습니다.
받는 사람은 파일을 놓치지 않고 바로 엽니다.

## 맺음말 쓰기

맺음말에는 고마운 마음을 짧게 담습니다.
이름과 연락할 방법을 마지막 줄에 함께 적어 둡니다.
"""

TAIL = "\n\n## 마무리\n\n마무리 섹션의 첫 문장은 충분히 깁니다.\n마무리 섹션의 둘째 문장도 충분히 깁니다.\n"


def _sources(tmp_path: Path, name: str, text: str) -> Path:
    doc = tmp_path / "docs" / name
    doc.parent.mkdir(parents=True, exist_ok=True)
    doc.write_text(text, encoding="utf-8")
    return write_sources([doc], tmp_path / f"src_{name}", root=tmp_path / "docs")


def _run(tmp_path: Path, src: Path, minutes: int, name: str = "o", **kw) -> dict:
    return run_outline(topic="메일", out_dir=tmp_path / name, sources_path=src, minutes=minutes, say=lambda _m: None, **kw)


def _texts(tmp_path: Path, md: str, minutes: int = 4, name: str = "doc.md") -> list[list[str]]:
    out, _ = heading_outline("메일", None, budget(minutes), load_sources(_sources(tmp_path, name, md)))
    return [[p.text for p in s.points] for s in out.sections]


def _codes(o: dict) -> list[str]:
    return [w["code"] for w in o["warnings"]]


def para(lead: str, n: int = 2) -> str:
    return "\n".join(f"{lead} 메일을 쓸 때 볼 문장 {'가나다라마'[k]}입니다." if k == 0 else f"이어지는 설명 문장 {'가나다라마'[k]}도 충분히 깁니다."
                     for k in range(n))  # fmt: skip


def section(*paras: str, title: str = "짝") -> str:
    return f"# 문서\n\n## {title}\n\n" + "\n\n".join(paras) + TAIL


# ---------------------------------------------------------------- ① 문단 첫머리 (시험 문서)


def test_split_pair_goes_in_whole_at_four_minutes(tmp_path):
    # 4분: 핵심 상한 9, 섹션 상한 3 -> 몫 3. 예전에는 나쁜 예 2문장만 들어가고 좋은 예가 빠졌다
    o = _run(tmp_path, _sources(tmp_path, "email_pairs.md", EMAIL_PAIRS), 4, follow_headings=True)
    assert [s["title"] for s in o["sections"]] == ["메일을 쓰기 전에", "첫 문장 정하기", "이렇게 바꿔 보자"]
    assert [p["text"] for p in o["sections"][2]["points"]] == BAD + GOOD
    assert sum(len(s["points"]) for s in o["sections"]) == 8
    assert _codes(o) == ["heading_dropped"] and "pair_dropped" not in (tmp_path / "o" / "outline.md").read_text(encoding="utf-8")


def test_split_pair_two_minutes_drops_from_the_back(tmp_path):
    o = _run(tmp_path, _sources(tmp_path, "email_pairs.md", EMAIL_PAIRS), 2, follow_headings=True)
    assert [s["title"] for s in o["sections"]] == ["메일을 쓰기 전에", "첫 문장 정하기"]
    assert _codes(o) == ["heading_dropped"]
    assert "'이렇게 바꿔 보자', '보내기 전 세 단계', '답장 기다리기'" in o["warnings"][0]["detail"]


# ---------------------------------------------------------------- ② ### 작은 제목, ③ 머리말 한 줄 (시험 문서)


def test_subheading_and_label_line_pairs(tmp_path):
    o = _run(tmp_path, _sources(tmp_path, "email_shapes.md", EMAIL_SHAPES), 4, follow_headings=True)
    secs = [(s["title"], [p["text"] for p in s["points"]]) for s in o["sections"]]
    assert secs == [
        ("제목 줄 바꾸기", ["제목 줄에 확인 부탁드립니다만 적어서 보냅니다.", "읽는 사람은 무엇을 확인할지 메일을 열어 봐야 압니다.",
                     "제목 줄에 확인할 내용과 답이 필요한 때를 함께 적습니다.", "읽는 사람은 제목만 보고도 해야 할 일을 압니다."]),
        ("첨부 파일 알리기", ["본문에 첨부 파일 이야기를 한마디도 쓰지 않습니다.", "받는 사람은 파일이 붙은 줄 모르고 지나칩니다.",
                      "본문 첫머리에 어떤 파일을 붙였는지 짧게 적습니다.", "받는 사람은 파일을 놓치지 않고 바로 엽니다."]),
    ]  # fmt: skip
    # 머리말 줄("나쁜 예", "좋은 예:")은 핵심 내용이 아니다. 짝 둘이 8개를 써서 맺음말은 상한(9)에 못 들어간다
    assert _codes(o) == ["heading_dropped"] and o["headings_dropped"] == ["맺음말 쓰기"]


def test_subheading_pair_two_minutes(tmp_path):
    # 2분: 핵심 상한 4. 첫 섹션 짝 4문장이 상한에 딱 맞아 섹션이 1개만 남는다 (섹션 수 경고 budget_sections 도 함께)
    o = _run(tmp_path, _sources(tmp_path, "email_shapes.md", EMAIL_SHAPES), 2, follow_headings=True)
    assert [(s["title"], len(s["points"])) for s in o["sections"]] == [("제목 줄 바꾸기", 4)]
    assert _codes(o) == ["budget_sections", "heading_dropped"] and o["headings_dropped"] == ["첨부 파일 알리기", "맺음말 쓰기"]


# ---------------------------------------------------------------- 판정 규칙


def _pair_cases():
    for fam, (a_side, b_side) in PAIR_WORDS.items():
        for a in a_side:
            yield fam, a, b_side[0]
        for b in b_side[1:]:
            yield fam, a_side[0], b


@pytest.mark.parametrize("fam,a,b", list(_pair_cases()))
@pytest.mark.parametrize("reverse", [False, True])
def test_every_pair_word_merges_both_orders(tmp_path, fam, a, b, reverse):
    first, second = (b, a) if reverse else (a, b)
    secs = _texts(tmp_path, section(para(first + ":"), para(second + ":")))
    assert len(secs[0]) == 4, (fam, first, second)


@pytest.mark.parametrize("first,second", [
    ("좋은 습관은", "나쁜 습관은"),  # 짝 표현이 아님
    ("전에", "후에"),  # 짧은 표현은 라벨 모양("전:")일 때만
    ("금지된 일은", "허용된 일은"),
    ("할 것이", "하지 말 것이"),  # 뒤 글자 규칙 밖
    ("나쁜 예:", "잘못된 예:"),  # 같은 쪽
    ("나쁜 예:", "할 것:"),  # 다른 묶음
])  # fmt: skip
def test_not_pairs_keep_old_share(tmp_path, first, second):
    assert len(_texts(tmp_path, section(para(first), para(second)))[0]) == 2  # 몫 3: 첫 문단 2개만 (예전과 같음)


def test_natural_lead_forms():
    assert pair_lead("나쁜 예는 긴 인사로 시작합니다.") == ("example", 0)
    assert pair_lead("좋은 예로 바꾸면 이렇습니다.") == ("example", 1)
    assert pair_lead("[금지] 혼자 처리하지 않습니다.") == ("forbid_allow", 0)
    assert pair_lead("후: 바로 묻습니다.") == ("before_after", 1)
    assert pair_lead("좋은 예절은 중요합니다.") is None and pair_lead("전체를 봅니다.") is None
    assert pair_label("### 좋은 예".lstrip("# ")) == ("example", 1) and pair_label("좋은 예절") is None
    assert pair_label("금지 사항") is None and pair_label("**좋은 예**") == ("example", 1) and pair_label("- 전:") == ("before_after", 0)


def test_intro_then_pair_fits_up_to_five(tmp_path):
    # 몫 3: 예전에는 머리 문단 1 + 나쁜 예 2 에서 멈췄다(짝 반쪽). 이제 1 + 짝 4 = 5 (섹션 상한) 통째로
    secs = _texts(tmp_path, section(para("메일 고치기 사례를 봅니다", 1), para("나쁜 예는"), para("좋은 예는")))
    assert len(secs[0]) == 5


def test_pair_then_normal_paragraph_stops(tmp_path):
    secs = _texts(tmp_path, section(para("나쁜 예는"), para("좋은 예는"), para("덧붙이는 문단은")))
    assert len(secs[0]) == 4


# ---------------------------------------------------------------- ② ### 작은 제목


def test_subheading_regions_with_two_paragraphs_each(tmp_path):
    md = section("### 나쁜 예\n\n" + para("가 문단", 1) + "\n\n" + para("나 문단", 1),
                 "### 좋은 예\n\n" + para("다 문단", 1) + "\n\n" + para("라 문단", 1))  # fmt: skip
    assert len(_texts(tmp_path, md)[0]) == 4


@pytest.mark.parametrize("a,b,merged", [("전", "후", True), ("바꾸기 전", "바꾼 뒤", True), ("좋은 습관", "나쁜 습관", False),
                                        ("전체 흐름", "나머지", False)])  # fmt: skip
def test_subheading_titles(tmp_path, a, b, merged):
    md = section(f"### {a}\n\n" + para("가 문단"), f"### {b}\n\n" + para("나 문단"))
    assert len(_texts(tmp_path, md)[0]) == (4 if merged else 2)


def test_deepest_heading_stage_decides(tmp_path):
    md = section("### 사례\n\n#### 하지 말 것\n\n" + para("가 문단"), "#### 할 것\n\n" + para("나 문단"))
    assert len(_texts(tmp_path, md)[0]) == 4


# ---------------------------------------------------------------- ③ 머리말 한 줄


@pytest.mark.parametrize("a,b", [("나쁜 예", "좋은 예"), ("**나쁜 예**", "**좋은 예**"), ("나쁜 예:", "좋은 예:"), ("[금지]", "[허용]"),
                                 ("- 바꾸기 전:", "- 바꾼 뒤:")])  # fmt: skip
def test_label_lines(tmp_path, a, b):
    secs = _texts(tmp_path, section(a, para("가 문단"), b, para("나 문단")))
    assert len(secs[0]) == 4
    assert not any(t.strip("*:[]- ") in ("나쁜 예", "좋은 예", "금지", "허용", "바꾸기 전", "바꾼 뒤") for t in secs[0])


def test_label_line_at_region_end_is_ignored(tmp_path):
    with_label = section(para("나쁜 예는"), "좋은 예", title="앞").replace(TAIL, "") + "\n\n## 뒤\n\n" + para("다음 섹션 문단") + TAIL
    without = section(para("나쁜 예는"), title="앞").replace(TAIL, "") + "\n\n## 뒤\n\n" + para("다음 섹션 문단") + TAIL
    assert _texts(tmp_path, with_label, name="a.md") == _texts(tmp_path, without, name="b.md")


def test_paragraph_own_lead_wins_over_label_line(tmp_path):
    # 머리말 "나쁜 예" 가 있어도 다음 문단이 "좋은 예는" 으로 시작하면 그 문단은 좋은 예 -> 앞 문단(나쁜 예)과 짝
    secs = _texts(tmp_path, section(para("나쁜 예는"), "나쁜 예", para("좋은 예는")))
    assert len(secs[0]) == 4


def test_label_line_without_pair_changes_nothing(tmp_path):
    # 짝 없이 머리말 줄만 있으면 예전 결과와 같다 (머리말 줄은 원래도 10자 미만이라 문장으로 세지 않았다)
    with_label = section("나쁜 예", para("가 문단"), para("일반 문단은"))
    without = section(para("가 문단"), para("일반 문단은"))
    assert _texts(tmp_path, with_label, name="a.md") == _texts(tmp_path, without, name="b.md")
    assert len(_texts(tmp_path, without, name="c.md")[0]) == 2


# ---------------------------------------------------------------- 통째로 못 넣으면 되돌리고 pair_dropped


def _pair_dropped(o: dict) -> list[str]:
    return [w["detail"] for w in o["warnings"] if w["code"] == "pair_dropped"]


def test_pair_over_five_falls_back(tmp_path):
    o = _run(tmp_path, _sources(tmp_path, "big.md", section(para("나쁜 예는", 3), para("좋은 예는", 3))), 4, follow_headings=True)
    assert len(o["sections"][0]["points"]) == 3  # 예전처럼 첫 문단만
    assert _pair_dropped(o) == ["분량 상한 때문에 짝 문단(나쁜 예/좋은 예 등)을 함께 넣지 못한 섹션: '짝'"]
    assert "⚠ pair_dropped" in (tmp_path / "o" / "outline.md").read_text(encoding="utf-8")


def test_first_section_pair_over_point_limit_falls_back(tmp_path):
    # 2분: 핵심 상한 4. 첫 섹션 짝 3 + 2 = 5 는 못 넣는다
    o = _run(tmp_path, _sources(tmp_path, "first.md", section(para("나쁜 예는", 3), para("좋은 예는", 2))), 2, follow_headings=True)
    assert len(o["sections"][0]["points"]) == 3 and _pair_dropped(o)


def test_subheading_pair_over_five_falls_back(tmp_path):
    md = section("### 나쁜 예\n\n" + para("가 문단", 3), "### 좋은 예\n\n" + para("나 문단", 3))
    o = _run(tmp_path, _sources(tmp_path, "sub.md", md), 4, follow_headings=True)
    assert len(o["sections"][0]["points"]) == 3 and len(_pair_dropped(o)) == 1


def test_pair_over_total_limit_falls_back(tmp_path):
    # 4분: 상한 9. 앞 두 섹션이 3 + 3 = 6 을 쓰면 짝 4 는 못 들어가고(10) 예전처럼 2 만 넣는다
    md = ("# 문서\n\n## 하나\n\n" + para("하나 섹션", 3) + "\n\n## 둘\n\n" + para("둘 섹션", 3) + "\n\n## 짝\n\n"
          + para("나쁜 예는") + "\n\n" + para("좋은 예는") + TAIL)  # fmt: skip
    o = _run(tmp_path, _sources(tmp_path, "total.md", md), 4, follow_headings=True)
    assert [len(s["points"]) for s in o["sections"]] == [3, 3, 2]
    assert _pair_dropped(o) == ["분량 상한 때문에 짝 문단(나쁜 예/좋은 예 등)을 함께 넣지 못한 섹션: '짝'"]


def test_pair_dropped_is_creation_time_only(tmp_path):
    # 남은 한계: 사람이 목차를 저장·승인하면 pair_dropped 는 다시 판정하지 않아 사라진다 (heading_dropped 는 이어받는다)
    from pipeline.outline_md import apply_md

    src = _sources(tmp_path, "big.md", section(para("나쁜 예는", 3), para("좋은 예는", 3)))
    o = _run(tmp_path, src, 4, follow_headings=True)
    assert "pair_dropped" in _codes(o)
    a = apply_md(tmp_path / "o" / "outline.md", sources_path=src, approve=True, by="확인")
    assert "pair_dropped" not in _codes(a)


# ---------------------------------------------------------------- 바이트 같음, 결정성, 웹 흐름


def test_deterministic(tmp_path):
    src = _sources(tmp_path, "email_shapes.md", EMAIL_SHAPES)
    for name in ("a", "b"):
        _run(tmp_path, src, 4, name, follow_headings=True)
    for f in ("outline.json", "outline.md"):
        assert (tmp_path / "a" / f).read_bytes() == (tmp_path / "b" / f).read_bytes()


def test_default_mock_never_looks_at_pairs(tmp_path, monkeypatch):
    import pipeline.outline as outline

    def boom(*a, **k):
        raise AssertionError("follow_headings=False 인데 짝 판정을 불렀다")

    monkeypatch.setattr(outline, "_heading_outline", boom)
    monkeypatch.setattr(outline, "_heading_groups_with_items", boom)
    o = _run(tmp_path, _sources(tmp_path, "email_pairs.md", EMAIL_PAIRS), 4)
    assert o["llm"]["mode"] == "mock" and "pair_dropped" not in _codes(o)


def test_web_doc_flow_keeps_pair(tmp_path):
    from fastapi.testclient import TestClient
    from test_api_doc import make, review_job

    doc = tmp_path / "email_pairs.md"
    doc.write_text(EMAIL_PAIRS, encoding="utf-8")
    app, _, _ = make(tmp_path)
    with TestClient(app) as c:
        job_id, body = review_job(c, files=(doc,), minutes="4")
        assert body["state"] == "review", body
        outline = c.get(f"/api/jobs/{job_id}/outline").json()
    assert [p["text"] for p in outline["sections"][2]["points"]] == BAD + GOOD

"""marks 자동 보정(snap_mark): 줄여 적은 밑줄 핵심어를 문장 안의 연속 구간으로. 보수적으로, 못 찾으면 None."""

import pytest

from media import text_budget as tb
from media.explainer import check_explainer, describe_warning
from pipeline.outline_to_scenes import check_scene

S1 = "30일 뒤 자동으로 삭제되니 미리 옮겨 두세요"


def test_snap_skips_middle_word():
    assert tb.snap_mark(S1, "자동 삭제") == "자동으로 삭제"
    # "30일 뒤 자동으로 삭제" 는 13자라 12자 계약을 넘는다: 보정하지 않고 버린다
    assert tb.snap_mark(S1, "30일 뒤 자동 삭제") is None


def test_snap_skips_josa():
    assert tb.snap_mark("비밀번호를 공유하지 마세요", "비밀번호 공유") == "비밀번호를 공유"


def test_snap_unrelated_is_none():
    assert tb.snap_mark("90일마다 바꿔요", "90일 변경") is None
    assert tb.snap_mark(S1, "전혀 다른 말") is None


@pytest.mark.parametrize("text,mark", [
    (S1, "삭제"),                                  # 이미 그대로 있다 (valid_mark 가 처리)
    (S1, "삭제됨"),                                # 한 낱말
    (S1, ""), (S1, None), (S1, 3),                 # 문자열 아님·빈 값
    ("가나 다라마바사 아자", "가나 아자"),            # 빈틈이 4자 초과
    ("가나다 라마. 바사아", "가나다 바사아"),         # 문장부호를 건너감
    ("삭제는 자동으로", "자동 삭제"),                 # 순서가 뒤바뀜
    ("가나다라마바 사아자차카타", "가나다라마바 사아자차카타"),  # 12자 초과
    ("가나 다 라마", "가나 다"),                     # 한 글자 낱말
    ("자동으로 매우 천천히 삭제", "자동 삭제"),       # 빈틈 "으로 매우 천천히 " 4자 초과
])
def test_snap_conservative_none(text, mark):
    assert tb.snap_mark(text, mark) is None


def test_snap_picks_shortest_leftmost():
    assert tb.snap_mark("자동 x 삭제 그리고 자동으로 삭제", "자동 삭제") == "자동 x 삭제"
    assert tb.snap_mark("자동 삭제 자동 삭제", "자동삭제 x") is None


def test_snap_result_always_valid_mark():
    for text, mark in [(S1, "자동 삭제"), ("비밀번호를 공유하지 마세요", "비밀번호 공유"), ("모래톡으로 전송하지 마세요", "모래톡 전송")]:
        out = tb.snap_mark(text, mark)
        assert out is not None and tb.valid_mark(text, out) == out and len(out) <= 12 and out in text


def test_snap_not_in_shared_expectations():
    assert "snapMark" not in tb.BY_TS_NAME and tb.snap_mark not in tb.BY_TS_NAME.values()


def _callout(bullets, marks, **kw):
    return {"title": "삭제 안내", "bullets": bullets, "badge": "주의", "tone": "warn", "marks": marks, **kw}


def test_check_explainer_snaps_and_warns():
    res = check_explainer("explain_callout", _callout([S1], ["자동 삭제"]), snap_marks=True)
    assert res.error is None and res.fields["marks"] == ["자동으로 삭제"]
    assert res.warnings == [{"code": "mark_snapped", "field": "marks", "index": 0, "from": "자동 삭제", "to": "자동으로 삭제"}]
    assert describe_warning(res.warnings[0]).startswith("mark_snapped: marks[0]")


def test_check_explainer_drops_when_not_found_even_with_snap():
    res = check_explainer("explain_callout", _callout(["90일마다 바꿔요"], ["90일 변경"]), snap_marks=True)
    assert res.fields["marks"] == [None]
    assert res.warnings == [{"code": "mark_dropped", "field": "marks", "index": 0}]


def test_check_explainer_default_does_not_snap():
    res = check_explainer("explain_callout", _callout([S1], ["자동 삭제"]))
    assert res.fields["marks"] == [None]
    assert res.warnings == [{"code": "mark_dropped", "field": "marks", "index": 0}]


def test_check_explainer_literal_mark_untouched_no_warning():
    res = check_explainer("explain_lines", {"title": "t", "bullets": [S1], "marks": ["자동으로 삭제"]}, snap_marks=True)
    assert res.fields["marks"] == ["자동으로 삭제"] and res.warnings == []


def test_check_scene_snaps_llm_marks():
    raw = {"role": "body", "template": "explain_callout", "title": "삭제 안내", "bullets": ["30일 뒤 자동으로 삭제되니"],
           "badge": "주의", "tone": "warn", "marks": ["자동 삭제"]}
    chk = check_scene(raw, "30일 뒤 자동으로 삭제되니 미리 옮겨 두세요")
    assert chk.violations == []
    assert chk.scene["marks"] == ["자동으로 삭제"]
    assert [w["code"] for w in chk.warnings if w["code"].startswith("mark_")] == ["mark_snapped"]

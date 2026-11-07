"""marks 12자 초과 보정(trim_mark): 문장 안에 그대로 있는 긴 밑줄 핵심어를 12자 이내 낱말 경계까지 자른다."""

from media import text_budget as tb
from media.explainer import check_explainer

S13 = "30일 뒤 자동으로 삭제되니 미리 옮겨 두세요"
S14 = "의심되면 직접 출처를 찾아 확인한다"


def test_trim_13_and_14():
    assert tb.trim_mark(S13, "30일 뒤 자동으로 삭제") == "30일 뒤 자동으로"
    assert tb.trim_mark(S14, "직접 출처를 찾아 확인한다") == "직접 출처를 찾아"


def test_trim_none_cases():
    assert tb.trim_mark("가나다라마바사아자차카타하", "가나다라마바사아자차카타하") is None  # 낱말 경계 없음
    assert tb.trim_mark(S13, "삭제") is None  # 12자 이하
    assert tb.trim_mark(S13, "전혀 다른 말이 아주 길게 이어진다") is None  # 문장에 없음
    assert tb.trim_mark(S13, None) is None and tb.trim_mark(S13, 5) is None
    assert tb.trim_mark("가 나다라마바사아자차카타", "가 나다라마바사아자차카타") is None  # 1자 결과


def test_trim_strips_trailing_punct():
    out = tb.trim_mark("가나다, 라마바사아자차카", "가나다, 라마바사아자차카")
    assert out == "가나다"


def test_trim_result_valid_mark():
    for t, m in [(S13, "30일 뒤 자동으로 삭제"), (S14, "직접 출처를 찾아 확인한다")]:
        out = tb.trim_mark(t, m)
        assert out is not None and tb.valid_mark(t, out) == out and len(out) <= 12 and out in t and t.find(out) == t.find(m)


def _callout(bullets, marks):
    return {"title": "삭제 안내", "bullets": bullets, "badge": "주의", "tone": "warn", "marks": marks}


def test_check_snap_on_trims_and_warns():
    res = check_explainer("explain_callout", _callout([S13], ["30일 뒤 자동으로 삭제"]), snap_marks=True)
    assert res.fields["marks"] == ["30일 뒤 자동으로"]
    assert res.warnings == [{"code": "mark_snapped", "field": "marks", "index": 0, "from": "30일 뒤 자동으로 삭제", "to": "30일 뒤 자동으로"}]


def test_check_snap_off_keeps_old_behavior():
    res = check_explainer("explain_callout", _callout([S13], ["30일 뒤 자동으로 삭제"]))
    assert res.fields["marks"] == [None]
    assert res.warnings == [{"code": "mark_dropped", "field": "marks", "index": 0}]

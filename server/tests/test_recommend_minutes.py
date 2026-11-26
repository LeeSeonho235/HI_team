"""추천 분량: 웹 목차 규칙으로 2~10분을 모두 만들어 보고, 글자 수로 어림한 필요한 핵심 내용 수를 처음 담는 가장 짧은 분량."""

import json
import math

import pytest
from pathlib import Path

from fastapi.testclient import TestClient
from test_api_doc import MD, make, no_network  # noqa: F401  (no_network: 자동 적용 fixture)

from api.doc_flow import length_hint
from pipeline.length_fit import estimate_outline_seconds, cap_seconds, max_points_at, recommend_for_points, recommended_minutes
from pipeline.outline import MAX_MINUTES, MIN_MINUTES, load_sources
from pipeline.recommend_minutes import estimated_points, needed_points, points_at, recommend


def sources_of(tmp_path, chunks, name="a.md"):
    data = {"version": 1, "sources": [{"file": name, "chunks": [
        {"id": f"c{i}", "loc": {"line": i + 1}, "heading": h, "text": t} for i, (h, t) in enumerate(chunks)]}]}  # fmt: skip
    p = tmp_path / "sources.json"
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return load_sources(p)


def sentences(k, word="보안"):
    return " ".join(f"{word} 수칙 {i}번째 내용은 이렇게 지켜야 합니다." for i in range(k))


def test_short_material_gets_the_shortest_length(tmp_path):
    src = sources_of(tmp_path, [(None, sentences(2))], name="a.txt")
    rec = recommend(src)
    assert rec["minutes"] == 2 and not rec["over"]


def test_plain_text_is_measured_by_characters_not_sentences(tmp_path):
    """제목 없는 자료는 문장 수가 아니라 글자 수로: 180자당 핵심 내용 1개. 짧은 문장이 많아도 10분이 나오지 않는다."""
    text = sentences(45)  # 약 1,200자, 문장 45개 (예전에는 문장마다 핵심 내용 후보라 10분·over)
    src = sources_of(tmp_path, [(None, text)], name="a.txt")
    assert needed_points(src) == math.ceil(len(text) / 180)
    rec = recommend(src)
    assert not rec["over"] and rec["minutes"] < MAX_MINUTES
    assert recommended_minutes(needed_points(src)) == rec["minutes"]  # 목차 화면과 같은 계산
    assert estimate_outline_seconds(needed_points(src)) <= cap_seconds(rec["minutes"])
    assert estimate_outline_seconds(needed_points(src)) > cap_seconds(rec["minutes"] - 1)  # 1분 짧으면 한도를 넘는다
    assert rec["points"] == needed_points(src)  # 화면 숫자는 어림한 개수 그대로


def test_long_material_is_marked_over(tmp_path):
    src = sources_of(tmp_path, [(None, sentences(200))], name="a.txt")  # 약 5천 자: 10분 한도(개수)보다 많다
    rec = recommend(src)
    assert rec["minutes"] == MAX_MINUTES and rec["over"]


def test_markdown_headings_need_at_least_one_point_per_section(tmp_path):
    """제목 있는 짧은 자료: 섹션(3개)마다 하나씩은 담는 가장 짧은 분량. 섹션 안 문장 수만큼 길어지지 않는다."""
    chunks = [(f"제목 > {k}장", sentences(3, word=f"{k}장")) for k in range(1, 4)]
    src = sources_of(tmp_path, chunks)
    assert needed_points(src) == 3
    rec = recommend(src)
    assert rec == {"minutes": 2, "points": 3, "over": False}  # 섹션 3개 = 어림 3개 (2분 한도 3개)


def test_markdown_short_sentences_do_not_stretch_the_length(tmp_path):
    """같은 글에 제목만 붙여도 문장 수로 늘지 않는다 (예전: 짧은 문장 11개씩 3섹션 497자가 7분)."""
    chunks = [(f"제목 > {k}장", sentences(11, word=f"{k}장")) for k in range(1, 4)]
    src = sources_of(tmp_path, chunks)
    assert points_at(src, MAX_MINUTES) > needed_points(src)  # 개수만 세면 더 긴 분량이 나왔을 자료
    rec = recommend(src)
    assert not rec["over"] and rec["minutes"] < 7


def test_markdown_all_used_is_not_over(tmp_path):
    """10분에서 목차가 더 늘지 않으면(자료를 다 썼으면) 글자 어림이 커도 over 가 아니다."""
    long = "가" * 3000 + "는 긴 한 문장이다."  # 한 섹션 한 문장: 글자 어림은 17개지만 목차에는 1개뿐
    src = sources_of(tmp_path, [("제목 > 1장", long), ("제목 > 2장", sentences(1))])
    rec = recommend(src)
    assert not rec["over"] and rec["points"] == estimated_points(src) == points_at(src, MAX_MINUTES)


# ---------------------------------------------------------------- 두 화면이 같은 계산 (업로드 추천 = 목차 확인 추천)


def _outline(minutes, n):
    return {"minutes": minutes, "sections": [{"points": [{"text": "가"}] * n}]}


@pytest.mark.parametrize("n", range(1, 24))
def test_upload_and_outline_screens_agree_when_counts_match(n):
    rec = recommend_for_points(n)
    for chosen in range(MIN_MINUTES, MAX_MINUTES + 1):
        hint = length_hint(_outline(chosen, n), estimated=n).get("length_hint")
        if chosen >= rec["minutes"] or rec["over"] and chosen == MAX_MINUTES:
            assert hint is None  # 추천 분량 이상을 골랐으면 경고 없음 (업로드 추천을 따른 경우 항상 여기)
        else:
            assert hint["recommended_minutes"] == (None if rec["over"] else rec["minutes"])
            assert hint["points"] == n and hint["estimated_points"] == n


def test_followed_upload_recommendation_never_warns_in_outline(tmp_path):
    for k in (1, 3, 8, 14, 30, 60):
        src = sources_of(tmp_path, [(None, sentences(k))], name="a.txt")
        rec = recommend(src)
        assert length_hint(_outline(rec["minutes"], rec["points"]), estimated=rec["points"]) == {} or rec["over"]


@pytest.mark.parametrize("minutes", range(MIN_MINUTES, MAX_MINUTES + 1))
def test_boundary_at_each_minute(minutes):
    top = max_points_at(minutes)
    assert recommended_minutes(top) <= minutes and recommend_for_points(top)["minutes"] <= minutes
    assert recommended_minutes(top + 1) is None or recommended_minutes(top + 1) > minutes
    assert length_hint(_outline(minutes, top)) == {}
    hint = length_hint(_outline(minutes, top + 1))["length_hint"]
    assert hint["recommended_minutes"] in (None, *range(minutes + 1, MAX_MINUTES + 1))


def test_boundary_values_are_pinned():
    assert [max_points_at(m) for m in (2, 3, 4, 5, 10)] == [3, 5, 8, 11, 24]
    assert recommend_for_points(3) == {"minutes": 2, "points": 3, "over": False}
    assert recommend_for_points(4)["minutes"] == 3
    assert recommend_for_points(24) == {"minutes": 10, "points": 24, "over": False}
    assert recommend_for_points(25) == {"minutes": 10, "points": 24, "over": True}


def test_outline_with_more_items_than_estimated_shows_the_difference():
    hint = length_hint(_outline(3, 7), estimated=5)["length_hint"]  # 업로드 때 5개(3분), Claude 가 7개
    assert hint["points"] == 7 and hint["estimated_points"] == 5 and hint["recommended_minutes"] == 4


def test_estimated_points_matches_upload_recommendation(tmp_path):
    src = sources_of(tmp_path, [(None, sentences(45))], name="a.txt")
    assert recommend(src)["points"] == estimated_points(src)


# ---------------------------------------------------------------- API


def post(client, files):
    parts = [("files", (Path(f).name, Path(f).read_bytes(), "application/octet-stream")) for f in files]
    return client.post("/api/doc-recommend", files=parts)


def test_api_recommends_without_creating_a_job(tmp_path):
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        r = post(c, [MD])
        assert r.status_code == 200, r.text
        body = r.json()
        assert set(body) == {"minutes", "points", "over"} and 2 <= body["minutes"] <= MAX_MINUTES
        assert c.get("/api/jobs").json()["jobs"] == [] and manager.store.all_ids() == []


def test_api_rejects_like_doc_jobs(tmp_path):
    app, _, _ = make(tmp_path)
    bad = tmp_path / "x.pptx"
    bad.write_bytes(b"PK")
    with TestClient(app) as c:
        assert post(c, [bad]).json()["error"] == "pptx_in_doc"
        assert c.post("/api/doc-recommend", data={"minutes": "4"}, files=[("files", ("a.md", b"# a", "text/plain"))]).json()["error"] == "unsupported_param"
        assert c.post("/api/doc-recommend?x=1", files=[("files", ("a.md", b"# a", "text/plain"))]).json()["error"] == "unsupported_param"


def test_api_empty_text_says_why(tmp_path):
    app, _, _ = make(tmp_path)
    with TestClient(app) as c:
        r = c.post("/api/doc-recommend", files=[("files", ("a.txt", b"   \n", "text/plain"))])
        assert r.status_code == 200 and r.json() == {"minutes": None, "reason": "sources_empty"}


def test_api_has_its_own_rate_limit(tmp_path):
    """추천은 업로드 한도의 4배까지 따로 센다: 추천을 여러 번 불러도 만들기(doc-jobs)는 막히지 않는다."""
    now = [0.0]
    app, _, _ = make(tmp_path, clock=lambda: now[0], upload_rate_per_min=1)
    with TestClient(app) as c:
        codes = [post(c, [MD]).status_code for _ in range(5)]
        assert codes[:4] == [200] * 4 and post(c, [MD]).json()["error"] == "rate_limited"


def test_api_other_field_without_files_is_rejected(tmp_path):
    app, _, _ = make(tmp_path)
    with TestClient(app) as c:
        r = c.post("/api/doc-recommend", files=[("other", ("a.md", b"# a", "text/plain"))])
        assert r.json()["error"] == "unsupported_param"


# ---- md 와 PDF 의 글자 수 셈 맞추기 (같은 내용이면 같은 추천)

SAMPLES = Path(__file__).resolve().parents[2] / "samples" / "sources"


def pdf_sources_of(tmp_path, chunks):
    data = {"version": 1, "sources": [{"file": "a.pdf", "chunks": [
        {"id": f"p{i}", "loc": {"page": i + 1}, "heading": h, "text": t} for i, (h, t) in enumerate(chunks)]}]}  # fmt: skip
    p = tmp_path / "sources.json"
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return load_sources(p)


def test_pdf_spacing_and_numbered_heading_lines_are_not_counted(tmp_path):
    from pipeline.recommend_minutes import counted_chars

    md = sources_of(tmp_path, [("2.1 비밀번호 만들기", "비밀번호는 12자 이상 (영문 포함)으로 만든다. '모래톡'으로 보내지 않는다.")])
    pdf = pdf_sources_of(tmp_path, [("2. 계정과 비밀번호", "2. 계정과 비밀번호\n2.1 비밀번호 만들기\n비밀번호는 12 자 이상 ( 영문 포함 ) 으로 만든다 . ' 모래톡 ' 으로 보내지 않는다 .")])
    (m,), (p,) = md.chunks.values(), pdf.chunks.values()
    assert counted_chars(p) == counted_chars(m) == len(m.text)


def test_pdf_short_lines_without_numbers_still_count(tmp_path):
    """번호 없는 짧은 줄(표 칸·그림 글자)과 번호로 시작하는 문장은 제목이 아니므로 센다."""
    from pipeline.recommend_minutes import counted_chars

    text = "필수\n코드 작성\n1. 회사 자료는 사내 메일로만 보낸다."
    (c,) = pdf_sources_of(tmp_path, [(None, text)]).chunks.values()
    assert counted_chars(c) == len(text)


@pytest.mark.skipif(not (SAMPLES / "security_rules.pdf").exists(), reason="샘플 없음")
def test_same_document_as_md_and_pdf_gets_the_same_recommendation(tmp_path):
    import shutil

    from pipeline.sources import write_sources

    if shutil.which("pdftotext") is None:
        pytest.skip("pdftotext 없음")
    recs = []
    for name in ("security_rules.md", "security_rules.pdf"):
        d = tmp_path / name.split(".")[1]
        d.mkdir()
        shutil.copy(SAMPLES / name, d / name)
        recs.append(recommend(load_sources(write_sources([d / name], d / "src", root=d))))
    assert recs[0]["minutes"] == recs[1]["minutes"]

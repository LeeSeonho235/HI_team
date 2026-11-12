"""추천 분량: 웹 목차 규칙으로 2~10분을 모두 만들어 보고, 글자 수로 어림한 필요한 핵심 내용 수를 처음 담는 가장 짧은 분량."""

import json
import math
from pathlib import Path

from fastapi.testclient import TestClient
from test_api_doc import MD, make, no_network  # noqa: F401  (no_network: 자동 적용 fixture)

from pipeline.outline import MAX_MINUTES, budget, load_sources
from pipeline.recommend_minutes import needed_points, points_at, recommend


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
    assert budget(rec["minutes"]).points >= needed_points(src) > budget(rec["minutes"] - 1).points  # 1분 짧으면 덜 담긴다
    assert rec["points"] == points_at(src, rec["minutes"])  # 화면 숫자는 그 분량 목차의 실제 개수


def test_long_material_is_marked_over(tmp_path):
    src = sources_of(tmp_path, [(None, sentences(200))], name="a.txt")  # 약 5천 자: 10분 칸(22개 x 180자)보다 많다
    rec = recommend(src)
    assert rec["minutes"] == MAX_MINUTES and rec["over"]


def test_markdown_headings_need_at_least_one_point_per_section(tmp_path):
    """제목 있는 짧은 자료: 섹션(3개)마다 하나씩은 담는 가장 짧은 분량. 섹션 안 문장 수만큼 길어지지 않는다."""
    chunks = [(f"제목 > {k}장", sentences(3, word=f"{k}장")) for k in range(1, 4)]
    src = sources_of(tmp_path, chunks)
    assert needed_points(src) == 3
    rec = recommend(src)
    assert rec == {"minutes": 2, "points": points_at(src, 2), "over": False}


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
    assert not rec["over"] and rec["points"] == points_at(src, rec["minutes"])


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

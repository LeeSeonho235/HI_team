"""추천 분량: 웹 목차 규칙으로 2~10분을 모두 만들어 보고 핵심 내용이 더 늘지 않는 가장 짧은 분량."""

import json
from pathlib import Path

from fastapi.testclient import TestClient
from test_api_doc import MD, make, no_network  # noqa: F401  (no_network: 자동 적용 fixture)

from pipeline.outline import MAX_MINUTES, load_sources
from pipeline.recommend_minutes import points_at, recommend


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
    assert recommend(src) == {"minutes": 2, "points": 2, "over": False}


def test_recommendation_is_the_first_length_that_holds_everything(tmp_path):
    src = sources_of(tmp_path, [(None, sentences(15))], name="a.txt")
    rec = recommend(src)
    assert rec["points"] == 15 and not rec["over"]
    assert points_at(src, rec["minutes"] - 1) < 15  # 1분 짧으면 덜 담긴다


def test_long_material_is_marked_over(tmp_path):
    src = sources_of(tmp_path, [(None, sentences(80))], name="a.txt")
    rec = recommend(src)
    assert rec["minutes"] == MAX_MINUTES and rec["over"]


def test_markdown_headings_use_the_web_outline_rule(tmp_path):
    chunks = [(f"제목 > {k}장", sentences(3, word=f"{k}장")) for k in range(1, 4)]
    src = sources_of(tmp_path, chunks)
    rec = recommend(src)
    assert not rec["over"] and rec["points"] == points_at(src, MAX_MINUTES)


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

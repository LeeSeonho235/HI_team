"""웹 흐름 B 목차 편집용 읽기 (GET /api/jobs/{id}/outline/edit): TestClient + 가짜 렌더러만. 실제 API·실제 렌더 호출 없음."""

import json

import pytest
from fastapi.testclient import TestClient
from test_api import GOOD, wait_state
from test_api_doc import MD, make, no_network, review_job  # noqa: F401 (no_network 은 autouse fixture)

from api.outline_edit import EDITS_NAME, ORIG_NAME, point_marks
from pipeline.outline import content_sha256

pytestmark = pytest.mark.skipif(not MD.exists() or not GOOD.exists(), reason="samples/ missing")


def _outline(*sections: list[str]) -> dict:
    return {"topic": "t", "title": "제목", "objectives": ["목표"], "sections": [
        {"id": f"S{si}", "title": f"섹션{si}", "points": [{"id": f"S{si}.P{pi}", "text": t, "sources": []} for pi, t in enumerate(sec, 1)]}
        for si, sec in enumerate(sections, 1)]}  # fmt: skip


def _edits(outline: dict, froms: dict) -> dict:
    return {"version": 1, "content_sha256": content_sha256(outline), "points": {k: {"from": v} for k, v in froms.items()}}


def _without_edit_keys(view: dict) -> dict:
    view = {k: v for k, v in view.items() if k != "editable"}
    view["sections"] = [{"title": s["title"], "points": [{k: v for k, v in p.items() if k not in ("id", "mark")} for p in s["points"]]}
                        for s in view["sections"]]  # fmt: skip
    return view


# ---------------------------------------------------------------- 표시 계산


def test_marks_all_kept_without_edit_record():
    o = _outline(["가", "나"], ["다"])
    assert point_marks(o, None, None) == {"S1.P1": "kept", "S1.P2": "kept", "S2.P1": "kept"}


def test_marks_kept_moved_edited_added():
    orig = _outline(["가", "나"], ["다"])
    now = _outline(["다", "나 고침"], ["새 항목"])  # 다: S2.P1 에서 옮김, 나: 글을 고침, 새 항목: 추가
    edits = _edits(now, {"S1.P1": "S2.P1", "S1.P2": "S1.P2", "S2.P1": None})
    assert point_marks(now, orig, edits) == {"S1.P1": "kept", "S1.P2": "edited", "S2.P1": "added"}


def test_marks_unknown_from_is_added():
    orig = _outline(["가"])
    now = _outline(["가"])
    assert point_marks(now, orig, _edits(now, {"S1.P1": "S9.P9"})) == {"S1.P1": "added"}


@pytest.mark.parametrize("change", ["content", "ids", "no_orig"])
def test_marks_unknown_when_record_does_not_match(change):
    orig = _outline(["가", "나"])
    now = _outline(["가", "나"])
    edits = _edits(now, {"S1.P1": "S1.P1", "S1.P2": "S1.P2"})
    if change == "content":  # 기록 뒤에 목차가 바뀜 (예: CLI 로 outline.md 를 고침)
        now["sections"][0]["points"][0]["text"] = "바뀜"
    elif change == "ids":
        del edits["points"]["S1.P2"]
    else:
        orig = None
    assert point_marks(now, orig, edits) == {"S1.P1": None, "S1.P2": None}


# ---------------------------------------------------------------- API


def test_edit_view_adds_ids_and_marks_and_keeps_outline_response(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        job_id, _ = review_job(c)
        folder = settings.resolved_jobs_dir() / job_id / "outline"
        before = {p.name: p.read_bytes() for p in folder.iterdir()}

        plain = c.get(f"/api/jobs/{job_id}/outline").json()
        assert all(set(p) == {"text", "sources"} for s in plain["sections"] for p in s["points"])  # 기존 응답은 그대로
        assert all(set(s) == {"title", "points"} for s in plain["sections"])

        r = c.get(f"/api/jobs/{job_id}/outline/edit")
        assert r.status_code == 200, r.text
        view = r.json()
        assert view["editable"] is True
        assert _without_edit_keys(view) == plain  # 기존 응답 + id·mark·editable 만 더함
        outline = json.loads((folder / "outline.json").read_text(encoding="utf-8"))
        assert [s["id"] for s in view["sections"]] == [s["id"] for s in outline["sections"]]
        assert [p["id"] for s in view["sections"] for p in s["points"]] == [p["id"] for s in outline["sections"] for p in s["points"]]
        assert all(p["mark"] == "kept" for s in view["sections"] for p in s["points"])

        assert {p.name: p.read_bytes() for p in folder.iterdir()} == before  # 읽기만 한다 (편집 기록 파일도 만들지 않음)
        assert not (folder / ORIG_NAME).exists() and not (folder / EDITS_NAME).exists()
        assert manager.wait_idle()


def test_edit_view_shows_recorded_marks(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job_id, _ = review_job(c)
        folder = settings.resolved_jobs_dir() / job_id / "outline"
        outline = json.loads((folder / "outline.json").read_text(encoding="utf-8"))
        orig = json.loads(json.dumps(outline))
        first = outline["sections"][0]["points"]
        assert len(first) >= 2
        first[0]["text"] += " (고침)"
        ids = [p["id"] for s in outline["sections"] for p in s["points"]]
        froms = {pid: pid for pid in ids} | {first[-1]["id"]: None}
        (folder / ORIG_NAME).write_text(json.dumps(orig, ensure_ascii=False), encoding="utf-8")
        (folder / "outline.json").write_text(json.dumps(outline, ensure_ascii=False), encoding="utf-8")
        (folder / EDITS_NAME).write_text(json.dumps(_edits(outline, froms)), encoding="utf-8")

        view = c.get(f"/api/jobs/{job_id}/outline/edit").json()
        marks = {p["id"]: p["mark"] for s in view["sections"] for p in s["points"]}
        assert marks[first[0]["id"]] == "edited" and marks[first[-1]["id"]] == "added"
        assert [m for pid, m in marks.items() if pid not in (first[0]["id"], first[-1]["id"])] == ["kept"] * (len(ids) - 2)


def test_edit_view_not_editable_after_approve(tmp_path):
    app, manager, _ = make(tmp_path)
    with TestClient(app) as c:
        job_id, _ = review_job(c)
        assert c.post(f"/api/jobs/{job_id}/approve").status_code == 202
        assert wait_state(c, job_id, {"done", "failed"})["state"] == "done"
        view = c.get(f"/api/jobs/{job_id}/outline/edit").json()
        assert view["editable"] is False and view["approved"] is True
        assert manager.wait_idle()


def test_edit_view_rejects_deck_jobs_and_unknown_ids(tmp_path):
    app, _, _ = make(tmp_path)
    with TestClient(app) as c:
        r = c.post("/api/jobs", files={"file": ("deck.pptx", GOOD.read_bytes(), "application/octet-stream")})
        deck_id = r.json()["job_id"]
        r = c.get(f"/api/jobs/{deck_id}/outline/edit")
        assert r.status_code == 404 and r.json()["error"] == "outline_not_found"
        assert c.get(f"/api/jobs/{'0' * 32}/outline/edit").status_code == 404

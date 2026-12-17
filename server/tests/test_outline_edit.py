"""웹 흐름 B 목차 편집: 편집용 읽기 (GET /api/jobs/{id}/outline/edit)와 저장(save_edit). TestClient + 가짜 렌더러만. 실제 API·실제 렌더 호출 없음."""

import json
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_api import GOOD, KEY, FakeRender, strings, wait_state
from test_api_doc import MD, make, no_network, review_job  # noqa: F401 (no_network 은 autouse fixture)

from api.outline_edit import EDITS_NAME, ORIG_NAME, edit_view, point_marks, save_edit
from api.main import OUTLINE_EDIT_MAX_BYTES
from api.uploads import ERROR_MESSAGES, STATUS_CODES, ApiError
from pipeline.outline import POINT_MAX_CHARS, content_of, content_sha256, load_sources, run_outline
from pipeline.outline_md import load_approved_outline

pytestmark = pytest.mark.skipif(not MD.exists() or not GOOD.exists(), reason="samples/ missing")


def _outline(*sections: list[str]) -> dict:
    return {"topic": "t", "title": "제목", "objectives": ["목표"], "sections": [
        {"id": f"S{si}", "title": f"섹션{si}", "points": [{"id": f"S{si}.P{pi}", "text": t, "sources": []} for pi, t in enumerate(sec, 1)]}
        for si, sec in enumerate(sections, 1)]}  # fmt: skip


def _edits(outline: dict, froms: dict) -> dict:
    return {"version": 1, "content_sha256": content_sha256(outline), "points": {k: {"from": v} for k, v in froms.items()}}


def _without_edit_keys(view: dict) -> dict:
    view = {k: v for k, v in view.items() if k not in ("editable", "base_sha256", "unused_sources")}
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
        first[-1]["sources"] = []  # 직접 추가한 항목은 출처가 없다 (출처가 있으면 자료에서 고른 것)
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


# ---------------------------------------------------------------- 저장


def _job(c, settings) -> Path:
    job_id, _ = review_job(c)
    return settings.resolved_jobs_dir() / job_id


def _body(view: dict) -> dict:
    """편집 화면이 받은 목차 그대로 보낼 내용."""
    return {"title": view["title"], "objectives": list(view["objectives"]),
            "sections": [{"title": s["title"], "points": [{"text": p["text"], "from": p["id"]} for p in s["points"]]}
                         for s in view["sections"]]}  # fmt: skip


def _read(folder, name="outline.json") -> dict:
    return json.loads((folder / name).read_text(encoding="utf-8"))


def _snapshot(folder) -> dict:
    return {p.name: p.read_bytes() for p in folder.iterdir()}


def _marks(view: dict) -> list:
    return [p["mark"] for s in view["sections"] for p in s["points"]]


def test_save_unchanged_keeps_content_and_marks_kept(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        folder = job / "outline"
        before = _read(folder)
        view = save_edit(job, _body(c.get(f"/api/jobs/{job.name}/outline/edit").json()))
        after = _read(folder)
        assert content_of(after) == content_of(before) and after["warnings"] == before["warnings"]
        assert after["review"]["status"] == "draft" and after["llm"] == before["llm"]
        assert set(_marks(view)) == {"kept"} and view["editable"] is True
        assert _read(folder, ORIG_NAME) == before
        assert c.get(f"/api/jobs/{job.name}").json()["state"] == "review"  # 저장만, 승인은 아님


def test_save_edit_add_delete_move_keeps_sources_of_edited(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        folder = job / "outline"
        before = _read(folder)
        body = _body(c.get(f"/api/jobs/{job.name}/outline/edit").json())
        s1, s2 = body["sections"][0]["points"], body["sections"][1]["points"]
        edited_from, moved, deleted = s1[0]["from"], s2[0], s1.pop()  # 첫 항목 고침, 마지막 항목 삭제
        s1[0]["text"] = s1[0]["text"][:50] + " 고침"  # 고친 글이 60자 상한 안에 들어가게
        s1.insert(1, moved)  # 섹션 2 첫 항목을 섹션 1 로 옮김
        s2.remove(moved)
        s2.append({"text": "새로 넣은 핵심 내용입니다.", "from": None})
        if not s2[:-1]:
            s2.insert(0, {"text": "하나 더", "from": None})
        body["title"], body["objectives"] = "고친 강의 제목", [*body["objectives"], "새 학습 목표"]
        view = save_edit(job, body)

        now = _read(folder)
        old = {p["id"]: p for s in before["sections"] for p in s["points"]}
        p1 = now["sections"][0]["points"]
        assert [p["id"] for p in p1] == [f"S1.P{i}" for i in range(1, len(p1) + 1)]  # id 는 위치 순서로 다시 매김
        assert p1[0]["sources"] == old[edited_from]["sources"] and p1[0]["text"].endswith(" 고침")
        assert p1[1]["sources"] == old[moved["from"]]["sources"]
        assert now["sections"][1]["points"][-1]["sources"] == []
        assert deleted["from"] not in {e["from"] for e in _read(folder, EDITS_NAME)["points"].values()}
        assert now["title"] == "고친 강의 제목" and now["objectives"][-1] == "새 학습 목표"
        assert now["topic"] == before["topic"] and now["minutes"] == before["minutes"] and now["audience"] == before["audience"]
        assert any(w["code"] == "point_no_source" for w in now["warnings"])  # 출처 없는 새 항목은 경고만

        marks = {p["id"]: p["mark"] for s in view["sections"] for p in s["points"]}
        assert marks["S1.P1"] == "edited" and marks["S1.P2"] == "kept"
        assert marks[now["sections"][1]["points"][-1]["id"]] == "added"
        assert view["sections"][1]["points"][-1]["sources"] == []
        assert _read(folder, ORIG_NAME) == before  # 처음 목차는 그대로


def test_marks_follow_the_first_outline_across_saves(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        body = _body(c.get(f"/api/jobs/{job.name}/outline/edit").json())
        original = body["sections"][0]["points"][0]["text"]
        body["sections"][0]["points"][0]["text"] = original[:50] + " 고침"  # 고친 글이 60자 상한 안에 들어가게
        body["sections"][0]["points"].append({"text": "추가한 항목", "from": None})
        view = save_edit(job, body)
        assert _marks(view)[0] == "edited"

        body = _body(view)  # 두 번째 저장: 글은 그대로 → 처음 목차와 비교하므로 여전히 수정됨, 추가 항목도 그대로 추가
        view = save_edit(job, body)
        first = view["sections"][0]["points"]
        assert first[0]["mark"] == "edited" and first[-1]["mark"] == "added"

        body = _body(view)
        body["sections"][0]["points"][0]["text"] = original  # 처음 글로 되돌리면 그대로
        view = save_edit(job, body)
        assert view["sections"][0]["points"][0]["mark"] == "kept"


def test_saved_outline_is_approved_as_saved(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        folder = job / "outline"
        body = _body(c.get(f"/api/jobs/{job.name}/outline/edit").json())
        body["sections"][0]["points"][0]["text"] = body["sections"][0]["points"][0]["text"][:50] + " 고침"  # 60자 상한 안
        body["sections"][0]["points"].append({"text": "추가한 항목", "from": None})
        save_edit(job, body)
        saved = _read(folder)

        assert c.post(f"/api/jobs/{job.name}/approve").status_code == 202  # 기존 승인 그대로 (outline.md 를 다시 읽음)
        assert wait_state(c, job.name, {"done", "failed"})["state"] == "done"
        approved = load_approved_outline(folder / "outline.json", job / "src" / "sources.json")
        assert content_of(approved) == content_of(saved)
        view = c.get(f"/api/jobs/{job.name}/outline/edit").json()
        assert view["approved"] and view["editable"] is False
        assert _marks(view)[0] == "edited" and None not in _marks(view)  # 승인 뒤에도 표시가 맞다
        with pytest.raises(ApiError) as e:
            save_edit(job, _body(view))
        assert e.value.code == "not_in_review"
        assert manager.wait_idle()


def _long(n: int) -> str:
    return "가" * n


BAD = [
    ("blank_title", lambda b: b.update(title="   "), "outline_empty"),
    ("blank_point", lambda b: b["sections"][0]["points"][0].update(text=" "), "outline_empty"),
    ("no_objectives", lambda b: b.update(objectives=[]), "outline_no_objectives"),
    ("no_sections", lambda b: b.update(sections=[]), "outline_no_sections"),
    ("empty_section", lambda b: b["sections"][0].update(points=[]), "outline_empty_section"),
    ("long_new_point", lambda b: b["sections"][0]["points"].append({"text": _long(POINT_MAX_CHARS + 1), "from": None}), "outline_too_long"),
    ("long_edited_point", lambda b: b["sections"][0]["points"][0].update(text=_long(POINT_MAX_CHARS + 1)), "outline_too_long"),
    ("long_title", lambda b: b.update(title=_long(101)), "outline_too_long"),
    ("long_objective", lambda b: b["objectives"].append(_long(101)), "outline_too_long"),
    ("long_section_title", lambda b: b["sections"][0].update(title=_long(61)), "outline_too_long"),
    ("many_sections", lambda b: b.update(sections=[{"title": f"섹션{i}", "points": [{"text": "a", "from": None}]} for i in range(9)]),
     "outline_too_many"),
    ("many_points", lambda b: b["sections"][0].update(points=[{"text": f"항목{i}", "from": None} for i in range(9)]), "outline_too_many"),
    ("many_objectives", lambda b: b.update(objectives=[f"목표{i}" for i in range(7)]), "outline_too_many"),
    ("newline", lambda b: b["sections"][0]["points"][0].update(text="한 줄\n두 줄"), "bad_outline"),
    ("line_separator", lambda b: b.update(title="제목\u2028둘"), "bad_outline"),
    ("unknown_from", lambda b: b["sections"][0]["points"][0].update({"from": "S9.P9"}), "bad_outline"),
    ("duplicate_from", lambda b: b["sections"][0]["points"].append(dict(b["sections"][0]["points"][0])), "bad_outline"),
    ("extra_key", lambda b: b.update(topic="다른 주제"), "bad_outline"),
    ("missing_key", lambda b: b.pop("objectives"), "bad_outline"),
    ("not_text", lambda b: b["sections"][0]["points"][0].update(text=3), "bad_outline"),
    ("not_list", lambda b: b.update(sections={"title": "x"}), "bad_outline"),
]


def test_section_titled_like_the_objectives_heading_is_kept(tmp_path):
    """섹션 제목이 "학습 목표"여도 섹션으로 남는다 (outline.md 에서 "## 1. 학습 목표"는 섹션, 번호 없는 "## 학습 목표"만 학습 목표 칸).
    예전에는 저장이 bad_outline 으로 거절됐다 (2026-11-26)."""
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        body = _body(c.get(f"/api/jobs/{job.name}/outline/edit").json())
        body["sections"][0]["title"] = "학습 목표"
        save_edit(job, body)
        now = _read(job / "outline")
        assert now["sections"][0]["title"] == "학습 목표" and len(now["sections"]) == len(body["sections"])
        assert now["objectives"] == body["objectives"]


@pytest.mark.parametrize("change,code", [(c, code) for _, c, code in BAD], ids=[name for name, _, _ in BAD])
def test_save_rejects_and_writes_nothing(tmp_path, change, code):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        before = _snapshot(job / "outline")
        body = _body(c.get(f"/api/jobs/{job.name}/outline/edit").json())
        change(body)
        with pytest.raises(ApiError) as e:
            save_edit(job, body)
        assert e.value.code == code
        assert _snapshot(job / "outline") == before


def test_long_text_left_as_is_is_allowed(tmp_path):
    """AI 가 쓴 긴 글은 그대로 두면 지금처럼 경고만 (고치거나 새로 쓸 때만 길이로 거절)."""
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        folder = job / "outline"
        outline = _read(folder)
        outline["sections"][0]["points"][0]["text"] = _long(POINT_MAX_CHARS + 5)
        outline["sections"][0]["title"] = _long(70)
        (folder / "outline.json").write_text(json.dumps(outline, ensure_ascii=False), encoding="utf-8")
        view = save_edit(job, _body(c.get(f"/api/jobs/{job.name}/outline/edit").json()))
        assert view["sections"][0]["points"][0]["text"] == _long(POINT_MAX_CHARS + 5)
        assert any(w["code"] == "point_too_long" for w in _read(folder)["warnings"])


def test_base_sha_detects_outline_changed_meanwhile(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        folder = job / "outline"
        base = content_sha256(_read(folder))
        body = _body(c.get(f"/api/jobs/{job.name}/outline/edit").json())
        save_edit(job, body, base_sha256=base)  # 같은 목차를 보고 저장: 받는다
        body["title"] = "다른 탭에서 고친 제목"
        save_edit(job, body)
        before = _snapshot(folder)
        with pytest.raises(ApiError) as e:
            save_edit(job, _body(c.get(f"/api/jobs/{job.name}/outline/edit").json()), base_sha256=base)
        assert e.value.code == "outline_changed" and _snapshot(folder) == before


def test_stale_record_rebases_on_current_outline(tmp_path):
    """기록이 목차와 맞지 않으면(CLI 로 outline.md 를 고친 경우 등) 지금 목차를 처음 목차로 다시 잡는다."""
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        folder = job / "outline"
        body = _body(c.get(f"/api/jobs/{job.name}/outline/edit").json())
        body["sections"][0]["points"][0]["text"] = body["sections"][0]["points"][0]["text"][:50] + " 고침"  # 60자 상한 안
        save_edit(job, body)
        outline = _read(folder)
        outline["title"] = "CLI 에서 고친 제목"
        (folder / "outline.json").write_text(json.dumps(outline, ensure_ascii=False), encoding="utf-8")
        assert None in _marks(c.get(f"/api/jobs/{job.name}/outline/edit").json())

        view = save_edit(job, _body(c.get(f"/api/jobs/{job.name}/outline/edit").json()))
        assert set(_marks(view)) == {"kept"} and _read(folder, ORIG_NAME)["title"] == "CLI 에서 고친 제목"


def test_save_without_sources_ai_knowledge(tmp_path):
    job = tmp_path / "job"
    run_outline(topic="정보 보안 기초", out_dir=job / "outline", minutes=3, llm=None, say=lambda _m: None)
    (job / "status.json").write_text(json.dumps({"state": "review"}), encoding="utf-8")
    body = _body(edit_view(job))
    body["sections"][0]["points"].append({"text": "직접 넣은 내용", "from": None})
    view = save_edit(job, body)
    assert view["grounding"] == "ai_knowledge" and view["sections"][0]["points"][-1]["mark"] == "added"
    assert _read(job / "outline")["sources_ref"] is None


# ---------------------------------------------------------------- PUT /api/jobs/{id}/outline


def _put_body(view: dict) -> dict:
    return {"base_sha256": view["base_sha256"], **_body(view)}


def _put(c, job_id: str, body, **kw):
    return c.put(f"/api/jobs/{job_id}/outline", json=body, **kw)


def test_every_error_code_has_a_message():
    assert set(STATUS_CODES) <= set(ERROR_MESSAGES)


def test_edit_view_base_sha_is_outline_content_hash(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        view = c.get(f"/api/jobs/{job.name}/outline/edit").json()
        assert view["base_sha256"] == content_sha256(_read(job / "outline"))


def test_put_saves_then_existing_approve_runs(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        body = _put_body(c.get(f"/api/jobs/{job.name}/outline/edit").json())
        body["sections"][0]["points"][0]["text"] = body["sections"][0]["points"][0]["text"][:50] + " 고침"  # 60자 상한 안
        body["sections"][0]["points"].append({"text": "추가한 항목", "from": None})
        r = _put(c, job.name, body)
        assert r.status_code == 200, r.text
        view = r.json()
        assert view == c.get(f"/api/jobs/{job.name}/outline/edit").json()  # 응답 = 편집용 읽기
        assert view["base_sha256"] == content_sha256(_read(job / "outline")) != body["base_sha256"]
        first = view["sections"][0]["points"]
        assert first[0]["mark"] == "edited" and first[-1]["mark"] == "added" and first[-1]["sources"] == []
        plain = c.get(f"/api/jobs/{job.name}/outline").json()  # 기존 확인 화면 응답에도 고친 목차가 나온다
        assert plain["sections"][0]["points"][-1] == {"text": "추가한 항목", "sources": []} and not plain["approved"]
        assert c.get(f"/api/jobs/{job.name}").json()["state"] == "review"

        assert c.post(f"/api/jobs/{job.name}/approve").status_code == 202
        assert wait_state(c, job.name, {"done", "failed"})["state"] == "done"
        assert c.get(f"/api/jobs/{job.name}/outline").json()["approved"]
        r = _put(c, job.name, _put_body(c.get(f"/api/jobs/{job.name}/outline/edit").json()))
        assert r.status_code == 409 and r.json()["error"] == "not_in_review"
        assert manager.wait_idle()


def test_put_validation_errors_have_codes_and_messages(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        before = _snapshot(job / "outline")
        view = c.get(f"/api/jobs/{job.name}/outline/edit").json()
        for change, code in [(lambda b: b.update(title=" "), "outline_empty"), (lambda b: b.update(sections=[]), "outline_no_sections"),
                             (lambda b: b["sections"][0]["points"][0].update(text="가" * 61), "outline_too_long")]:  # fmt: skip
            body = _put_body(view)
            change(body)
            r = _put(c, job.name, body)
            assert r.status_code == 400 and r.json() == {"error": code, "message": ERROR_MESSAGES[code]}
        assert _snapshot(job / "outline") == before


@pytest.mark.parametrize("base", [None, "", "abc", "A" * 64, 3])
def test_put_needs_base_sha(tmp_path, base):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        body = _put_body(c.get(f"/api/jobs/{job.name}/outline/edit").json())
        if base is None:
            del body["base_sha256"]
        else:
            body["base_sha256"] = base
        r = _put(c, job.name, body)
        assert r.status_code == 400 and r.json()["error"] == "bad_outline"


def test_put_stale_base_is_outline_changed(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        stale = _put_body(c.get(f"/api/jobs/{job.name}/outline/edit").json())
        other = dict(stale, title="다른 탭에서 고친 제목")
        assert _put(c, job.name, other).status_code == 200
        before = _snapshot(job / "outline")
        r = _put(c, job.name, stale)
        assert r.status_code == 409 and r.json()["error"] == "outline_changed"
        assert _snapshot(job / "outline") == before


def test_put_rejects_query_wrong_type_and_bad_json(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        before = _snapshot(job / "outline")
        body = _put_body(c.get(f"/api/jobs/{job.name}/outline/edit").json())
        r = c.put(f"/api/jobs/{job.name}/outline?llm=real", json=body)
        assert r.status_code == 400 and r.json()["error"] == "unsupported_param"
        r = c.put(f"/api/jobs/{job.name}/outline", data={"title": "x"})  # form 은 받지 않는다
        assert r.status_code == 400 and r.json()["error"] == "bad_form"
        for raw in (b"{not json", b"[1, 2]", b"\xff\xfe", b'"text"'):
            r = c.put(f"/api/jobs/{job.name}/outline", content=raw, headers={"content-type": "application/json"})
            assert r.status_code == 400 and r.json()["error"] == "bad_outline", raw
        assert _snapshot(job / "outline") == before


def test_put_rejects_large_body(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        before = _snapshot(job / "outline")
        body = _put_body(c.get(f"/api/jobs/{job.name}/outline/edit").json())
        body["title"] = "가" * OUTLINE_EDIT_MAX_BYTES  # Content-Length 로 거절
        r = _put(c, job.name, body)
        assert r.status_code == 413 and r.json()["error"] == "outline_too_large"

        def chunks():  # Content-Length 없이 나누어 보내도 읽는 도중에 끊는다
            yield b'{"title": "'
            for _ in range(OUTLINE_EDIT_MAX_BYTES // 1024 + 1):
                yield b"a" * 1024
            yield b'"}'

        r = c.put(f"/api/jobs/{job.name}/outline", content=chunks(), headers={"content-type": "application/json"})
        assert r.status_code == 413 and r.json()["error"] == "outline_too_large"
        assert _snapshot(job / "outline") == before


def test_put_rejects_running_jobs(tmp_path):
    gate = threading.Event()
    app, manager, settings = make(tmp_path, render=FakeRender(gate=gate))
    with TestClient(app) as c:
        job = _job(c, settings)
        body = _put_body(c.get(f"/api/jobs/{job.name}/outline/edit").json())
        assert c.post(f"/api/jobs/{job.name}/approve").status_code == 202
        r = _put(c, job.name, body)  # 승인해서 만드는 중: 저장하지 않는다
        assert r.status_code == 409 and r.json()["error"] == "not_in_review"
        gate.set()
        assert wait_state(c, job.name, {"done", "failed"})["state"] == "done"
        assert manager.wait_idle()


def test_put_rejects_deck_jobs_and_unknown_ids(tmp_path):
    app, manager, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        body = _put_body(c.get(f"/api/jobs/{job.name}/outline/edit").json())
        assert manager.wait_idle()
        r = c.post("/api/jobs", files={"file": ("deck.pptx", GOOD.read_bytes(), "application/octet-stream")})
        deck_id = r.json()["job_id"]
        r = _put(c, deck_id, body)
        assert r.status_code == 409 and r.json()["error"] == "not_in_review"
        r = _put(c, "0" * 32, body)
        assert r.status_code == 404 and r.json()["error"] == "job_not_found"


def test_put_and_edit_view_do_not_leak_paths_keys_or_chunk_text(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        view = c.get(f"/api/jobs/{job.name}/outline/edit").json()
        body = _put_body(view)
        body["sections"][0]["points"].append({"text": "추가한 항목", "from": None})
        saved = _put(c, job.name, body).json()
        error = _put(c, job.name, dict(body, title=" ")).json()
        chunks = [ch.text for ch in load_sources(job / "src" / "sources.json").chunks.values() if len(ch.text) > 80]
        assert chunks
        picks = [u["text"] for u in [*view["unused_sources"], *saved["unused_sources"]]]
        for s in strings([{k: v for k, v in x.items() if k != "unused_sources"} for x in (view, saved)] + [error]):
            assert KEY not in s and "sk-ant" not in s and str(settings.resolved_jobs_dir()) not in s and str(tmp_path) not in s
            assert not any(name in s for name in ("sources.json", "outline.json", "outline.md", "edits.json", "outline.orig.json"))
            assert not any(ch in s for ch in chunks)  # 출처는 이름만, 조각 원문은 보내지 않는다 (자료에서 고르기 목록만 예외)
        for s in strings([view["unused_sources"], saved["unused_sources"]]):
            assert KEY not in s and str(tmp_path) not in s and "sources.json" not in s
        outline = json.loads((job / "outline" / "outline.json").read_text(encoding="utf-8"))
        cited = {i for sec in outline["sections"] for p in sec["points"] for i in p["sources"]}
        assert picks and not any(u["id"] in cited for u in saved["unused_sources"])  # 목차가 인용한 조각은 목록에 없다


# ---------------------------------------------------------------- 자료에서 고르기 (목차가 인용하지 않은 원문 조각)


def test_unused_sources_list_uncited_chunks_in_plain_text(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        view = c.get(f"/api/jobs/{job.name}/outline/edit").json()
        unused = view["unused_sources"]
        cited = {i for sec in json.loads((job / "outline" / "outline.json").read_text(encoding="utf-8"))["sections"]
                 for p in sec["points"] for i in p["sources"]}  # fmt: skip
        chunks = load_sources(job / "src" / "sources.json").chunks
        assert unused and all(set(u) == {"id", "label", "text", "suggestion"} for u in unused)
        assert all(u["id"] in chunks and u["id"] not in cited for u in unused)
        assert [u["id"] for u in unused] == [i for i in chunks if i in {u["id"] for u in unused}]  # 원문 순서
        assert all("**" not in u["text"] and not u["text"].startswith(">") for u in unused)  # md 표시는 뺀다
        assert all(u["text"].startswith(u["suggestion"]) and not u["suggestion"].endswith(".") for u in unused)


def test_picked_point_cites_the_chunk_and_leaves_the_list(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        view = c.get(f"/api/jobs/{job.name}/outline/edit").json()
        pick = view["unused_sources"][0]
        body = _put_body(view)
        body["sections"][0]["points"].append({"text": pick["suggestion"], "from": None, "source": pick["id"]})
        r = _put(c, job.name, body)
        assert r.status_code == 200, r.text
        saved = r.json()
        added = saved["sections"][0]["points"][-1]
        assert added["text"] == pick["suggestion"] and added["mark"] == "picked" and added["sources"] == [pick["label"]]
        assert pick["id"] not in [u["id"] for u in saved["unused_sources"]]
        outline = json.loads((job / "outline" / "outline.json").read_text(encoding="utf-8"))
        assert outline["sections"][0]["points"][-1]["sources"] == [pick["id"]]
        # 다시 열어도 표시는 그대로 (edits.json 기록)
        again = c.get(f"/api/jobs/{job.name}/outline/edit").json()
        assert again["sections"][0]["points"][-1]["mark"] == "picked"
        # 한 번 더 저장해도 (고른 항목은 이제 from 으로 온다) 직접 추가로 바뀌지 않는다. 글을 고쳐도 그대로
        body = _put_body(again)
        body["sections"][0]["points"][-1]["text"] += " 보충"
        r = _put(c, job.name, body)
        assert r.status_code == 200, r.text
        last = r.json()["sections"][0]["points"][-1]
        assert last["mark"] == "picked" and last["sources"] == [pick["label"]]


def test_picked_point_rules(tmp_path):
    app, _, settings = make(tmp_path)
    with TestClient(app) as c:
        job = _job(c, settings)
        view = c.get(f"/api/jobs/{job.name}/outline/edit").json()
        pick = view["unused_sources"][0]
        first = view["sections"][0]["points"][0]

        def put_with(point):
            body = _put_body(view)
            body["sections"][0]["points"].append(point)
            return _put(c, job.name, body)

        assert put_with({"text": "x", "from": None, "source": "없는조각"}).json()["error"] == "bad_outline"
        assert put_with({"text": "x", "from": first["id"], "source": pick["id"]}).json()["error"] == "bad_outline"  # 고른 조각은 새 항목에만
        long_own = "가" * 61
        assert put_with({"text": long_own, "from": None, "source": pick["id"]}).json()["error"] == "outline_too_long"
        if len(pick["text"]) > 60:  # 고른 조각의 문장 그대로면 길어도 받는다
            r = put_with({"text": pick["text"][:80].strip(), "from": None, "source": pick["id"]})
            assert r.status_code == 200, r.text

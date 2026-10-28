"""웹의 흐름 B 목차 편집: 확인 화면의 "수정하기". 항상 mock 흐름 안에서만 쓰인다.

기존 확인 화면 응답(doc_flow.outline_view, GET /api/jobs/{id}/outline)은 그대로 두고, 편집 화면은 따로 읽는다.
  - GET /api/jobs/{id}/outline/edit: outline_view 와 같은 내용 + 섹션·핵심 내용의 id 와 표시(mark), 편집 가능 여부.

표시(mark)는 사람이 고친 기록과 처음 목차를 비교해 정한다 (outline.json 에는 넣지 않으므로 승인 해시와 다음 단계에 영향이 없다):
  - outline/outline.orig.json: 처음 편집할 때 남기는 처음 목차 (여러 번 고쳐도 기준이 흔들리지 않게)
  - outline/edits.json: {"version": 1, "content_sha256": 저장한 목차의 내용 해시, "points": {"S1.P1": {"from": "S2.P1" | null}}}
  "kept"(그대로, 옮기기만 한 것 포함) / "edited"(글을 고침, 출처는 유지) / "added"(새로 추가, 출처 없음).
  편집 기록이 없으면 모두 "kept"다. 기록이 지금 목차와 맞지 않으면(CLI 로 outline.md 를 고친 경우 등) 표시를 정하지 않는다 (null).
"""

from pathlib import Path

from api.doc_flow import OUTLINE_DIR, outline_view
from api.jobs import read_json
from pipeline.outline import content_sha256

ORIG_NAME, EDITS_NAME = "outline.orig.json", "edits.json"
MARK_KEPT, MARK_EDITED, MARK_ADDED = "kept", "edited", "added"


def point_marks(outline: dict, orig: dict | None, edits: dict | None) -> dict[str, str | None]:
    """지금 목차의 핵심 내용 id -> 표시."""
    ids = [p["id"] for sec in outline.get("sections", []) for p in sec.get("points", [])]
    if edits is None:
        return dict.fromkeys(ids, MARK_KEPT)
    recorded = edits.get("points") if isinstance(edits.get("points"), dict) else {}
    if orig is None or edits.get("content_sha256") != content_sha256(outline) or set(recorded) != set(ids):
        return dict.fromkeys(ids)
    orig_text = {p["id"]: p.get("text", "") for sec in orig.get("sections", []) for p in sec.get("points", [])}
    text = {p["id"]: p.get("text", "") for sec in outline["sections"] for p in sec.get("points", [])}
    marks: dict[str, str | None] = {}
    for pid in ids:
        src = (recorded[pid] or {}).get("from") if isinstance(recorded[pid], dict) else None
        if src is None or src not in orig_text:
            marks[pid] = MARK_ADDED
        else:
            marks[pid] = MARK_KEPT if orig_text[src] == text[pid] else MARK_EDITED
    return marks


def edit_view(job_dir: Path) -> dict:
    """편집 화면용 목차: outline_view 에 섹션·핵심 내용 id 와 표시, 편집 가능 여부(목차 확인 대기 중)를 더한다."""
    view = outline_view(job_dir)  # 목차가 없으면 outline_not_found
    folder = job_dir / OUTLINE_DIR
    outline = read_json(folder / "outline.json") or {}
    marks = point_marks(outline, read_json(folder / ORIG_NAME), read_json(folder / EDITS_NAME))
    raw = outline.get("sections", [])
    sections = []
    for sec, src in zip(view["sections"], raw, strict=False):
        points = [{"id": p["id"], **shown, "mark": marks.get(p["id"])} for shown, p in zip(sec["points"], src.get("points", []), strict=False)]
        sections.append({"id": src.get("id"), **sec, "points": points})
    editable = (read_json(job_dir / "status.json") or {}).get("state") == "review"
    return {**view, "sections": sections, "editable": editable}

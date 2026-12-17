"""웹의 흐름 B 목차 편집: 확인 화면의 "수정하기". 항상 mock 흐름 안에서만 쓰인다.

기존 확인 화면 응답(doc_flow.outline_view, GET /api/jobs/{id}/outline)은 그대로 두고, 편집 화면은 따로 읽는다.
  - GET /api/jobs/{id}/outline/edit: outline_view 와 같은 내용 + 섹션·핵심 내용의 id 와 표시(mark), 편집 가능 여부,
    목차 내용 해시(base_sha256: 저장할 때 그대로 돌려보낸다), 목차가 인용하지 않은 원문 조각(unused_sources: "자료에서 고르기" 목록).
  - PUT /api/jobs/{id}/outline: {"base_sha256", "title", "objectives", "sections"} 저장 (save_edit). 응답은 GET .../outline/edit 과 같다.

표시(mark)는 사람이 고친 기록과 처음 목차를 비교해 정한다 (outline.json 에는 넣지 않으므로 승인 해시와 다음 단계에 영향이 없다):
  - outline/outline.orig.json: 처음 편집할 때 남기는 처음 목차 (여러 번 고쳐도 기준이 흔들리지 않게)
  - outline/edits.json: {"version": 1, "content_sha256": 저장한 목차의 내용 해시, "points": {"S1.P1": {"from": "S2.P1" | null}}}
  "kept"(그대로, 옮기기만 한 것 포함) / "edited"(글을 고침, 출처는 유지) / "added"(새로 추가, 출처 없음) /
  "picked"(자료에서 고름: 목차가 인용하지 않은 원문 조각을 골라 넣음, 그 조각이 출처). 기록: {"from": null, "source": 조각 id}.
  편집 기록이 없으면 모두 "kept"다. 기록이 지금 목차와 맞지 않으면(CLI 로 outline.md 를 고친 경우 등) 표시를 정하지 않는다 (null).

저장(save_edit): 고친 목차를 검사하고 outline.json·outline.md 를 다시 쓴다 (review 는 draft 로 돌아가고, 승인은 기존 approve 그대로).
  - 받는 것: {"title", "objectives": [str], "sections": [{"title", "points": [{"text", "from": 지금 목차의 point id | null, "source"?: 원문 조각 id}]}]}
    주제·대상·분량은 고치지 않는다 (지금 목차 값 그대로).
  - 출처: from 이 있으면 그 핵심 내용의 출처 조각 id 를 이어받는다 (글을 고쳐도 유지). source 가 있으면(자료에서 고름, from 은 null) 그 조각이 출처.
    화면에는 새 항목을 직접 쓰는 칸이 없지만(11/26 자료에서 고르기만), 서버는 예전처럼 출처 없는 새 항목도 받는다.
  - 승인은 outline.md 를 다시 읽으므로, 쓰기 전에 render_md -> parse_md 로 되읽어 보낸 내용과 같은지 확인한다.
  - 거절(아무것도 쓰지 않음): 빈 글, 섹션·학습 목표 0개, 빈 섹션, 개수 상한, 고치거나 새로 쓴 글의 길이 상한, 형식 오류.
    분량 기준(섹션·핵심 내용 수)과 근거 점검은 지금처럼 경고만 한다 (outline.json 의 warnings).
"""

import json
import re
import unicodedata
from pathlib import Path

from dataclasses import replace

from api.doc_flow import OUTLINE_DIR, SOURCES_DIR, outline_view
from api.jobs import read_json, write_json_atomic
from api.uploads import ApiError
from pipeline.outline import (
    MAX_MINUTES,
    MIN_MINUTES,
    POINT_MAX_CHARS,
    OutlineInputError,
    OutlineOut,
    PointOut,
    SectionOut,
    assemble,
    budget,
    content_sha256,
    heading_dropped_violations,
    load_sources,
    loc_label,
    validate_outline,
    write_outline,
)
from pipeline.outline_md import parse_md, render_md
from pipeline.recommend_minutes import clean_text

ORIG_NAME, EDITS_NAME = "outline.orig.json", "edits.json"
MARK_KEPT, MARK_EDITED, MARK_ADDED, MARK_PICKED = "kept", "edited", "added", "picked"
EDITS_VERSION = 1
# 거절 상한. 글자 수 상한은 고치거나 새로 쓴 글에만 건다 (AI 가 쓴 글을 그대로 두면 지금처럼 경고만)
TITLE_MAX, OBJECTIVE_MAX, SECTION_TITLE_MAX, POINT_MAX = 100, 100, 60, POINT_MAX_CHARS
MAX_EDIT_SECTIONS, MAX_EDIT_POINTS, MAX_EDIT_OBJECTIVES = 8, 8, 6
_SHA256 = re.compile(r"[0-9a-f]{64}")
# 자료에서 고르기: 이보다 짧은 조각(제목 줄·문서 번호·인사말)은 목록에 넣지 않는다. 화면에 보내는 글은 이 길이까지
PICK_MIN_CHARS, PICK_MAX_CHARS = 20, 600
_SENTENCE = re.compile(r"^.*?[.!?。](?=\s|$)", re.S)
_MD_LINE_MARK = re.compile(r"^\s*(?:>\s*)+|^\s*(?:[-*+]|[0-9]{1,2}[.)])\s+", re.M)  # md 인용(>)·목록(-, 1.) 표시
_MD_EMPHASIS = re.compile(r"\*\*|__|`")


def pick_text(chunk) -> str:  # noqa: ANN001
    """자료에서 고르기에 보이는 글: 띄어쓰기를 맞추고 제목 줄·md 표시(>, -, **)를 뺀 한 줄."""
    text = _MD_EMPHASIS.sub("", _MD_LINE_MARK.sub("", clean_text(chunk, quotes=False)))
    return " ".join(text.split())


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
    cited = {p["id"] for sec in outline["sections"] for p in sec.get("points", []) if p.get("sources")}
    marks: dict[str, str | None] = {}
    for pid in ids:
        rec = recorded[pid] if isinstance(recorded[pid], dict) else {}
        src = rec.get("from")
        # 새 항목인데 출처가 있으면 자료에서 고른 것 (예전에 다시 저장하며 source 기록을 잃은 항목도 이렇게 바로 보인다)
        if src is None and (rec.get("source") or pid in cited):
            marks[pid] = MARK_PICKED
        elif src is None or src not in orig_text:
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
    return {**view, "sections": sections, "editable": editable, "base_sha256": content_sha256(outline) if outline else None,
            "unused_sources": unused_sources(job_dir, outline)}  # fmt: skip


def first_sentence(text: str) -> str:
    """고른 조각을 핵심 내용 한 줄로 넣을 때의 처음 글: 첫 문장 (끝 마침표는 뺀다. 목차 항목은 마침표 없이 쓴다)."""
    one = " ".join(text.split())
    m = _SENTENCE.match(one)
    return (m.group(0) if m else one).rstrip(".。 ")


def unused_sources(job_dir: Path, outline: dict) -> list[dict]:
    """목차가 인용하지 않은 원문 조각 (원문 순서): [{"id", "label": "<올린 파일 이름> 3쪽", "text": 앞부분, "suggestion": 첫 문장}].
    PDF 는 쪽 하나가 조각 하나라, 그 쪽의 일부만 목차에 들어가도 목록에 나오지 않는다. 글은 띄어쓰기를 맞추고 제목 줄을 뺀 것."""
    sources_path = job_dir / SOURCES_DIR / "sources.json"
    if not sources_path.is_file():
        return []
    try:
        chunks = load_sources(sources_path).chunks
    except OutlineInputError:
        return []
    names = (read_json(job_dir / "job.json") or {}).get("files", [])

    def original(stored: str) -> str:  # doc_flow.outline_view 와 같다: 저장 이름("02.pdf")을 올린 이름으로
        stem = Path(stored).stem
        return names[int(stem) - 1] if stem.isdigit() and 1 <= int(stem) <= len(names) else stored

    cited = {i for sec in outline.get("sections", []) for p in sec.get("points", []) for i in p.get("sources", [])}
    out = []
    for cid, chunk in chunks.items():
        text = pick_text(chunk)
        if cid in cited or len(text) < PICK_MIN_CHARS:
            continue
        out.append({"id": cid, "label": loc_label(replace(chunk, file=original(chunk.file))), "text": text[:PICK_MAX_CHARS],
                    "suggestion": first_sentence(text)})  # fmt: skip
    return out


# ---------------------------------------------------------------- 저장


def _origins(outline: dict, orig: dict | None, edits: dict | None) -> dict[str, str | None] | None:
    """지금 목차의 point id -> 처음 목차의 point id (새 항목은 None). 기록이 지금 목차와 맞지 않으면 None (point_marks 와 같은 기준)."""
    ids = [p["id"] for sec in outline.get("sections", []) for p in sec.get("points", [])]
    if edits is None:
        return {pid: pid for pid in ids}
    recorded = edits.get("points") if isinstance(edits.get("points"), dict) else {}
    if orig is None or edits.get("content_sha256") != content_sha256(outline) or set(recorded) != set(ids):
        return None
    return {pid: recorded[pid].get("from") if isinstance(recorded[pid], dict) else None for pid in ids}


def _bad_char(text: str) -> bool:
    """줄바꿈·제어문자·줄 구분 문자 (outline.md 의 한 줄에 들어가지 않는 글자)."""
    return any(unicodedata.category(c)[0] == "C" or unicodedata.category(c) in ("Zl", "Zp") for c in text)


def _text(value: object) -> str:
    if not isinstance(value, str) or _bad_char(value):
        raise ApiError("bad_outline")
    text = value.strip()
    if not text:
        raise ApiError("outline_empty")
    return text


def _list(value: object) -> list:
    if not isinstance(value, list):
        raise ApiError("bad_outline")
    return value


def _fields(value: object, keys: set[str], optional: frozenset[str] = frozenset({"from", "source"})) -> dict:
    if not isinstance(value, dict) or set(value) - keys or not keys - optional <= set(value):
        raise ApiError("bad_outline")
    return value


def _too_long(text: str, limit: int, before: object) -> bool:
    return len(text) > limit and text not in before  # type: ignore[operator]


def parse_edit(body: object, current: dict, chunks: dict | None = None) -> tuple[OutlineOut, list[str | None], list[str | None]]:
    """받은 편집 내용 -> (OutlineOut, 핵심 내용마다 from, 핵심 내용마다 source). 출처는 from 의 지금 출처를 이어받거나 source 조각. 틀리면 ApiError.
    chunks: 원문 조각 (id -> Chunk). source 를 확인한다. 고른 조각의 문장 그대로면 핵심 내용 길이 상한을 넘어도 받는다."""
    chunks = chunks or {}
    body = _fields(body, {"title", "objectives", "sections"})
    points_now = {p["id"]: p for sec in current.get("sections", []) for p in sec.get("points", [])}
    titles_now = {sec.get("title", "") for sec in current.get("sections", [])}

    title = _text(body["title"])
    objectives = [_text(o) for o in _list(body["objectives"])]
    raw_sections = _list(body["sections"])
    if not objectives:
        raise ApiError("outline_no_objectives")
    if not raw_sections:
        raise ApiError("outline_no_sections")

    sections: list[SectionOut] = []
    froms: list[str | None] = []
    picks: list[str | None] = []
    for raw_sec in raw_sections:
        sec = _fields(raw_sec, {"title", "points"})
        sec_title = _text(sec["title"])
        points: list[PointOut] = []
        for raw_point in _list(sec["points"]):
            point = _fields(raw_point, {"text", "from", "source"})
            text, src, pick = _text(point["text"]), point.get("from"), point.get("source")
            if src is not None and (not isinstance(src, str) or src not in points_now or src in froms):
                raise ApiError("bad_outline")  # 모르는 id, 같은 항목을 두 번
            if pick is not None and (src is not None or not isinstance(pick, str) or pick not in chunks):
                raise ApiError("bad_outline")  # 고른 조각은 새 항목에만, 모르는 조각
            before = points_now[src]["text"] if src else None
            verbatim = pick is not None and text in pick_text(chunks[pick])
            if len(text) > POINT_MAX and text != before and not verbatim:
                raise ApiError("outline_too_long")
            points.append(PointOut(text=text, sources=[pick] if pick else list(points_now[src].get("sources", [])) if src else []))
            froms.append(src)
            picks.append(pick)
        if not points:
            raise ApiError("outline_empty_section")
        if len(points) > MAX_EDIT_POINTS:
            raise ApiError("outline_too_many")
        if _too_long(sec_title, SECTION_TITLE_MAX, titles_now):
            raise ApiError("outline_too_long")
        sections.append(SectionOut(title=sec_title, points=points))
    if len(sections) > MAX_EDIT_SECTIONS or len(objectives) > MAX_EDIT_OBJECTIVES:
        raise ApiError("outline_too_many")
    if (len(title) > TITLE_MAX and title != current.get("title")) or any(
        _too_long(o, OBJECTIVE_MAX, current.get("objectives", [])) for o in objectives
    ):
        raise ApiError("outline_too_long")
    return OutlineOut(title=title, audience=current.get("audience", ""), objectives=objectives, sections=sections), froms, picks


def _md_matches(outline: dict, md_text: str) -> bool:
    """승인 때 outline.md 를 다시 읽어도 같은 목차가 되는지."""
    md, errors = parse_md(md_text)
    if errors:
        return False
    return (
        md.title == outline["title"]
        and md.meta.get("topic") == outline["topic"]
        and md.meta.get("audience", "") == outline["audience"]
        and md.objectives == outline["objectives"]
        and [(s["title"], [(p["text"], p["sources"]) for p in s["points"]]) for s in md.sections]
        == [(s["title"], [(p["text"], p["sources"]) for p in s["points"]]) for s in outline["sections"]]
    )


def save_edit(job_dir: Path, body: object, *, base_sha256: str | None = None) -> dict:
    """확인 대기 중인 목차를 고친 내용으로 바꾸고 편집 화면용 목차(edit_view)를 돌려준다. 승인은 하지 않는다.

    base_sha256: 화면이 읽었던 목차의 내용 해시. 주면 그 사이 목차가 바뀌었을 때 outline_changed 로 거절한다.
    호출하는 쪽이 승인과 같은 잠금을 잡는다 (저장과 승인이 겹치지 않게).
    """
    if (read_json(job_dir / "status.json") or {}).get("state") != "review":
        raise ApiError("not_in_review")
    folder = job_dir / OUTLINE_DIR
    current = read_json(folder / "outline.json")
    if current is None:
        raise ApiError("outline_not_found")
    if base_sha256 is not None and base_sha256 != content_sha256(current):
        raise ApiError("outline_changed")
    sources_path = job_dir / SOURCES_DIR / "sources.json"
    try:
        sources = load_sources(sources_path if sources_path.is_file() else None)
        b = budget(int(current["minutes"]))
    except (OutlineInputError, KeyError, TypeError, ValueError):
        raise ApiError("outline_not_found") from None
    out, froms, picks = parse_edit(body, current, sources.chunks if sources.grounded else {})
    dropped_vs, dropped = heading_dropped_violations(current, out)  # 제목 순서 mock 이 빠뜨린 제목 경고를 이어받는다
    outline = assemble(out, topic=current["topic"], audience=current.get("audience", ""), b=b, sources=sources,
                       warnings=validate_outline(out, b, sources) + dropped_vs, llm_info=current.get("llm"),
                       headings_dropped=dropped)  # fmt: skip
    if not _md_matches(outline, render_md(outline, sources)):
        raise ApiError("bad_outline")

    orig, edits = read_json(folder / ORIG_NAME), read_json(folder / EDITS_NAME)
    origins = _origins(current, orig, edits)
    if orig is None or origins is None:  # 처음 편집이거나 기록이 맞지 않음: 지금 목차를 기준으로 다시 잡는다
        write_json_atomic(folder / ORIG_NAME, current)
        origins = {p["id"]: p["id"] for sec in current["sections"] for p in sec["points"]}
    # 자료에서 고른 항목은 다시 저장할 때 from(지금 id)으로 오므로, 그 고른 조각 기록을 이어받는다 (안 그러면 "직접 추가"로 바뀐다)
    # (origins 가 처음 목차 id 를 못 찾는 항목 = 기록이 맞을 때의 새 항목뿐이라, 기록을 다시 잡은 경우엔 쓰이지 않는다)
    recorded = (edits or {}).get("points")
    picked_before = {pid: rec.get("source") for pid, rec in recorded.items() if isinstance(rec, dict)} if isinstance(recorded, dict) else {}
    new_ids = [p["id"] for sec in outline["sections"] for p in sec["points"]]
    record = {}
    for pid, src, pick in zip(new_ids, froms, picks, strict=True):
        pick = pick or (picked_before.get(src) if src and origins.get(src) is None else None)
        record[pid] = {"from": origins.get(src) if src else None, **({"source": pick} if pick else {})}
    write_outline(outline, folder, sources)
    write_json_atomic(folder / EDITS_NAME, {"version": EDITS_VERSION, "content_sha256": content_sha256(outline), "points": record})
    return edit_view(job_dir)


def change_minutes(job_dir: Path, minutes: object, *, base_sha256: str) -> dict:
    """확인 대기 중인 목차의 분량(minutes)만 바꾸고 edit_view 를 돌려준다. 핵심 내용·섹션은 그대로, 새 분량의 예산 경고로 다시 만든다.
    내용 해시가 바뀌므로 edits.json 의 해시도 save_edit 처럼 함께 갱신한다 (표시 유지). job.json 의 분량은 건드리지 않는다.
    호출하는 쪽이 승인과 같은 잠금을 잡는다."""
    if (read_json(job_dir / "status.json") or {}).get("state") != "review":
        raise ApiError("not_in_review")
    folder = job_dir / OUTLINE_DIR
    current = read_json(folder / "outline.json")
    if current is None:
        raise ApiError("outline_not_found")
    if not isinstance(minutes, int) or isinstance(minutes, bool) or not MIN_MINUTES <= minutes <= MAX_MINUTES:
        raise ApiError("bad_minutes")
    if base_sha256 != content_sha256(current):
        raise ApiError("outline_changed")
    sources_path = job_dir / SOURCES_DIR / "sources.json"
    try:
        sources = load_sources(sources_path if sources_path.is_file() else None)
        out = OutlineOut(
            title=current["title"], audience=current.get("audience", ""), objectives=current["objectives"],
            sections=[SectionOut(title=s["title"], points=[PointOut(text=p["text"], sources=p.get("sources", [])) for p in s["points"]])
                      for s in current["sections"]],
        )  # fmt: skip
        b = budget(minutes)
    except (OutlineInputError, KeyError, TypeError, ValueError):
        raise ApiError("outline_not_found") from None
    dropped_vs, dropped = heading_dropped_violations(current, out)
    outline = assemble(out, topic=current["topic"], audience=current.get("audience", ""), b=b, sources=sources,
                       warnings=validate_outline(out, b, sources) + dropped_vs, llm_info=current.get("llm"),
                       headings_dropped=dropped)  # fmt: skip
    if not _md_matches(outline, render_md(outline, sources)):
        raise ApiError("bad_outline")
    edits = read_json(folder / EDITS_NAME)
    write_outline(outline, folder, sources)
    if isinstance(edits, dict) and edits.get("content_sha256") == content_sha256(current):  # 맞는 기록만 새 해시로 이어받는다
        write_json_atomic(folder / EDITS_NAME, {**edits, "content_sha256": content_sha256(outline)})
    return edit_view(job_dir)


def parse_minutes_request(raw: bytes) -> tuple[str, object]:
    """PUT 본문 {base_sha256, minutes} -> (base_sha256, minutes). 해시가 꼭 있어야 한다."""
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ApiError("bad_minutes") from None
    base = data.get("base_sha256") if isinstance(data, dict) else None
    if not isinstance(base, str) or not _SHA256.fullmatch(base):
        raise ApiError("bad_outline")
    return base, data.get("minutes")


def parse_request(raw: bytes) -> tuple[str, dict]:
    """PUT 본문 -> (base_sha256, 편집 내용). 화면이 읽은 목차의 해시가 꼭 있어야 한다."""
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ApiError("bad_outline") from None
    if not isinstance(data, dict):
        raise ApiError("bad_outline")
    base = data.pop("base_sha256", None)
    if not isinstance(base, str) or not _SHA256.fullmatch(base):
        raise ApiError("bad_outline")
    return base, data

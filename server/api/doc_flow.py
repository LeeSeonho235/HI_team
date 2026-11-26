"""웹의 흐름 B: 문서 + 주제 → 목차 → (사람이 확인·승인) → 영상과 PPT. 기본은 mock 으로 실행한다 (자동 진짜 실행 WEB_REAL_AUTO 를 켠 서버만 승인 뒤 진짜로 이어진다).

작업 폴더: <JOBS_DIR>/<job_id>/{job.json, status.json, inputs/, src/sources.json, outline/, video/}
  - inputs/ 에는 올린 파일을 "<순번><확장자>" 이름으로 저장한다 (원래 이름은 job.json 의 표시용으로만).
  - video/ 는 run_outline_to_video 의 --out 폴더다 (자기 status.json 을 따로 갖는다).
status.json 은 deck 흐름과 같은 모양이고 단계만 다르다. 전체 state 에 "review"가 더 있다:
자료·목차 단계가 끝나고 review 단계가 pending 이면 사람의 목차 확인을 기다리는 중이다 (서버를 다시 켜도 그대로 남는다).
"""

import hashlib
import json
import logging
import shutil
import tempfile
import time
from dataclasses import dataclass, replace
from collections.abc import Callable
from pathlib import Path

from api import subtitles, title_number
from api.jobs import JobStore, clean_sections, now_iso, read_json, write_json_atomic
from api.uploads import ApiError
from media import page_reader
from media.speech import GLOSSARY_FILE
from pipeline import deck_to_video as d2v
from pipeline import outline_to_video as o2v
from pipeline.outline import (
    MARKDOWN_SUFFIXES,
    OutlineGenError,
    OutlineInputError,
    OutlineLimitError,
    Sources,
    _heading_groups_with_items,
    budget,
    load_sources,
    loc_label,
    run_outline,
    write_outline,
)
from pipeline import outline as outline_mod
from pipeline.outline_md import ApplyError, apply_md
from pipeline.outline_to_scenes import ScenesGenError, ScenesInputError, load_context, make_scenes
from pipeline.length_fit import cap_seconds, estimate_outline_seconds, recommend_for_points
from pipeline.recommend_minutes import estimated_points, recommend
from pipeline.sources import KINDS, MAX_FILES, write_sources
from providers.llm.claude import LLMError

log = logging.getLogger("api.doc_flow")

FLOW_DOC = "doc"
STAGES = ("sources", "outline", "review", *o2v.STAGES)
VIDEO_STAGES = o2v.STAGES
INPUTS_DIR, SOURCES_DIR, OUTLINE_DIR, VIDEO_DIR = "inputs", "src", "outline", "video"
LECTURE_DIR = f"{VIDEO_DIR}/{o2v.STAGE_DIRS['lecture']}"
# .txt .md .markdown .pdf. PPTX 는 웹에서 받지 않는다: PPT 는 "PPT로 만들기"(deck 흐름)로 올린다 (파이프라인 CLI 는 그대로 받는다)
EXTENSIONS = tuple(e for e in KINDS if e != ".pptx")
MAX_DOC_FILES = MAX_FILES
TOPIC_MAX_LEN, AUDIENCE_MAX_LEN = 100, 60
TITLE_MAX_CHARS = outline_mod.TITLE_MAX_CHARS  # 새로 만드는 목차 제목·작업 이름의 보조 상한 (공백 포함). AI 목차는 넘으면 먼저 다시 짓게 하고(pipeline.outline.title_violations), 그래도 넘으면 여기서 자른다
TOPIC_AUTO_MAX_LEN = 40  # 문서에서 정한 주제 (화면 제목에 쓰이므로 짧게)
APPROVED_BY = "웹 화면"
SCANNED_CODE = "pdf_no_text"  # pipeline.sources 의 경고 코드: 쪽당 글자가 너무 적어 스캔본으로 보고 건너뛴 PDF
ProgressFn = Callable[[str, str, dict], None]
READ_JOB_PAGES = page_reader.MAX_PAGES  # 한 작업에서 AI 로 읽는 쪽 합계 상한 (넘는 PDF 는 읽지 않고 pdf_pages_truncated 경고만)


@dataclass
class PdfReader:
    """글자 없는 PDF 를 AI 로 읽는 데 필요한 것 (자동 모드 서버만 만든다). 키는 llm() 을 부를 때에만 읽는다."""

    llm: Callable[[], object]  # 키·보이스가 없으면 ApiError (그러면 읽지 않고 예전처럼 pdf_scanned 로 멈춘다)
    daily_left: Callable[[], int | None]  # 오늘 더 읽을 수 있는 쪽 수. None 이면 제한 없음
    add_pages: Callable[[int], None]  # 읽은 쪽 수를 하루 카운터에 더한다


def recommend_from_files(paths: list[Path], root: Path, max_scenes: int = 0, max_chars: int = 0) -> dict:
    """문서 화면의 추천 분량. 작업을 만들지 않고 root 아래 임시 폴더에서 자료를 읽어 계산만 한다 (외부 호출 0회).

    {"minutes": 추천 분량, "points": 핵심 내용 개수, "over": 10분으로도 다 못 담는가} 또는 읽을 글이 없으면
    {"minutes": None, "reason": "pdf_scanned" | "sources_empty"}.
    """
    sources_dir = root / SOURCES_DIR
    write_sources(paths, sources_dir, root=root)
    data = read_json(sources_dir / "sources.json") or {}
    if not data.get("sources"):
        scanned = any(w.get("code") == SCANNED_CODE for w in data.get("warnings", []))
        return {"minutes": None, "reason": "pdf_scanned" if scanned else "sources_empty"}
    return recommend(load_sources(sources_dir / "sources.json"), max_scenes, max_chars)


def initial_status() -> dict:
    blank = {k: None for k in d2v.STAGE_KEYS}
    blank.update(state="pending", reused=False)
    return {"version": 1, "flow": FLOW_DOC, "stage": STAGES[0], "state": "pending", "updated_at": now_iso(),
            "stages": {s: dict(blank) for s in STAGES}}  # fmt: skip


class _Status:
    """작업 폴더의 status.json. 단계 기록을 고치고 전체 state 를 다시 계산해 원자적으로 쓴다."""

    def __init__(self, job_dir: Path) -> None:
        self.path = job_dir / "status.json"
        self.data = read_json(self.path) or initial_status()

    def update(self, stage: str, **fields: object) -> None:
        self.data["stage"] = stage
        self.data["stages"][stage].update(fields)
        states = [self.data["stages"][s]["state"] for s in STAGES]
        if "failed" in states:
            overall = "failed"
        elif "running" in states:
            overall = "running"
        elif all(s == "done" for s in states):
            overall = "done"
        else:
            # review 단계가 아직 pending 일 때만 확인 대기다. review 가 끝나고 뒤 단계가 남은 순간(승인 뒤 다음 단계 시작 전)은
            # 같은 작업이 이어서 도는 중이라 running 이다 (예전에는 이 순간 review 로 보여 승인된 목차를 다시 저장할 수 있었다)
            r = STAGES.index("review")
            before_done = states[:r] == ["done"] * r
            if before_done and states[r] == "pending":
                overall = "review"
            elif before_done and states[r] == "done":
                overall = "running"
            else:
                overall = "pending"
        self.data.update(state=overall, updated_at=now_iso())
        write_json_atomic(self.path, self.data)

    def run(self, stage: str, work: Callable[[], dict | None]) -> dict | None:
        self.update(stage, state="running", started_at=now_iso(), finished_at=None, error=None)
        try:
            info = work() or {}
        except BaseException as e:
            self.update(stage, state="failed", finished_at=now_iso(), error=_code(e))
            raise
        self.update(stage, state="done", finished_at=now_iso(), **{k: info[k] for k in ("scene_count", "warning_count") if k in info})
        return info


def _code(e: BaseException) -> str:
    code = getattr(e, "code", None)
    return code if isinstance(code, str) else o2v._err_id(e)


def input_files(job_dir: Path) -> list[Path]:
    d = job_dir / INPUTS_DIR
    return sorted(p for p in d.iterdir() if p.is_file() and not p.is_symlink()) if d.is_dir() else []


def continue_inputs(job_dir: Path) -> list[dict]:
    """"이어서 만들기"용 원본 자료 목록 [{n, name, path}]. n 은 저장 순번(inputs/01.md 의 1), name 은 올린 이름 (job.json 의 files).

    inputs/ 가 심볼릭 링크이거나 밖을 가리키는 파일은 건너뛴다. 새 작업·폴더는 만들지 않는다 (읽기만).
    """
    d = job_dir / INPUTS_DIR
    if d.is_symlink() or not d.is_dir():
        return []
    root = d.resolve()
    names = (read_json(job_dir / "job.json") or {}).get("files", [])
    out = []
    for p in input_files(job_dir):
        stem = p.stem
        if not stem.isdigit() or p.resolve().parent != root:
            continue
        n = int(stem)
        shown = names[n - 1] if 1 <= n <= len(names) and isinstance(names[n - 1], str) and names[n - 1] else p.name
        out.append({"n": n, "name": shown, "path": p})
    return out


def continue_form(job_dir: Path) -> dict:
    """이어서 만들기로 문서 화면을 채울 값: 주제(문서에서 자동으로 정한 주제는 뺀다), 분량, 파일 {n, name, size}. 영상·목차·대본·크레딧 기록은 담지 않는다."""
    meta = read_json(job_dir / "job.json") or {}
    topic = "" if meta.get("topic_auto") else meta.get("topic")
    minutes = meta.get("minutes")
    return {
        "topic": topic if isinstance(topic, str) else "",
        "minutes": minutes if isinstance(minutes, int) and not isinstance(minutes, bool) else None,
        "files": [{"n": f["n"], "name": f["name"], "size": f["path"].stat().st_size} for f in continue_inputs(job_dir)],
    }


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def continued_meta(prev_dir: Path, new_dir: Path) -> dict:
    """이어 만들기로 새 작업을 만들 때 job.json 에 더할 값: {"continued_from": 이전 작업 id, "new_files": [새 파일의 저장 번호]}.
    이전 작업 inputs/ 의 sha256 집합에 없는 파일이 새 파일이다 (이름·순서가 바뀌거나 같은 파일을 다시 올려도 내용으로 판정)."""
    old = {_sha(f["path"]) for f in continue_inputs(prev_dir)}
    new = [int(p.stem) for p in input_files(new_dir) if p.stem.isdigit() and _sha(p) not in old]
    return {"continued_from": prev_dir.name, "new_files": new}


# ---------------------------------------------------------------- 1부: 문서 → 목차 (확인 대기에서 멈춘다)


def derive_topic(sources: dict, names: list[str]) -> str:
    """주제를 비워 두었을 때 문서에서 정한다 (파이프라인은 주제가 꼭 있어야 한다).

    첫 문서의 맨 위 제목(heading 경로의 첫 부분) → 첫 조각의 첫 줄 → 첫 파일 이름 순서.
    웹은 mock 이라 AI 를 부르지 않는다. real 이면 Claude 가 이 주제와 문서를 함께 읽고 강의 제목을 정한다.
    """
    for src in sources.get("sources", []):
        for chunk in src.get("chunks", []):
            if chunk.get("heading"):
                return _short(chunk["heading"].split(" > ")[0])
    for src in sources.get("sources", []):
        for chunk in src.get("chunks", []):
            line = next((ln for ln in chunk.get("text", "").splitlines() if ln.strip("#>*-_ \t")), "")
            if line:
                return _short(line.strip("#>*-_ \t"))
    return _short(Path(names[0]).stem) if names else "강의"


def cap_title(text: str, limit: int = TITLE_MAX_CHARS) -> str:
    """새 목차 제목·작업 이름의 보조 상한: 공백 포함 limit 자 이내로, 낱말 중간에서 자르지 않고 마지막 공백에서 자른다
    (공백이 없는 긴 낱말 하나뿐이면 limit 자에서 자른다). 이미 만든 작업의 이름에는 쓰지 않는다 (새 작업의 do_outline 에서만)."""
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    head = text[:limit]
    if text[limit] != " ":  # 낱말 중간이면 마지막 공백까지만 (공백이 없으면 limit 자에서 그대로)
        cut = head.rfind(" ")
        if cut > 0:
            head = head[:cut]
    return head.rstrip(" ,.;:·-—") or text[:limit]


def _short(text: str) -> str:
    text = " ".join(text.replace("*", "").replace("`", "").split())
    return text[:TOPIC_AUTO_MAX_LEN] or "강의"


def read_scanned_pdfs(job_dir: Path, names: list[str], on_progress: ProgressFn, reader: PdfReader) -> tuple[bool, list[str]]:
    """글자 없는 PDF(저장 이름 names)를 순서대로 AI 로 읽어 src/read/<sha>.json 을 만든다. (새로 읽은 것이 있는가, 합계 상한 때문에 읽지 않은 이름).

    실패하면 read_failed (상세 원인은 로그에도 종류만), 오늘 한도가 찼으면 read_limit_exceeded. 자동 재호출은 없다 (같은 파일을 다시 올리면 partial 에서 이어 읽는다).
    진행은 on_progress("read", "running", {pages_done, pages_total}) 로만 알린다 (숫자만).
    """
    try:
        llm = reader.llm()
    except ApiError:
        return False, []  # 키가 없다: 읽지 않는다 (호출 0회)
    left, skipped, did = READ_JOB_PAGES, [], False
    for name in names:
        pdf = job_dir / INPUTS_DIR / name
        if pdf.parent != job_dir / INPUTS_DIR or not pdf.is_file() or pdf.is_symlink():
            continue
        if left <= 0:
            skipped.append(name)
            continue
        allowed, daily = left, reader.daily_left()
        if daily is not None:
            if daily <= 0:
                raise ApiError("read_limit_exceeded")
            allowed = min(allowed, daily)
        seen: list[int] = []  # 첫 호출의 쪽 수는 이미 읽어 둔 것(이어받기·저장된 결과)이라 세지 않는다

        def progress(done: int, total: int) -> None:
            if seen:
                reader.add_pages(done - seen[-1])
            seen.append(done)
            on_progress("read", "running", {"pages_done": done, "pages_total": total})

        try:
            out = page_reader.read_pdf_pages(pdf, job_dir / SOURCES_DIR / "read", llm, on_progress=progress, max_pages=allowed)
        except ApiError:
            raise
        except Exception as e:  # noqa: BLE001  (호출 오류·시간 초과·쪽 번호 불일치·잘림 모두 같은 쉬운 오류로. 상세는 응답·로그에 싣지 않는다)
            log.warning("pdf read failed: %s", type(e).__name__)
            raise ApiError("read_failed") from None
        left -= len(out["pages"])
        did = True
    return did, skipped


OUTLINE_AI_RETRIES = 2  # 호출 실패·형식 오류 뒤 다시 시도하는 횟수 (처음 1회 + 2회 = 최대 3번)
OUTLINE_RETRY_WAIT_SEC = 1.5  # 다시 시도 사이에 잠깐 쉰다 (일시적인 오류가 지나가게)


def ai_outline(job_dir: Path, outline_llm: Callable[[], tuple[object, str]], **kw) -> tuple[dict | None, bool]:
    """Claude 로 목차(와 추천 제목)를 만든다. (목차, 규칙 목차로 대신했는가). 목차가 None 이면 부르는 쪽이 규칙 목차를 만든다.

    - 키가 없다 (호출 0회): (None, True). 규칙 목차로 대신하고 화면에 알린다 (outline_ai_fallback).
    - 호출이 실패하거나 응답이 목차 형식이 아니면 OUTLINE_AI_RETRIES 회 더 시도한다. 그래도 안 되면 규칙 목차로 조용히 대신하지 않고
      ApiError("outline_failed") 로 작업을 오류 처리한다 ("목차를 만들지 못했어요. 잠시 뒤 다시 시도해 주세요").
    - 입력이 상한(LLM_OUTLINE_MAX_INPUT_CHARS)을 넘으면 호출 전에 멈춰 같은 오류 (자료 합계 상한이 있어 보통은 닿지 않는다. 규칙 목차로 넘어가지 않는다).
    호출 사용량은 ClaudeLLM 이 cost_log 에 남긴다.
    """
    try:
        llm, label = outline_llm()
    except ApiError:  # 키가 없다 (호출 0회): 규칙 목차로 대신하되 목차 화면에 알린다 (outline_ai_fallback). 예전에는 조용히 규칙으로만 갔다
        log.warning("ai outline skipped (no usable api key): rule outline used")
        return None, True
    out_dir = job_dir / OUTLINE_DIR
    for attempt in range(1 + OUTLINE_AI_RETRIES):
        try:
            return run_outline(out_dir=out_dir, llm=llm, model_label=label, yes=True, say=lambda _m: None, **kw), False
        except (OutlineGenError, LLMError) as e:
            log.warning("ai outline failed (attempt %d/%d): %s", attempt + 1, 1 + OUTLINE_AI_RETRIES, type(e).__name__)
            shutil.rmtree(out_dir, ignore_errors=True)  # 실패 기록(errors.json)만 있다 (다시 시도할 때 새로 만든다)
            if attempt < OUTLINE_AI_RETRIES:
                time.sleep(OUTLINE_RETRY_WAIT_SEC)
        except OutlineLimitError:
            log.warning("ai outline input over the limit: not sent")
            shutil.rmtree(out_dir, ignore_errors=True)
            break
    raise ApiError("outline_failed")


def run_until_review(job_dir: Path, on_progress: ProgressFn, reader: PdfReader | None = None,
                     outline_llm: Callable[[], tuple[object, str]] | None = None) -> None:  # fmt: skip
    meta = read_json(job_dir / "job.json") or {}
    st = _Status(job_dir)
    files = input_files(job_dir)
    sources_path = job_dir / SOURCES_DIR / "sources.json"

    def do_sources() -> dict:
        if not files:
            return {}
        write_sources(files, job_dir / SOURCES_DIR, root=job_dir)
        data = read_json(sources_path) or {}
        scanned_names = [w.get("file", "") for w in data.get("warnings", []) if w.get("code") == SCANNED_CODE]
        if reader is not None and scanned_names:  # 자동 모드에서만: 글자 없는 PDF 를 읽은 뒤 자료를 다시 만든다 (없으면 아래는 예전 그대로)
            did, skipped = read_scanned_pdfs(job_dir, scanned_names, on_progress, reader)
            if did:
                on_progress("sources", "running", {})
                write_sources(files, job_dir / SOURCES_DIR, root=job_dir)
                data = read_json(sources_path) or {}
                if skipped:
                    data["warnings"] = [*data.get("warnings", []), *({"code": "pdf_pages_truncated", "file": n, "source": None,
                                                                      "detail": f"한 작업에서 읽는 {READ_JOB_PAGES}쪽 상한이 차서 읽지 않음"} for n in skipped)]
                    sources_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if not data.get("sources"):  # 읽을 글이 하나도 없으면 주제만으로 만들지 않고 멈춘다 (올린 문서가 조용히 무시되지 않게)
            scanned = any(w.get("code") == SCANNED_CODE for w in data.get("warnings", []))
            raise ApiError("pdf_scanned" if scanned else "sources_empty")  # 스캔본이면 화면이 OCR 안내를 띄운다
        return {"warning_count": len(data.get("warnings", []))}

    def do_outline() -> dict:
        topic = meta.get("topic") or derive_topic(read_json(sources_path) or {}, meta.get("files", []))
        outline, fell_back = None, False
        if outline_llm is not None:  # 목차를 Claude 로 (실제 AI 모드 서버. WEB_OUTLINE_AI=0 이면 끔). 키가 없을 때만 아래 규칙 목차로 대신하고, 호출이 계속 실패하면 오류
            outline, fell_back = ai_outline(job_dir, outline_llm, topic=topic, sources_path=sources_path if files else None,
                                            audience=meta.get("audience") or None, minutes=meta["minutes"],
                                            topic_given=bool(meta.get("topic")))  # fmt: skip  # 주제 칸을 비웠으면 Claude 가 제목까지 정한다
        if outline is None:
            outline = run_outline(
                topic=topic, out_dir=job_dir / OUTLINE_DIR, sources_path=sources_path if files else None,
                audience=meta.get("audience") or None, minutes=meta["minutes"], llm=None, say=lambda _m: None,
                follow_headings=True,  # Markdown ## 제목 순서로 섹션 (PDF·TXT·제목 없는 문서는 예전 mock 그대로)
            )  # fmt: skip
        sources_for_title = sources_path if files else None
        title = outline.get("title")
        if isinstance(title, str) and cap_title(title) != title:  # 새 작업만: 제목이 20자를 넘으면 낱말 경계에서 줄여 다시 쓴다 (아직 아무도 고치기 전이라 해시가 어긋나지 않는다)
            outline = {**outline, "title": cap_title(title)}
            write_outline(outline, job_dir / OUTLINE_DIR, load_sources(sources_for_title))
        if not meta.get("topic"):  # 주제를 비워 두었으면 정한 주제와 목차 제목을 작업 이름으로 남긴다
            with title_number.LOCK:  # 이어서 만든 작업이면 목차 제목으로 덮어쓴 이름에도 번호를 다시 붙인다 (처음 영상은 그대로)
                write_json_atomic(job_dir / "job.json", {**meta, "topic": topic, "topic_auto": True,
                                                         "display_name": cap_title(outline.get("title") or topic) or "강의"})  # fmt: skip
                if meta.get("continued_from"):
                    title_number.renumber_in_place(JobStore(job_dir.parent), job_dir, meta.get("owner"))
        if outline_llm is not None:  # AI 목차를 켠 서버만: 규칙 목차로 대신했으면 목차 화면에 한 줄 알린다 (다시 돌릴 때를 위해 아니면 지운다)
            now = read_json(job_dir / "job.json") or {}
            if bool(now.get("outline_ai_fallback")) != fell_back:
                write_json_atomic(job_dir / "job.json", {**{k: v for k, v in now.items() if k != "outline_ai_fallback"}, **({"outline_ai_fallback": True} if fell_back else {})})
        return {"warning_count": len(outline.get("warnings", []))}

    on_progress("sources", "running", {})
    st.run("sources", do_sources)
    on_progress("outline", "running", {})
    st.run("outline", do_outline)  # 끝나면 전체 state 가 review 가 된다


# ---------------------------------------------------------------- 2부: 승인 → 영상과 PPT


def claim_review(job_dir: Path) -> None:
    """승인 요청을 하나만 받는다: review 대기 중이면 review 단계를 running 으로 바꾼다 (호출하는 쪽이 잠금을 잡는다)."""
    st = _Status(job_dir)
    if st.data.get("state") != "review":
        raise ApiError("not_in_review")
    st.update("review", state="running", started_at=now_iso(), finished_at=None, error=None)


def reset_for_retry(job_dir: Path) -> str:
    """실패한 문서 작업을 다시 시도하려고 status.json 을 되돌린다 (호출하는 쪽이 잠금을 잡고, 실패하면 원래 status.json 으로 되돌린다).

    "outline": 자료·목차 단계가 끝나지 못했다. 그 단계부터 다시 돌린다 (사람이 고친 목차는 아직 없다: 확인 전이므로 목차 폴더는 지운다).
    "review": 목차는 만들어졌다. 확인 대기(review)로 돌아가 고친 목차를 그대로 두고 다시 승인할 수 있게 한다
      (영상 단계가 끝난 만큼은 video/status.json 의 inputs_key 로 다시 쓴다).
    """
    st = _Status(job_dir)
    stages = st.data["stages"]
    if stages["sources"]["state"] == "done" and stages["outline"]["state"] == "done":
        names, kind = ["review", *VIDEO_STAGES], "review"
    else:
        names, kind = list(STAGES), "outline"
        shutil.rmtree(job_dir / OUTLINE_DIR, ignore_errors=True)  # 이 도구가 만든 폴더 (run_outline 은 outline.md 가 있으면 멈춘다)
    for s in names:
        blank = {k: None for k in d2v.STAGE_KEYS}
        blank.update(state="pending", reused=False)
        stages[s].update(blank)
    st.update(names[0], state="pending")
    return kind


def release_review(job_dir: Path) -> None:
    """시작하지 못했을 때(busy) 되돌린다."""
    _Status(job_dir).update("review", state="pending", started_at=None)


def approve_and_render(job_dir: Path, *, on_progress: ProgressFn, run_video: Callable[..., dict] = o2v.run_outline_to_video,
                       settings: d2v.DeckSettings | None = None, real: dict | None = None) -> None:  # fmt: skip
    """승인하고 영상과 PPT 를 만든다. real 이 없으면 항상 mock (기존 승인).
    real(api/real_run.py 가 만든 {voice, max_scenes, max_chars, confirm})가 있을 때만 진짜 Claude·ElevenLabs. yes 는 항상 False 라 파이프라인의 확인(confirm)을 거친다."""
    st = _Status(job_dir)
    sources_path = job_dir / SOURCES_DIR / "sources.json"
    sources_arg = sources_path if sources_path.is_file() else None
    outline_md = job_dir / OUTLINE_DIR / "outline.md"
    def do_review() -> dict:
        apply_md(outline_md, sources_path=sources_arg, approve=True, by=APPROVED_BY)
        return {}

    st.run("review", do_review)

    def emit(stage: str, state: str, info: dict) -> None:
        on_progress(stage, state, info)
        if state == "running" and st.data["stages"][stage]["state"] != "running":
            st.update(stage, state="running", started_at=now_iso(), finished_at=None, error=None)
        elif state == "done":
            st.update(stage, state="done", finished_at=now_iso(), scene_count=info.get("scene_count"), reused=bool(info.get("reused")))
        elif state == "failed":
            st.update(stage, state="failed", finished_at=now_iso(), error=info.get("error"))

    # real 이 없으면 인자가 고정이다: mock, 키 없는 설정, PPT 도 만든다
    modes = {"llm_mode": "mock", "tts_mode": "mock", "voice": None}
    limits: dict = {}
    if real is not None:
        modes = {"llm_mode": "real", "tts_mode": "real", "voice": real["voice"]}
        # allow_length_warning 은 서버가 고정한다 (요청에서 받지 않는다): 길이·문장 길이 위반만 남은 씬은 경고로 통과하고 result 의 length_warnings 에 남는다.
        # 마커 위반 등 다른 위반은 그대로 중단된다. mock 승인에는 이 값을 넘기지 않는다 (기본 False)
        limits = {"max_scenes": real["max_scenes"], "max_chars": real["max_chars"], "confirm": real["confirm"], "allow_length_warning": True}
    run_video(
        job_dir / OUTLINE_DIR / "outline.json", job_dir / VIDEO_DIR, sources_path=sources_arg, **modes, **limits,
        yes=False, dry_run=False, pptx=True, on_progress=emit, say=lambda _m: None, settings=settings,
        **subtitles.run_kwargs(read_json(job_dir / "job.json") or {}, real=real is not None),  # 목차 확인에서 고른 자막. real 이면 job.json 과 상관없이 burn 고정
        **({"glossary": job_dir / GLOSSARY_FILE} if (job_dir / GLOSSARY_FILE).is_file() else {}),  # 업로드 때 복사한 계정 용어집 (없으면 인자가 예전과 같다)
    )  # fmt: skip


# ---------------------------------------------------------------- 진짜 실행의 예상 (api/real_run.py 가 부른다)


def review_digest(job_dir: Path) -> str:
    """확인 대기 중인 입력의 지문: outline.md, outline.json, sources.json 의 바이트. 목차를 고치면 달라진다."""
    h = hashlib.sha256()
    h.update(f"subtitles={subtitles.REAL}".encode())  # 진짜 실행이 쓰는 고정 자막 (estimate 와 approve 가 같은 값을 본다)
    for path in (job_dir / OUTLINE_DIR / "outline.md", job_dir / OUTLINE_DIR / "outline.json", job_dir / SOURCES_DIR / "sources.json"):
        h.update(path.name.encode())
        if path.is_file() and not path.is_symlink():
            h.update(path.read_bytes())
    return h.hexdigest()


def estimate_for_review(job_dir: Path, *, run_video: Callable[..., dict], settings: d2v.DeckSettings, voice: str,
                        max_scenes: int, max_chars: int) -> dict:  # fmt: skip
    """승인 전(review) 목차의 진짜 실행 예상. 승인된 목차만 dry-run 이 받으므로 임시 폴더에 복사해 거기서만 승인한다.
    작업 폴더에는 쓰지 않고 외부 호출은 0회다 (dry_run 은 provider 를 만들기 전에 끝난다)."""
    src = job_dir / OUTLINE_DIR
    sources = job_dir / SOURCES_DIR / "sources.json"
    with tempfile.TemporaryDirectory(prefix="real-estimate-") as tmp_name:
        tmp = Path(tmp_name)
        (tmp / OUTLINE_DIR).mkdir()
        for name in ("outline.md", "outline.json"):
            if (src / name).is_file() and not (src / name).is_symlink():
                shutil.copyfile(src / name, tmp / OUTLINE_DIR / name)
        sources_arg = None
        if sources.is_file() and not sources.is_symlink():
            (tmp / SOURCES_DIR).mkdir()
            sources_arg = tmp / SOURCES_DIR / "sources.json"
            shutil.copyfile(sources, sources_arg)
        try:
            apply_md(tmp / OUTLINE_DIR / "outline.md", sources_path=sources_arg, approve=True, by=APPROVED_BY)
        except (ApplyError, OSError):
            raise ApiError("bad_outline") from None
        try:
            res = run_video(
                tmp / OUTLINE_DIR / "outline.json", tmp / VIDEO_DIR, sources_path=sources_arg, llm_mode="real", tts_mode="real", voice=voice,
                max_scenes=max_scenes, max_chars=max_chars, yes=False, dry_run=True, pptx=True, say=lambda _m: None, settings=settings,
                **subtitles.run_kwargs({}, real=True),
            )  # fmt: skip
        except (ScenesGenError, ScenesInputError):
            raise ApiError("scenes_gen_failed") from None  # 원인 메시지(목차 글이 들어갈 수 있다)는 응답에 싣지 않는다
    return res["estimate"]


def precheck_scenes(job_dir: Path) -> None:
    """일반 승인 전에 목차가 장면 구성을 통과하는지 호출 0회로 본다 (임시 폴더에서만 승인). 못 만들면 scenes_gen_failed.
    목차 형식 문제 등 그 밖의 오류는 여기서 판단하지 않는다 (승인 흐름이 예전처럼 처리)."""
    src = job_dir / OUTLINE_DIR
    sources = job_dir / SOURCES_DIR / "sources.json"
    with tempfile.TemporaryDirectory(prefix="scenes-check-") as tmp_name:
        tmp = Path(tmp_name)
        (tmp / OUTLINE_DIR).mkdir()
        for name in ("outline.md", "outline.json"):
            if (src / name).is_file() and not (src / name).is_symlink():
                shutil.copyfile(src / name, tmp / OUTLINE_DIR / name)
        sources_arg = None
        if sources.is_file() and not sources.is_symlink():
            (tmp / SOURCES_DIR).mkdir()
            sources_arg = tmp / SOURCES_DIR / "sources.json"
            shutil.copyfile(sources, sources_arg)
        try:
            apply_md(tmp / OUTLINE_DIR / "outline.md", sources_path=sources_arg, approve=True, by=APPROVED_BY)
            make_scenes(load_context(tmp / OUTLINE_DIR / "outline.json", sources_arg), None)
        except (ScenesGenError, ScenesInputError):
            raise ApiError("scenes_gen_failed") from None
        except (ApplyError, OSError, ValueError, KeyError):
            return


def tts_started(job_dir: Path) -> bool:
    """음성(lecture) 단계에 들어갔는가. 들어간 뒤 실패하면 ElevenLabs 글자를 이미 썼을 수 있어 환불하지 않는다."""
    st = read_json(job_dir / VIDEO_DIR / "status.json") or {}
    return ((st.get("stages") or {}).get("lecture") or {}).get("state") not in (None, "pending")


# ---------------------------------------------------------------- 화면에 보낼 것


# sources.json 경고 중 화면에 알릴 것 (스캔본 pdf_no_text 는 scanned_files 로 따로 알린다)
NOTICE_WARNING_CODES = ("total_chars_truncated", "source_skipped_limit", "empty_source", "file_too_large", "pdf_read_by_ai")
TABLE_MIN_LINES = 2  # '|' 가 두 개 이상 있는 줄이 이만큼 있으면 표가 있는 파일로 본다
TABLE_SUFFIXES = (*MARKDOWN_SUFFIXES, ".txt")


def input_notices(data: dict, original: Callable[[str], str], chunks: dict) -> list[dict]:
    """목차 화면의 "알아 두세요": 문서를 읽을 때 조용히 일어난 일. [{code, files, n?}], 해당 없으면 [].

    files 는 올린 이름 (저장 이름 아님). 원문 조각·경로는 담지 않는다.
    duplicate_source 만 한 쌍씩: files = [제외한 파일, 대신 읽은 파일].
    """
    warnings = data.get("warnings", [])
    kept = {s.get("id"): s.get("file", "") for s in data.get("sources", [])}
    out: list[dict] = []
    for code in NOTICE_WARNING_CODES:
        files = list(dict.fromkeys(original(w.get("file", "")) for w in warnings if w.get("code") == code))
        if files:
            out.append({"code": code, "files": files})
    for w in warnings:
        if w.get("code") == "duplicate_source":
            out.append({"code": "duplicate_source", "files": [original(w.get("file", "")), original(kept.get(w.get("source"), ""))]})
    if chunks:
        out += _outline_notices(Sources(None, None, chunks), original)
    return out


def _outline_notices(sources: Sources, original: Callable[[str], str]) -> list[dict]:
    """목차를 만드는 쪽(outline._heading_groups_with_items)과 같은 함수로 판정한다 (규칙을 복사하지 않는다)."""
    out: list[dict] = []
    files = list(dict.fromkeys(c.file for c in sources.chunks.values()))
    if _heading_groups_with_items(sources) is None:  # 제목 순서 목차를 못 만들어 문장을 순서대로 나누는 길(mock_outline)로 간다
        for f in files:
            if Path(f).suffix.lower() not in MARKDOWN_SUFFIXES:
                continue
            own = {i: c for i, c in sources.chunks.items() if c.file == f}
            if _heading_groups_with_items(replace(sources, chunks=own)) is not None:
                continue  # 이 파일만 보면 제목 순서로 나뉜다 (다른 자료가 섞여 길이 바뀐 경우는 알리지 않는다)
            has_heading = any(c.heading for c in own.values())
            out.append({"code": "outline_single_heading" if has_heading else "outline_no_heading", "files": [original(f)]})
    table = [original(f) for f in files if Path(f).suffix.lower() in TABLE_SUFFIXES
             and sum(ln.count("|") >= 2 for c in sources.chunks.values() if c.file == f for ln in c.text.splitlines()) >= TABLE_MIN_LINES]  # fmt: skip
    if table:
        out.append({"code": "table_pipes", "files": table})
    return out


def length_hint(outline: dict, estimated: int | None = None) -> dict:
    """목차가 고른 분량(한도 = 분량 x 110%)을 넘을 때만 {"length_hint": {...}}, 아니면 {} (응답이 예전과 같다). LLM 호출 없음.
    추천은 업로드 화면과 같은 함수(length_fit.recommend_for_points)에 실제 항목 수를 넣어 얻는다.
    estimated: 업로드 때 글자 수로 어림한 항목 수 (화면이 실제 항목이 더 많으면 그 이유를 보인다). 모르면 None."""
    minutes = outline.get("minutes")
    if not isinstance(minutes, int) or isinstance(minutes, bool):
        return {}
    n = sum(len(sec.get("points", [])) for sec in outline.get("sections", []))
    est, cap = estimate_outline_seconds(n), cap_seconds(minutes)
    if est <= cap:
        return {}
    rec = recommend_for_points(n)
    try:  # 목차를 만들 때 허용하는 개수(목표 ±1)를 넘었는가: 처음 만든 목차는 아니고 사용자가 항목을 늘렸거나 분량을 줄였다는 뜻
        over_budget = n > budget(minutes).points_range[1]
    except OutlineInputError:
        over_budget = False
    return {"length_hint": {"over_budget": over_budget, "estimated_seconds": round(est, 1), "cap_seconds": round(cap, 1), "minutes": minutes, "points": n,
                            "estimated_points": estimated, "recommended_minutes": None if rec["over"] else rec["minutes"], "over": True}}  # fmt: skip


def outline_view(job_dir: Path) -> dict:
    """확인 화면용 목차: 제목, 대상, 분량, 학습 목표, 섹션별 핵심 내용과 출처 이름(파일 + 쪽/줄). 원문 조각은 보내지 않는다."""
    outline = read_json(job_dir / OUTLINE_DIR / "outline.json")
    if outline is None:
        raise ApiError("outline_not_found")
    sources_path = job_dir / SOURCES_DIR / "sources.json"
    chunks = load_sources(sources_path).chunks if sources_path.is_file() else {}
    names = (read_json(job_dir / "job.json") or {}).get("files", [])

    def original(stored: str) -> str:  # 저장 이름("02.pdf")을 올린 사람이 붙인 이름으로
        stem = Path(stored).stem
        return names[int(stem) - 1] if stem.isdigit() and 1 <= int(stem) <= len(names) else stored

    def label(chunk_id: str) -> str:
        chunk = chunks[chunk_id]
        return loc_label(replace(chunk, file=original(chunk.file)))

    warnings = (read_json(sources_path) or {}).get("warnings", []) if sources_path.is_file() else []
    scanned = [original(w.get("file", "")) for w in warnings if w.get("code") == SCANNED_CODE]

    notices = input_notices(read_json(sources_path) or {}, original, chunks)
    meta = read_json(job_dir / "job.json") or {}
    if meta.get("outline_ai_fallback"):  # AI 목차를 켠 서버에서 규칙 목차로 대신한 작업만 (아니면 notices 가 예전과 같다)
        notices = [*notices, {"code": "outline_ai_fallback", "files": []}]
    new_stems = {f"{n:02d}" for n in meta.get("new_files", []) if isinstance(n, int)} if meta.get("continued_from") else None
    is_new_chunk = (lambda cid: Path(chunks[cid].file).stem in new_stems) if new_stems is not None else None  # 이어 만들기 작업만

    def point_row(p: dict) -> dict:
        ids = [i for i in p.get("sources", []) if i in chunks]
        row = {"text": p.get("text", ""), "sources": [label(i) for i in ids]}
        if is_new_chunk:
            row["is_new"] = bool(ids) and all(is_new_chunk(i) for i in ids)  # 인용한 조각이 모두 새 파일일 때만. 일부만이면 표시하지 않는다
            row["sources_new"] = [is_new_chunk(i) for i in ids]
        return row

    sections = [{"title": sec.get("title", ""), "points": [point_row(p) for p in sec.get("points", [])]}
                for sec in outline.get("sections", [])]  # fmt: skip
    extra: dict = {}
    if new_stems is not None:
        cited = {i for sec in outline.get("sections", []) for p in sec.get("points", []) for i in p.get("sources", []) if i in chunks}
        used = {Path(chunks[i].file).stem for i in cited}
        extra = {"new_files": [original(f"{s}.x") for s in sorted(new_stems)],
                 "new_file_unused": [original(f"{s}.x") for s in sorted(new_stems) if s not in used]}  # 새 파일 이름은 올린 이름. 원문·경로·해시는 싣지 않는다
    return {
        "title": outline.get("title", ""), "audience": outline.get("audience", ""), "minutes": outline.get("minutes"),
        "grounding": outline.get("grounding"), "objectives": outline.get("objectives", []), "sections": sections,
        "warning_count": len(outline.get("warnings", [])), "approved": (outline.get("review") or {}).get("status") == "approved",
        "scanned_files": scanned,  # 스캔본으로 보여 목차에 쓰지 못한 PDF (화면이 OCR 안내를 띄운다)
        "notices": notices,  # 입력 처리 중 조용히 일어난 일 [{code, files, n?}] (문구는 화면이 만든다). 해당 없으면 빈 배열
        **extra,
        **length_hint(outline, estimated_points(load_sources(sources_path)) if chunks else None),
    }  # fmt: skip


def result_summary(job_id: str, job_dir: Path) -> dict | None:
    """video_result.json 에서 숫자·코드와 강의별 섹션 이름만 (deck 흐름의 result_summary 와 같은 규칙)."""
    res = read_json(job_dir / VIDEO_DIR / "video_result.json")
    if res is None:
        return None
    st = res.get("stages", {})
    lectures = [{
        "n": i, "duration_sec": lec.get("duration_sec"), "scene_count": len(lec.get("scenes", [])),
        "section_count": len(lec.get("sections", [])), "sections": clean_sections(lec.get("sections")),
        "templates": [s.get("template") for s in lec.get("scenes", [])], "warning_count": lec.get("warning_count"),
        "video_url": f"/api/jobs/{job_id}/lectures/{i}/video",
    } for i, lec in enumerate(res.get("lectures", []), 1)]  # fmt: skip
    pptx = res.get("pptx") or {}
    return {
        "scene_count": st.get("scenes", {}).get("scene_count"),
        "point_count": st.get("scenes", {}).get("points"),
        "warning_count": st.get("scenes", {}).get("warning_count"),
        "templates": st.get("scenes", {}).get("templates"),
        "lecture_count": len(lectures),
        "total_duration_sec": res.get("total_duration_sec"),
        "mode": {"llm": res.get("calls", {}).get("llm", {}).get("mode"), "tts": res.get("calls", {}).get("tts", {}).get("mode")},
        "elapsed_sec": res.get("elapsed_sec"),
        "pptx": {"slides": pptx.get("slides"), "url": f"/api/jobs/{job_id}/deck.pptx"} if pptx else None,
        "lectures": lectures,
    }  # fmt: skip


def pptx_file(job_dir: Path) -> Path:
    path = job_dir / VIDEO_DIR / o2v.PPTX_NAME
    video_dir = job_dir / VIDEO_DIR
    if video_dir.is_symlink() or path.is_symlink() or not path.is_file():
        raise ApiError("pptx_not_found")
    return path

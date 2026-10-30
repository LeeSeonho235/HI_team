"""웹의 대본 수정 (씬 하나): 편집 화면 열기, 검사, 저장하고 그 씬만 다시 만들기. 설계: docs/Architecture.md 11-6, 계약: docs/scene_edit/README.md

- 흐름 A(PPT로 만든 영상)와 흐름 B(문서로 만든 영상) 모두 고칠 수 있다. B 는 <작업>/video 가 결과 폴더이고 폴더·결과 파일 이름이 다르다 (edit_scene.LAYOUT_DOC).
  B 의 video/status.json·video_result.json 은 edit_scene 이, 작업 폴더의 status.json(edit 필드)은 이 모듈이 쓴다 (서로 덮어쓰지 않는다).
- 진짜 음성 결과는 edit_scene.load_result_dir 가 거절하는 것(real_edit_not_supported)을 그대로 쓴다. 웹은 항상 mock 이다.
- 대본 본문은 view() 의 응답에서만 나간다. 검사 응답에는 숫자와 kind 만, 작업 상태(edit)에는 state·scene·error 만 있다.
- 고치면 scenes.json 의 대본만 바뀐다. 화면 글(bullets)은 그대로다. 흐름 B 는 성공 직후 PPT 받기 파일(deck.pptx)을 같은 장면으로 다시 내보낸다
  (노트만 새 대본, 외부 호출 없음). 실패해도 수정은 성공이고 video_result.json 의 pptx 에 코드만 남는다 (pptx.stale, pptx.error).
"""

import json
import logging
import os
import re
from pathlib import Path

from api.doc_flow import VIDEO_DIR
from api.jobs import EDIT_PENDING_NAME, FLOW_DOC, KIND_EXAMPLE, JobManager, JobStore, now_iso, read_json, write_json_atomic
from api.uploads import ApiError
from pipeline import edit_scene as es
from pipeline.outline_to_video import PPTX_NAME
from pipeline.scenes_to_pptx import build_pptx
from pipeline.script_gen import LENGTH_TOLERANCE, MAX_SENTENCE_CHARS

log = logging.getLogger("api.scene_edit")

MAX_BODY_BYTES = es.MAX_SCRIPT_BYTES + 1024  # JSON 따옴표와 이스케이프 여유
LIMITS = {"length_tolerance": LENGTH_TOLERANCE, "max_length_ratio": es.MAX_LENGTH_RATIO, "sentence_max_chars": MAX_SENTENCE_CHARS}
REASONS = ("not_done", "real_edit_not_supported", "flow_not_supported")  # flow_not_supported 는 지금 돌려주지 않는다 (코드만 남겨 둔다)
PPTX_ERROR = "pptx_failed"


def target(store: JobStore, job_dir: Path) -> tuple[Path, es.Layout]:
    """edit_scene 에 줄 결과 폴더와 레이아웃: 흐름 A 는 작업 폴더, 흐름 B 는 <작업>/video."""
    if store.flow(job_dir) == FLOW_DOC:
        return job_dir / VIDEO_DIR, es.LAYOUT_DOC
    return job_dir, es.LAYOUT_DECK


def parse_script(raw: bytes) -> str:
    """요청 본문 {"script": 문자열}. 크기 초과는 script_too_large, 그 밖의 모양 오류는 bad_request."""
    if len(raw) > MAX_BODY_BYTES:
        raise ApiError("script_too_large")
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ApiError("bad_request") from None
    if not isinstance(body, dict) or set(body) != {"script"} or not isinstance(body["script"], str):
        raise ApiError("bad_request")  # script 외의 필드(llm, tts 등)는 무시하지 않고 거절
    if len(body["script"].encode("utf-8")) > es.MAX_SCRIPT_BYTES:
        raise ApiError("script_too_large")
    return body["script"].strip()


def editing(status: dict) -> bool:
    return (status.get("edit") or {}).get("state") == "running"


def reason(store: JobStore, job_dir: Path) -> str | None:
    """고칠 수 없는 이유 코드, 고칠 수 있으면 None. 우선순위: 예시 > 완료 여부 > 진짜 음성."""
    st = store.status(job_dir)
    if store.kind(job_dir) == KIND_EXAMPLE:
        return "real_edit_not_supported"  # 예시는 진짜 음성 결과만 등록하고 대본 폴더도 복사하지 않는다
    if st.get("state") != "done" and not editing(st):
        return "not_done"  # 흐름 B 의 목차 확인 대기(review)와 승인 뒤 만드는 중(running)도 여기다
    out, layout = target(store, job_dir)
    result = read_json(out / layout.result)
    if result is None and store.flow(job_dir) == FLOW_DOC:
        return "not_done"  # 상태가 done 이 된 직후 video_result.json 이 쓰이기 전
    models = (result or {}).get("models") or {}
    if models.get("tts") != "mock":
        return "real_edit_not_supported"
    return None


def require_editable(store: JobStore, job_dir: Path) -> None:
    code = reason(store, job_dir)
    if code:
        raise ApiError(code)


def _scene_files(store: JobStore, job_dir: Path) -> tuple[es.ResultDir, list[dict], list[dict]]:
    """scenes.json 과 scenes_input.json 의 씬. 모양이 어긋나면 edit_scene 과 같은 이유로 거절 (결과가 깨진 작업)."""
    out, layout = target(store, job_dir)
    if out != job_dir and not es._inside(out, job_dir, is_dir=True):
        raise ApiError("not_done")
    rd = es.ResultDir(out, layout)
    for d in (rd.scenes_dir, rd.script_dir, rd.lecture_dir):
        if not es._inside(d, out, is_dir=True):
            raise ApiError("not_done")
    for f in (rd.scenes_input, rd.scenes, rd.lectures):
        if not es._inside(f, out, is_dir=False):
            raise ApiError("not_done")
    scenes = read_json(rd.scenes) or {}
    scenes_in = read_json(rd.scenes_input) or {}
    cur, cur_in = scenes.get("scenes"), scenes_in.get("scenes")
    if not isinstance(cur, list) or not isinstance(cur_in, list) or len(cur) != len(cur_in) or not cur:
        raise ApiError("not_done")
    return rd, cur, cur_in


def items_of(scene: dict) -> list[str]:
    """강조 항목 이름: e1, e2 … 순서. 그림이 있는 화면은 첫 항목이 "그림"."""
    return [*(["그림"] if scene.get("image") else []), *(str(b) for b in scene.get("bullets", []))]


def _cues(rd: es.ResultDir, entry: dict) -> list[dict]:
    folder = entry.get("dir")
    if not isinstance(folder, str) or "/" not in folder or ".." in folder:
        return []
    path = rd.lecture_dir / folder / "result.json"
    if not es._inside(path, rd.out, is_dir=False):
        return []
    out = []
    for c in (read_json(path) or {}).get("cues", []):
        if isinstance(c, dict) and isinstance(c.get("target"), str) and isinstance(c.get("t"), int | float):
            out.append({"marker": c["target"], "t": c["t"]})
    return out


def view(job_id: str, store: JobStore) -> dict:
    """편집 화면을 여는 응답 (docs/scene_edit/sample_scenes.json 모양). 대본 본문이 나가는 유일한 곳이다."""
    job_dir = store.job_dir(job_id)
    code = reason(store, job_dir)
    if code:
        return {"job_id": job_id, "editable": False, "reason": code, "lectures": [], "scenes": [],
                "edits": {"count": 0, "history": []}, "limits": LIMITS}  # fmt: skip
    rd, cur, cur_in = _scene_files(store, job_dir)
    original = (read_json(rd.original) or {}).get("scenes") if rd.original.is_file() and not rd.original.is_symlink() else None
    if not isinstance(original, list) or len(original) != len(cur):
        original = cur
    lectures, where = [], {}  # where: 씬 번호 → (강의 번호, 강의 안 시작 초, 씬 항목)
    for n, lec in enumerate((read_json(rd.lectures) or {}).get("lectures", []), 1):
        lectures.append({"n": n, "video_url": f"/api/jobs/{job_id}/lectures/{n}/video", "duration_sec": lec.get("duration_sec")})
        t = 0.0
        for entry in lec.get("scenes", []):
            where[entry.get("scene")] = (n, round(t, 3), entry)
            t += entry.get("duration_sec") or 0
    scenes = []
    for i, (scene, scene_in) in enumerate(zip(cur, cur_in, strict=True), 1):
        n_lec, start, entry = where.get(i, (1, 0.0, {}))
        script, first = scene.get("script", ""), original[i - 1].get("script", "")
        scenes.append({
            "n": i, "lecture": n_lec, "title": scene.get("title", ""), "template": scene.get("template"), "items": items_of(scene),
            "script": script, "original_script": first, "edited": script != first, "chars": es._clean_chars(script),
            "target_chars": scene_in.get("target_chars"), "start_sec": start, "duration_sec": entry.get("duration_sec"),
            "cues": _cues(rd, entry),
        })  # fmt: skip
    history = [{k: e.get(k) for k in ("n", "scene", "before_chars", "after_chars", "rendered_scenes", "state", "finished_at")}
               for e in (read_json(rd.history) or {}).get("edits", []) if e.get("state") == "done"] if rd.history.is_file() else []
    return {"job_id": job_id, "editable": True, "reason": None, "lectures": lectures, "scenes": scenes,
            "edits": {"count": len(history), "history": history}, "limits": LIMITS}  # fmt: skip


def check(job_id: str, n: str, script: str, store: JobStore) -> dict:
    """[검사]: 저장하지 않는다. 숫자와 kind 만 돌려준다 (대본 문장은 없다)."""
    job_dir = store.job_dir(job_id)
    require_editable(store, job_dir)
    _, cur, cur_in = _scene_files(store, job_dir)
    scene, scene_in = pick(n, cur, cur_in)
    if not script:
        return {"ok": False, "changed": script != scene["script"], "chars": 0, "target_chars": scene_in["target_chars"],
                "errors": [{"kind": "empty_script"}], "warnings": []}  # fmt: skip
    checked = es.check_script(script, scene_in, scene)
    return {
        "ok": not checked["hard"], "changed": script != scene["script"], "chars": es._clean_chars(script) or 0,
        "target_chars": scene_in["target_chars"], "errors": [v.as_dict() for v in checked["hard"]],
        "warnings": [v.as_dict() for v in checked["warnings"]],
    }  # fmt: skip


def pick(n: str, cur: list[dict], cur_in: list[dict]) -> tuple[dict, dict]:
    if not isinstance(n, str) or not re.fullmatch(r"[0-9]{1,3}", n) or not 1 <= int(n) <= len(cur):  # isdigit() 는 "٣" 같은 숫자도 받는다
        raise ApiError("scene_out_of_range")
    return cur[int(n) - 1], cur_in[int(n) - 1]


def start_edit(job_id: str, n: str, script: str, manager: JobManager) -> dict:
    """검사에 통과하면 202 를 위한 응답. 호출하는 쪽이 같은 작업의 목차 저장·다른 수정과 겹치지 않게 잠금을 잡는다."""
    store = manager.store
    job_dir = store.job_dir(job_id)
    require_editable(store, job_dir)
    if editing(store.status(job_dir)) or manager.is_active(job_id):
        raise ApiError("edit_busy")
    _, cur, cur_in = _scene_files(store, job_dir)
    scene, scene_in = pick(n, cur, cur_in)
    checked = es.check_script(script, scene_in, scene) if script else {"hard": [True]}
    if checked["hard"]:
        raise ApiError("script_invalid")
    if script == scene["script"]:  # 바뀐 게 없으면 다시 만들지 않는다
        return {"job_id": job_id, "state": "done", "changed": False}
    saved = store.start_edit_record(job_dir, int(n))

    def work(d: Path, _on_progress) -> None:  # noqa: ANN001
        out, layout = target(store, d)
        extra = {"layout": layout} if layout is not es.LAYOUT_DECK else {}  # 흐름 A 는 지금과 같은 호출
        try:
            manager.edit_fn(out, int(n), {"script": script}, say=lambda _m: None, **extra)
        except Exception as e:  # noqa: BLE001  (실패해도 영상은 고치기 전 그대로다. 메시지는 남기지 않는다)
            code = getattr(e, "code", None)
            store.finish_edit_failed(d, saved, code if isinstance(code, str) else "unexpected_error")
            log.warning("job %s scene edit failed: %s", job_id, type(e).__name__)
        else:
            if layout is es.LAYOUT_DOC:
                refresh_pptx(out)
            store.finish_edit_ok(d)

    try:
        manager.start(job_id, work)  # 렌더 슬롯 하나를 쓴다 (가득 차면 busy)
    except ApiError:  # 슬롯이 없으면 아무 일도 없었던 것으로 (기록과 백업을 되돌린다)
        write_json_atomic(job_dir / "status.json", saved)
        (job_dir / EDIT_PENDING_NAME).unlink(missing_ok=True)
        raise
    log.info("job %s scene %s edit started at %s", job_id, n, now_iso())
    return {"job_id": job_id, "state": "running"}


def refresh_pptx(video_dir: Path) -> None:
    """흐름 B: 고친 대본으로 deck.pptx 를 다시 내보낸다 (슬라이드 노트만 달라진다). 실패해도 수정은 성공이다.

    임시 파일에 만든 뒤 교체하므로 실패하면 옛 deck.pptx 가 그대로 남는다. 실패는 video_result.json 의 pptx 에 코드만 남긴다.
    PPT 를 만들지 않은 결과(video_result 에 pptx 가 없음)는 건드리지 않는다.
    """
    result_path = video_dir / es.LAYOUT_DOC.result
    result = read_json(result_path)
    pptx = (result or {}).get("pptx")
    if not isinstance(pptx, dict):
        return
    final, tmp = video_dir / PPTX_NAME, video_dir / f"{PPTX_NAME}.tmp"
    try:
        scenes = (read_json(video_dir / es.LAYOUT_DOC.script / "scenes.json") or {}).get("scenes")
        info = build_pptx(scenes, tmp)
        os.replace(tmp, final)
    except Exception as e:  # noqa: BLE001  (메시지에 대본이 섞일 수 있어 남기지 않는다)
        tmp.unlink(missing_ok=True)
        log.warning("scene edit pptx refresh failed: %s", type(e).__name__)
        result["pptx"] = {**pptx, "stale": True, "error": PPTX_ERROR}
    else:
        result["pptx"] = {"file": PPTX_NAME, **{k: info[k] for k in ("slides", "templates", "font", "shrunk", "unfit")}}
    try:
        write_json_atomic(result_path, result)
    except OSError:
        log.warning("scene edit pptx result write failed")


def edit_view(status: dict) -> dict | None:
    """GET /api/jobs/{id} 의 edit 필드: state, scene, error 만."""
    edit = status.get("edit")
    if not isinstance(edit, dict) or edit.get("state") not in ("running", "done", "failed"):
        return None
    return {"state": edit["state"], "scene": edit.get("scene"), "error": edit.get("error")}

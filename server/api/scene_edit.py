"""웹의 대본 수정 (씬 하나): 편집 화면 열기, 검사, 저장하고 그 씬만 다시 만들기. 설계: docs/Architecture.md 11-6, 계약: docs/scene_edit/README.md

- 흐름 A(PPT로 만든 영상)와 흐름 B(문서로 만든 영상) 모두 고칠 수 있다. B 는 <작업>/video 가 결과 폴더이고 폴더·결과 파일 이름이 다르다 (edit_scene.LAYOUT_DOC).
  B 의 video/status.json·video_result.json 은 edit_scene 이, 작업 폴더의 status.json(edit 필드)은 이 모듈이 쓴다 (서로 덮어쓰지 않는다).
- 진짜 음성 결과는 WEB_REAL_AUTO 가 켜진 서버에서만 고친다 (요청으로는 켤 수 없다). 꺼진 서버, 예시는 real_edit_not_supported.
  켜진 서버: 고친 씬의 새 음성 글자를 서버가 계산해 하루 카운터에 그만큼 예약하고(한도를 넘으면 호출 0회), 음성 전에 실패하면 환불하고
  음성 뒤 실패나 서버 재시작은 환불하지 않는다. 한 번에 새로 부를 글자(REAL_EDIT_MAX_CHARS)와 작업당 횟수(REAL_EDIT_MAX_COUNT)에도 상한이 있다.
- 대본 본문은 view() 의 응답에서만 나간다. 검사 응답에는 숫자와 kind 만, 작업 상태(edit)에는 state·scene·error 만 있다.
- 고치면 scenes.json 의 대본만 바뀐다. 화면 글(bullets)은 그대로다. 흐름 B 는 성공 직후 PPT 받기 파일(deck.pptx)을 같은 장면으로 다시 내보낸다
  (노트만 새 대본, 외부 호출 없음). 실패해도 수정은 성공이고 video_result.json 의 pptx 에 코드만 남는다 (pptx.stale, pptx.error).
"""

import json
import logging
import os
import re
import uuid
from pathlib import Path

from api import assist_undo, real_run, scene_text
from api.doc_flow import VIDEO_DIR
from api.jobs import EDIT_PENDING_NAME, FLOW_DOC, KIND_EXAMPLE, JobManager, JobStore, now_iso, read_json, write_json_atomic
from api.settings import ApiSettings
from api.uploads import ApiError
from core.config import get_settings
from media.placement import PlacementError, check_placement, scene_placement
from media.subtitles import SubtitleStyleError, check_subtitle, scene_subtitle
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


NO_CUE_FIELD = "no_cue"
_NO_CUE_ID = re.compile(r"e[1-9][0-9]{0,2}")


def split_no_cue(raw: bytes) -> tuple[bytes, list[str] | None]:
    """본문에서 "no_cue"(일부러 강조를 뺀 마커 번호 목록)를 떼어 낸다 -> (나머지 본문, no_cue 또는 None=보내지 않음).
    모양만 본다 (문자열 목록, 겹침 없음, 20개 이하). 그 장면의 번호인지는 저장 검사(check_script)가 본다."""
    if len(raw) > MAX_BODY_BYTES:
        raise ApiError("script_too_large")
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return raw, None  # 모양 오류는 뒤의 parse 가 낸다
    if not isinstance(body, dict) or NO_CUE_FIELD not in body:
        return raw, None
    no_cue = body.pop(NO_CUE_FIELD)
    if (not isinstance(no_cue, list) or len(no_cue) > 20 or len(set(map(str, no_cue))) != len(no_cue)
            or not all(isinstance(x, str) and _NO_CUE_ID.fullmatch(x) for x in no_cue)):  # fmt: skip
        raise ApiError("bad_request")
    return json.dumps(body, ensure_ascii=False).encode("utf-8"), no_cue


def parse_check_body(raw: bytes) -> tuple[str, list[str] | None]:
    """[검사] 본문 {"script": 문자열, "no_cue"?: [...]} -> (대본, no_cue 또는 None)."""
    rest, no_cue = split_no_cue(raw)
    return parse_script(rest), no_cue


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


def reason(store: JobStore, job_dir: Path, real_ok: bool = False) -> str | None:
    """고칠 수 없는 이유 코드, 고칠 수 있으면 None. 우선순위: 예시 > 완료 여부 > 진짜 음성 (real_ok: 자동 모드가 켜진 서버면 진짜 음성도 고친다)."""
    st = store.status(job_dir)
    if store.kind(job_dir) == KIND_EXAMPLE:
        return "real_edit_not_supported"  # 예시는 진짜 음성 결과만 등록하고 대본 폴더도 복사하지 않는다
    if st.get("state") != "done" and not editing(st):
        return "not_done"  # 흐름 B 의 목차 확인 대기(review)와 승인 뒤 만드는 중(running)도 여기다
    out, layout = target(store, job_dir)
    result = read_json(out / layout.result)
    if result is None:
        return "not_done"  # 상태가 done 이 된 직후 결과 파일(deck_result.json, video_result.json)이 쓰이기 전
    models = (result or {}).get("models") or {}
    if models.get("tts") != "mock" and not (real_ok and models.get("tts") == "real"):
        return "real_edit_not_supported"
    return None


def real_voice(store: JobStore, job_dir: Path) -> str | None:
    """진짜 음성 결과의 보이스 ID (mock 이거나 읽을 수 없으면 None). 결과 파일에서만 읽는다."""
    out, layout = target(store, job_dir)
    models = (read_json(out / layout.result) or {}).get("models") or {}
    voice = models.get("voice_id")
    return voice if models.get("tts") == "real" and isinstance(voice, str) and voice.strip() not in ("", "mock") else None


def real_edit_count(rd: es.ResultDir) -> int:
    """이 작업에서 진짜 음성으로 고친 횟수 (history.json 의 기록. 서버가 끊겨 기록 없이 사라진 시도는 못 센다 — 하루 글자 상한이 막는다)."""
    edits = (read_json(rd.history) or {}).get("edits", []) if rd.history.is_file() and not rd.history.is_symlink() else []
    return sum(1 for e in edits if isinstance(e, dict) and e.get("tts_mode") == "real")


def real_preview(rd: es.ResultDir, cur: list[dict], n: int, script: str, voice: str, settings: ApiSettings,
                 usage: real_run.Usage | None) -> dict:  # fmt: skip
    """진짜 음성 수정의 예상 (호출 0회, 키 불필요): 새로 부를 글자와 넘은 상한 코드. 하루 사용량 숫자는 담지 않는다."""
    after = [*cur[: n - 1], {**cur[n - 1], "script": script}, *cur[n:]]
    return plan_preview(rd, es.real_speech_plan(cur, n, script, voice, rd.out, es.scene_lexicon_for(rd, after, {n})), settings, usage)


def plan_preview(rd: es.ResultDir, plan: dict, settings: ApiSettings, usage: real_run.Usage | None) -> dict:
    """음성 글자 계획(lecture.speech_plan, real) -> 새로 부를 글자와 넘은 상한 코드 (대본 수정·읽는 법 수정 공통)."""
    new = plan["new_chars"]
    exceeded = []
    if settings.real_edit_max_count > 0 and real_edit_count(rd) >= settings.real_edit_max_count:  # 0 = 제한 없음
        exceeded.append("edit_count_exceeded")
    scene_limit = get_settings().tts_max_chars  # 씬 하나의 음성 글자 상한 (provider 가 넘으면 보내지 않는다)
    if (settings.real_edit_max_chars > 0 and new > settings.real_edit_max_chars) or any(r["speech_chars"] > scene_limit for r in plan["scenes"] if not r["cached"]):
        exceeded.append("edit_chars_exceeded")
    if usage is not None and settings.real_daily_chars > 0 and usage.used() + new > settings.real_daily_chars:
        exceeded.append("daily_chars_exceeded")
    return {"new_chars": new, "speech_chars": plan["speech_chars"], "cached_scenes": sum(1 for r in plan["scenes"] if r["cached"]),
            "exceeded": exceeded}  # fmt: skip


def require_editable(store: JobStore, job_dir: Path, real_ok: bool = False) -> None:
    code = reason(store, job_dir, real_ok)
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


def view(job_id: str, store: JobStore, settings: ApiSettings | None = None) -> dict:
    """편집 화면을 여는 응답 (docs/scene_edit/sample_scenes.json 모양). 대본 본문이 나가는 유일한 곳이다."""
    job_dir = store.job_dir(job_id)
    real_ok = bool(settings and settings.real_auto_enabled())
    code = reason(store, job_dir, real_ok)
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
            "cue_remove": es.cue_remove_rule(scene.get("template", "")),  # 강조 빼기: free | warn | blocked (화면이 확인창·안내를 고른다)
            **({"no_cue": no_cue} if (no_cue := es.scene_no_cue(scene)) else {}),  # 일부러 뺀 강조 (없으면 키 없음)
        })  # fmt: skip
    history = [{**{k: e.get(k) for k in ("n", "scene", "before_chars", "after_chars", "rendered_scenes", "state", "finished_at")},
                **({"kind": "glossary", "scenes": e.get("scenes")} if e.get("kind") == "glossary" else {}),  # 읽는 법 수정 (씬 대신 scenes)
                **({"kind": "placement", "boxes": (e.get("placement") or {}).get("boxes")} if e.get("kind") == "placement" else {}),  # 화면 배치만 (숫자만)
                **({"kind": "screen_text", "fields": (e.get("screen_text") or {}).get("fields")} if e.get("kind") == "screen_text" else {})}  # 화면 글만 (숫자만)
               for e in (read_json(rd.history) or {}).get("edits", []) if e.get("state") == "done"] if rd.history.is_file() else []
    limits = LIMITS
    extra = {}
    if settings and real_voice(store, job_dir):  # 진짜 음성 결과만 (mock 응답은 예전과 같다)
        limits = {**LIMITS, "real_edit_max_chars": settings.real_edit_max_chars, "real_edit_max_count": settings.real_edit_max_count}  # 0 = 제한 없음
        if settings.real_daily_chars <= 0:
            limits["real_daily_unlimited"] = True  # 하루 한도가 꺼진 서버만 (화면이 "하루 사용량이 줄어요" 안내를 숨긴다)
        extra = {"real": True}
    undo = assist_undo.listing(rd, cur, cur_in)
    if undo:  # 도우미로 바뀐 장면만 (없으면 응답 모양은 예전과 같다)
        extra = {**extra, "assist_undo": undo}
    return {"job_id": job_id, "editable": True, "reason": None, "lectures": lectures, "scenes": scenes,
            "edits": {"count": len(history), "history": history}, "limits": limits, **extra}  # fmt: skip


def check(job_id: str, n: str, script: str, store: JobStore, settings: ApiSettings | None = None,
          usage: real_run.Usage | None = None, no_cue: list[str] | None = None) -> dict:  # fmt: skip
    """[검사]: 저장하지 않는다. 숫자와 kind 만 돌려준다 (대본 문장은 없다). 진짜 음성 결과는 tts(새로 부를 글자 수)와 넘은 상한 코드가 더해진다."""
    job_dir = store.job_dir(job_id)
    require_editable(store, job_dir, bool(settings and settings.real_auto_enabled()))
    rd, cur, cur_in = _scene_files(store, job_dir)
    scene, scene_in = pick(n, cur, cur_in)
    if not script:
        return {"ok": False, "changed": script != scene["script"], "chars": 0, "target_chars": scene_in["target_chars"],
                "errors": [{"kind": "empty_script"}], "warnings": []}  # fmt: skip
    edited = es.with_no_cue(scene, no_cue)  # no_cue 를 보내지 않으면 저장된 것 그대로
    no_cue_changed = edited.get("no_cue") != scene.get("no_cue")
    if script != scene["script"] or no_cue_changed:
        script = es.normalize_for_save(script, edited)  # 저장할 때와 같은 보정 뒤의 대본으로 검사한다
    checked = es.check_script(script, scene_in, edited)
    body = {
        "ok": not checked["hard"], "changed": script != scene["script"] or no_cue_changed, "chars": es._clean_chars(script) or 0,
        "target_chars": scene_in["target_chars"], "errors": [v.as_dict() for v in checked["hard"]],
        "warnings": [v.as_dict() for v in checked["warnings"]],
    }  # fmt: skip
    voice = real_voice(store, job_dir)
    if voice and settings:
        if checked["hard"]:
            body["tts"] = {"mode": "real", "new_chars": None, "exceeded": []}  # 규칙에 맞지 않는 대본은 글자를 세지 않는다
        else:
            p = real_preview(rd, cur, int(n), script, voice, settings, usage)
            body["tts"] = {"mode": "real", "new_chars": p["new_chars"], "exceeded": p["exceeded"]}
    return body


def pick(n: str, cur: list[dict], cur_in: list[dict]) -> tuple[dict, dict]:
    if not isinstance(n, str) or not re.fullmatch(r"[0-9]{1,3}", n) or not 1 <= int(n) <= len(cur):  # isdigit() 는 "٣" 같은 숫자도 받는다
        raise ApiError("scene_out_of_range")
    return cur[int(n) - 1], cur_in[int(n) - 1]


def start_edit(job_id: str, n: str, script: str | None, manager: JobManager, usage: real_run.Usage | None = None,
               subtitle: dict | None = None, no_cue: list[str] | None = None, placement: object = es._SAME, screen: dict | None = None) -> dict:  # fmt: skip
    """검사에 통과하면 202 를 위한 응답. 호출하는 쪽이 같은 작업의 목차 저장·다른 수정과 겹치지 않게 잠금을 잡는다.
    usage: 하루 카운터. 진짜 음성 결과는 자동 모드가 켜진 서버에서만 고치고(그때 usage 가 필요하다), 새 음성 글자를 여기서 예약한다.
    subtitle: 자막 크기 {"scale": N} (api/subtitle_size.py). script 가 None 이면 크기만 바꾼다: 대본 검사·음성 예약 없이 그 씬만 다시 렌더.
    placement: 화면 배치 (api/scene_layout.py, 보내지 않으면 es._SAME). 자막 크기와 같은 길: 대본이 그대로면 대본 검사·음성 예약 없음.
    screen: 화면 글 {title?, bullets?, hub?, …} (api/scene_text.py). 검사를 통과하면 바뀐 칸만 장면과 입력 장면에 넣는다. 대본은 그대로."""
    store = manager.store
    job_dir = store.job_dir(job_id)
    settings = manager.settings
    require_editable(store, job_dir, settings.real_auto_enabled())
    is_running, is_active = editing(store.status(job_dir)), manager.is_active(job_id)
    if is_running or is_active:
        log.info("job %s scene %s edit refused: edit_busy (status_running=%s, active=%s)", job_id[:8], n, is_running, is_active)
        raise ApiError("edit_busy")
    out_dir, layout = target(store, job_dir)
    es.recover_input(es.ResultDir(out_dir, layout))  # 화면 글을 고치다 끊긴 입력 장면을 원본으로 (아무 수정도 돌고 있지 않다)
    _, cur, cur_in = _scene_files(store, job_dir)
    scene, scene_in = pick(n, cur, cur_in)
    size = subtitle_size_change(store, job_dir, scene, subtitle)  # ((크기, 위치) 고치기 전, 고친 뒤). 보내지 않았으면 None (지금과 같은 수정)
    placed = placement_change(scene, placement)  # 화면 배치 (고치기 전, 고친 뒤). 보내지 않았으면 None
    placement_changed = placed is not None and placed[0] != placed[1]
    texts = scene_text.screen_change(scene, screen)  # 화면 글: 바뀐 칸만 (없으면 None). 틀리면 bad_request·assist_edit_invalid
    if script is None:
        script = scene["script"]  # 자막 크기만: 대본은 그대로
    edited = es.with_no_cue(scene, no_cue)  # 강조 빼기 (보내지 않으면 저장된 것 그대로). 이름 target 은 아래 work() 의 함수와 겹친다
    no_cue_changed = edited.get("no_cue") != scene.get("no_cue")
    if script and (script != scene["script"] or no_cue_changed):
        script = es.normalize_for_save(script, edited)  # 중복은 첫 것만, no_cue 마커는 빼고, 그 밖에 빠진 마커는 넣는다
    script_changed = script != scene["script"]
    checked = es.check_script(script, scene_in, edited) if script else {"hard": [True]}
    if (size is not None or placed is not None or screen) and not script_changed and not no_cue_changed:
        checked = {"hard": []}  # 자막 크기·화면 배치·화면 글만: 대본이 그대로라 막지 않는다 (예전 대본의 경고 때문에 못 바꾸지 않게)
    if checked["hard"]:
        raise ApiError("script_invalid")
    if not script_changed and not no_cue_changed and (size is None or size[0] == size[1]) and not placement_changed and not texts:  # 바뀐 게 없으면 다시 만들지 않는다
        return {"job_id": job_id, "state": "done", "changed": False}
    voice = real_voice(store, job_dir)
    hold = None  # 진짜 음성: (예약 키, 날짜, 예산 껍데기). 새 글자가 0이면 예약하지 않는다
    tts_extra: dict = {}
    if voice and script_changed:
        if usage is None:
            raise ApiError("real_edit_not_supported")
        hold, tts_extra = reserve_real(manager, usage, job_id, job_dir, int(n), script, cur, voice)
    elif voice:  # 진짜 음성 결과의 자막 크기·화면 배치만: 예약 없음(하루 카운터 그대로). 음성은 모두 캐시여야 하고, 아니면 보내지 않고 실패한다
        tts_extra = size_only_tts(manager)
    size_changed = size is not None and size[0] != size[1]  # 크기가 그대로면 보내지 않는다 (대본만 고친 것과 같은 기록)
    changes = {**({"script": script} if script_changed or not (size_changed or placement_changed or texts) else {}),
               **({"subtitle": {"scale": size[1][0], "lift": size[1][1]}} if size_changed else {}),
               **({"no_cue": edited.get("no_cue", [])} if no_cue_changed else {}),
               **({"placement": placed[1] or {}} if placement_changed else {}),
               **({"screen": texts} if texts else {})}  # fmt: skip
    saved = None
    try:
        saved = store.start_edit_record(job_dir, int(n))
    except BaseException:
        if hold:
            usage.release(hold[0], hold[1])  # 시작하지 못했다: 음성 전이므로 환불
        raise

    def work(d: Path, _on_progress) -> None:  # noqa: ANN001
        out, layout = target(store, d)
        extra = {"layout": layout} if layout is not es.LAYOUT_DECK else {}  # 흐름 A 는 지금과 같은 호출
        try:
            manager.edit_fn(out, int(n), changes, say=lambda _m: None, on_fail=es.ON_FAIL_API, **extra, **tts_extra)
        except BaseException as e:  # noqa: BLE001  (실패해도 영상은 고치기 전 그대로다. 메시지는 남기지 않는다)
            settle_real(usage, hold, tts_extra)  # 음성 전이면 환불, 음성 단계에 들어간 뒤면 그대로 둔다
            if not isinstance(e, Exception):
                raise
            code = getattr(e, "code", None)
            store.finish_edit_failed(d, saved, code if isinstance(code, str) else "unexpected_error")
            log.warning("job %s scene edit failed: %s", job_id, type(e).__name__)
        else:
            if layout is es.LAYOUT_DOC:
                refresh_pptx(out)
            store.finish_edit_ok(d)

    try:
        manager.start(job_id, work, cancellable=False)  # 렌더 슬롯 하나를 쓴다 (가득 차면 busy)
    except ApiError:  # 슬롯이 없으면 아무 일도 없었던 것으로 (기록과 백업을 되돌린다)
        write_json_atomic(job_dir / "status.json", saved)
        (job_dir / EDIT_PENDING_NAME).unlink(missing_ok=True)
        if hold:
            usage.release(hold[0], hold[1])
        raise
    log.info("job %s scene %s edit started at %s", job_id, n, now_iso())
    return {"job_id": job_id, "state": "running"}


def subtitle_size_change(store: JobStore, job_dir: Path, scene: dict, subtitle: dict | None) -> tuple[tuple[int, int], tuple[int, int]] | None:
    """보낸 자막 크기 (고치기 전, 고친 뒤) 퍼센트. 보내지 않았으면 None. 템플릿 상한을 넘거나 화면 자막(burn)이 아닌 영상이면 bad_subtitle."""
    if subtitle is None:
        return None
    try:
        after = check_subtitle(subtitle, scene.get("template"))
        before = scene_subtitle(scene)
    except SubtitleStyleError:
        raise ApiError("bad_subtitle") from None
    out, layout = target(store, job_dir)
    try:
        burned = es.subtitle_mode(es.ResultDir(out, layout)) == "burn"
    except es.EditError:
        raise ApiError("not_done") from None
    if not burned:
        raise ApiError("bad_subtitle")
    return before, after


def placement_change(scene: dict, placement: object) -> tuple[dict | None, dict | None] | None:
    """보낸 화면 배치 (고치기 전, 고친 뒤). 기본값은 None. 보내지 않았으면 None. 틀린 값(옮길 수 없는 상자, 범위 밖)은 bad_placement."""
    if placement is es._SAME:
        return None
    try:
        return scene_placement(scene), check_placement(placement, scene)
    except PlacementError:
        raise ApiError("bad_placement") from None


def size_only_tts(manager: JobManager) -> dict:
    """자막 크기만 바꾸는 진짜 음성 수정의 edit_fn 인자: 예산 0 인 TTS 껍데기 (캐시에 없는 요청은 보내지 않고 TTSLimitError)."""
    deck, _ = real_run.load_real_settings()  # 키·보이스가 없으면 real_not_configured (호출 0회)
    return {"allow_real": True, "tts": real_run.BudgetedTTS((manager.tts_fn or real_run.make_real_tts)(deck), 0)}


def reserve_real(manager: JobManager, usage: real_run.Usage, job_id: str, job_dir: Path, n: int, script: str, cur: list[dict],
                 voice: str) -> tuple[tuple[str, str] | None, dict]:  # fmt: skip
    """진짜 음성 수정 시작 전 (파일을 쓰기 전): 상한 확인 → 키 확인 → 하루 카운터 예약. 넘으면 호출 0회로 거절한다.
    돌려주는 것: (예약 키, 날짜) 또는 None(새 글자 0), edit_fn 에 더 넘길 인자(allow_real, 예산을 둘러싼 tts)."""
    store, settings = manager.store, manager.settings
    out, layout = target(store, job_dir)
    rd = es.ResultDir(out, layout)
    p = real_preview(rd, cur, n, script, voice, settings, None)  # 하루 한도는 아래 reserve 가 잠금 안에서 확인한다
    return reserve_preview(manager, usage, job_id, p)


def reserve_preview(manager: JobManager, usage: real_run.Usage, job_id: str, p: dict) -> tuple[tuple[str, str] | None, dict]:
    """plan_preview 결과로 상한 확인 → 키 확인 → 하루 카운터 예약 (대본 수정·읽는 법 수정 공통). 넘으면 호출 0회로 거절한다."""
    settings = manager.settings
    if "edit_count_exceeded" in p["exceeded"]:
        raise ApiError("edit_count_exceeded")
    if "edit_chars_exceeded" in p["exceeded"]:
        raise ApiError("edit_chars_exceeded")
    deck, _ = real_run.load_real_settings()  # 키·보이스가 없으면 real_not_configured (호출 0회)
    chars, day = p["new_chars"], usage.day()
    key = f"{job_id}:edit:{uuid.uuid4().hex[:8]}"  # 원래 작업의 예약을 덮어쓰지 않게 따로 센다. 시작 횟수(하루 작업 수)에는 세지 않는다
    if chars > 0:
        usage.reserve(key, chars, settings.real_daily_chars, day)
    tts = real_run.BudgetedTTS((manager.tts_fn or real_run.make_real_tts)(deck), chars)
    return ((key, day) if chars > 0 else None), {"allow_real": True, "tts": tts}


def settle_real(usage: real_run.Usage | None, hold: tuple[str, str] | None, tts_extra: dict) -> None:
    """실패한 진짜 음성 수정의 정산: 요청을 보내기 전에 실패했으면 환불, 보낸 뒤면 그대로 둔다."""
    if hold and usage is not None and not tts_extra["tts"].started:
        usage.release(hold[0], hold[1])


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

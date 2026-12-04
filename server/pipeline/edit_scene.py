"""씬 하나의 대본 고치기 (F8 1단계): python -m pipeline.edit_scene <결과 폴더> --scene N --script-file <파일>

결과 폴더는 deck_to_video 의 --out 이다. 고친 대본을 검사하고 3_script/scenes.json 에 넣은 뒤 run_lecture 를 같은
4_lecture 로 다시 부른다. 렌더 지문 캐시 때문에 바뀐 씬만 다시 렌더되고 나머지는 render_cache=True, 강의는 다시 이어 붙인다.

- mock 결과만 고친다. 진짜 음성 결과(models.tts == real)는 기본으로 거절한다 (mock 음성이 섞이지 않게, 진짜 호출은 조장만).
  allow_real=True 와 tts(호출하는 쪽이 만든 provider)를 함께 받을 때만 고친다: 보이스는 결과의 models.voice_id 를 그대로 쓰고,
  고친 씬만 새로 부르고 나머지는 음성 캐시를 쓴다. 한도·예약·환불은 이 함수 밖(api/scene_edit.py)에서 한다. mock 경로는 allow_real 이 없던 때와 같다.
- 마커(형식·개수·순서·중복)와 목표 글자 수의 2배 초과는 거절. 분량 ±10%와 문장 50자는 경고만 하고 통과.
- 기록은 <out>/edits/: original_scenes.json(첫 수정 전 대본, 한 번만), history.json(숫자·코드만, 본문 없음),
  scripts/NNNN.json(고치기 전후 대본 본문). status.json 과 deck_result.json 에는 본문을 쓰지 않는다.
- deck_to_video 를 같은 인자로 다시 돌리면 단계 키가 같아 수정이 유지된다. 대본 단계가 다시 돌면(인자 변경) 수정은
  3_script 에서 사라지고 edits/ 에만 남는다. 그 뒤의 수정은 edits_out_of_sync 로 거절한다.
"""

import argparse
import hashlib
import json
import os
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from media.cues import CueMarkerError, parse_markers
from media.speech import GLOSSARY_FILE, Lexicon, PronunciationError, build_lexicon, check_glossary, job_lexicon, load_glossary, to_speech
from media.explainer import is_explainer
from media.placement import PlacementError, check_placement, moved_boxes, scene_placement
from media import v4_shape
from media.subtitles import SubtitleStyleError, check_subtitle, scene_subtitle, subtitle_scene_value
from providers.base import TTSProvider
from providers.tts.elevenlabs import TTSError

from pipeline import outline_to_video as o2v
from pipeline.deck_to_video import STAGE_DIRS, summarize_lecture
from pipeline.lecture import ConcatError, LectureParamError, ffmpeg_concat, probe_media, run_lecture, speech_plan
from pipeline.scene import Renderer, RenderError, SceneInputError, remotion_render, validate_input
from pipeline.script_gen import (
    ANY_ORDER_TEMPLATES,
    WARNABLE_KINDS,
    Violation,
    describe_numbers,
    normalize_markers,
    pace_violations,
    scene_markers,
    scene_no_cue,
    soft_violations,
    validate_script,
)

EDITS_DIR = "edits"
HISTORY_VERSION = 1
APPLIED_FILE = "glossary_applied.json"  # 읽는 법을 저장만 했을 때(rebuild 안 함) 아직 안 만든 씬들이 만들어진 때의 용어집 (없으면 모든 씬이 지금 용어집)
MAX_SCRIPT_BYTES = 8192  # --script-file 크기 상한
MAX_LENGTH_RATIO = 2.0  # 마커를 뺀 글자 수가 목표의 이 배수를 넘으면 거절 (그 아래 분량 위반은 경고만)
CHANGE_KINDS = ("script", "subtitle", "no_cue", "placement", "screen")
# 사용자가 고친 대본의 강조 마커 순서 규칙 (마커 id 는 항목 번호 그대로, 위치만 바뀐다. 큐는 id 로 항목에 붙는다).
#   free: 순서 자유 (ANY_ORDER_TEMPLATES: title_bullets, cards. 항목이 처음부터 다 보이고 말하는 항목만 강조된다)
#   warn: 경고만 하고 저장 (steps·checklist·definition·설명형 explain_*: 말하는 순서대로 나타나거나 진행 표시가 붙어 화면 흐름이 어색할 수 있다)
#   strict: 바꾸면 거절 (그 밖: 그림 e1 이 있는 image_focus·slide_image 등, 예전과 같다)
ORDER_WARN_TEMPLATES = ("steps", "checklist", "definition")
# 강조 지우기 (사용자가 일부러 뺀 마커는 장면의 "no_cue" 에 남긴다. 번호는 다시 매기지 않는다):
#   free: title_bullets, cards (항목이 처음부터 다 보이고 그 항목만 강조되지 않는다)
#   warn: definition, steps, checklist (지울 수 있지만 경고: 정의의 한쪽, 단계·확인 표시가 붙지 않는 항목이 생긴다)
#   blocked: 설명형 explain_* (그 항목이 말하기 전부터 보이는 문제. 렌더러에서 해결되면 다시 연다)와 그 밖(그림 화면 등)
CUE_REMOVE_FREE = ("title_bullets", "cards")
CUE_REMOVE_WARN = ("definition", "steps", "checklist")  # 지금 고칠 수 있는 것 (subtitle: 자막 크기). 화면 글·템플릿은 기업 답변 뒤에 kind 를 늘린다

ERROR_IDS: dict[type, str] = {
    SceneInputError: "scene_input_invalid",
    RenderError: "render_failed",
    ConcatError: "concat_failed",
    LectureParamError: "lecture_param_invalid",
    TTSError: "tts_failed",
}


class EditError(RuntimeError):
    """수정 거절·실패. code 는 짧은 식별자 (status.json, history.json 에 그대로 쓴다)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------- 작은 도구


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_json_atomic(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _write_bytes_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise EditError("result_unreadable", f"{Path(path).name} 을 읽을 수 없습니다") from None
    if not isinstance(data, dict):
        raise EditError("result_unreadable", f"{Path(path).name} 형식이 맞지 않습니다")
    return data


def _inside(path: Path, root: Path, *, is_dir: bool) -> bool:
    """심볼릭 링크가 아니고, 종류가 맞고, resolve() 해도 root 안에 있으면 True."""
    if path.is_symlink() or not (path.is_dir() if is_dir else path.is_file()):
        return False
    return path.resolve().is_relative_to(root.resolve())


def _clean_chars(script: str) -> int | None:
    try:
        return len(parse_markers(script).clean_text)
    except CueMarkerError:
        return None


# ---------------------------------------------------------------- 결과 폴더


@dataclass(frozen=True)
class Layout:
    """결과 폴더 안의 단계 폴더 이름과 결과 파일 이름. 기본은 deck_to_video (흐름 A)."""

    scenes: str
    script: str
    lecture: str
    result: str


LAYOUT_DECK = Layout(STAGE_DIRS["scenes"], STAGE_DIRS["script"], STAGE_DIRS["lecture"], "deck_result.json")
LAYOUT_DOC = Layout(o2v.STAGE_DIRS["scenes"], o2v.STAGE_DIRS["script"], o2v.STAGE_DIRS["lecture"], "video_result.json")  # 흐름 B (<작업>/video)


class ResultDir:
    """결과 폴더의 경로들 (기본 deck_to_video, layout 으로 흐름 B). load_result_dir 가 검증한 뒤에만 만든다."""

    def __init__(self, out_dir: Path, layout: Layout = LAYOUT_DECK) -> None:
        self.out = out_dir
        self.layout = layout
        self.status = out_dir / "status.json"
        self.result = out_dir / layout.result
        self.scenes_dir = out_dir / layout.scenes
        self.script_dir = out_dir / layout.script
        self.lecture_dir = out_dir / layout.lecture
        self.scenes_input = self.scenes_dir / "scenes_input.json"
        self.scenes = self.script_dir / "scenes.json"
        self.lectures = self.lecture_dir / "lectures.json"
        self.edits = out_dir / EDITS_DIR
        self.original = self.edits / "original_scenes.json"
        self.history = self.edits / "history.json"
        self.lock = self.edits / ".lock"


def load_result_dir(out_dir: Path, layout: Layout = LAYOUT_DECK, allow_real: bool = False) -> ResultDir:
    """폴더·파일 모양과 상태 확인. 어긋나면 EditError (파일은 쓰지 않는다). allow_real 이 아니면 진짜 음성 결과는 거절."""
    out_dir = Path(out_dir)
    if out_dir.is_symlink() or not out_dir.is_dir():
        raise EditError("result_missing", "결과 폴더가 없거나 심볼릭 링크입니다 (deck_to_video 의 --out 폴더를 주세요)")
    rd = ResultDir(out_dir, layout)
    for d in (rd.scenes_dir, rd.script_dir, rd.lecture_dir):
        if not _inside(d, out_dir, is_dir=True):
            raise EditError("result_invalid", f"{d.name} 폴더가 없거나 결과 폴더 밖을 가리킵니다")
    for f in (rd.status, rd.result, rd.scenes_input, rd.scenes, rd.lectures):
        if not _inside(f, out_dir, is_dir=False):
            raise EditError("result_invalid", f"{f.relative_to(out_dir)} 이 없거나 결과 폴더 밖을 가리킵니다")
    if rd.edits.exists() and not _inside(rd.edits, out_dir, is_dir=True):
        raise EditError("result_invalid", f"{EDITS_DIR} 이 폴더가 아니거나 결과 폴더 밖을 가리킵니다")
    if _read_json(rd.status).get("state") != "done":
        raise EditError("not_done", "결과가 완성된 상태(state: done)가 아닙니다. 영상이 다 만들어진 뒤에 고치세요")
    models = _read_json(rd.result).get("models") or {}
    if models.get("tts") != "mock" and not (allow_real and models.get("tts") == "real"):
        raise EditError("real_edit_not_supported", "진짜 음성으로 만든 결과는 아직 고칠 수 없습니다 (mock 결과만)")
    return rd


def subtitle_mode(rd: ResultDir) -> str:
    """원래 실행의 자막 모드: lectures.json 에 subtitles 가 있으면 file, 씬 in.json 에 burnSubtitles 가 있으면 burn."""
    lectures = _read_json(rd.lectures).get("lectures") or []
    if not any("subtitles" in lec for lec in lectures):
        return "off"
    first = rd.lecture_dir / "scenes" / "01" / "in.json"
    if _inside(first, rd.out, is_dir=False) and _read_json(first).get("burnSubtitles") is True:
        return "burn"
    return "file"


def read_script_file(path: Path) -> str:
    """--script-file: 일반 파일, MAX_SCRIPT_BYTES 이하, UTF-8, 앞뒤 공백을 뺀 뒤 비어 있지 않아야 한다."""
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise EditError("script_file_invalid", "대본 파일이 없거나 일반 파일이 아닙니다")
    if path.stat().st_size > MAX_SCRIPT_BYTES:
        raise EditError("script_file_invalid", f"대본 파일이 {MAX_SCRIPT_BYTES}바이트를 넘습니다")
    try:
        text = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise EditError("script_file_invalid", "대본 파일이 UTF-8 이 아닙니다") from None
    return text.strip()


# ---------------------------------------------------------------- 대본 검사


def marker_order_rule(template: str) -> str:
    """free | warn | strict (위 ORDER_WARN_TEMPLATES 설명)."""
    if template in ANY_ORDER_TEMPLATES:
        return "free"
    if template in ORDER_WARN_TEMPLATES or is_explainer(template):
        return "warn"
    return "strict"


def cue_remove_rule(template: str) -> str:
    """free | warn | blocked (위 CUE_REMOVE_* 설명)."""
    if template in CUE_REMOVE_FREE:
        return "free"
    if template in CUE_REMOVE_WARN:
        return "warn"
    return "blocked"


def no_cue_violation(no_cue: object, scene_out: dict) -> Violation | None:
    """장면에 넣으려는 no_cue 가 맞는 모양인지: 이 장면의 마커 번호만, 겹치지 않게. 아니면 no_cue_invalid, 막힌 화면이면 cue_remove_not_allowed."""
    if no_cue is None or no_cue == []:
        return None
    expected = scene_markers(scene_out)
    if not isinstance(no_cue, list) or len(set(map(str, no_cue))) != len(no_cue) or any(e not in expected for e in no_cue):
        return Violation("no_cue_invalid")
    if cue_remove_rule(scene_out.get("template", "")) == "blocked":
        return Violation("cue_remove_not_allowed")
    return None


def with_no_cue(scene_out: dict, no_cue: object) -> dict:
    """no_cue 를 바꾼 장면 (_KEEP 이면 그대로, [] 이면 키를 지운다). 차례는 마커 번호 차례로."""
    if no_cue is _KEEP:
        return scene_out
    out = {k: v for k, v in scene_out.items() if k != "no_cue"}
    if isinstance(no_cue, list) and no_cue:
        expected = scene_markers(scene_out)
        return {**out, "no_cue": [e for e in expected if e in no_cue] if all(e in expected for e in no_cue) else list(no_cue)}
    return out


def normalize_for_save(script: str, scene_out: dict) -> str:
    """저장 전에 마커 보정 (script_gen.normalize_markers). 모양이 틀린 대본은 그대로 돌려 검사가 거절하게 한다."""
    try:
        return normalize_markers(script, scene_out)[0]
    except (CueMarkerError, KeyError, TypeError):
        return script


def check_script(script: str, scene_in: dict, scene_out: dict) -> dict:
    """{"hard": [...], "warnings": [...], "soft": [...]} (Violation). hard 가 있으면 거절.

    scene_in: 2_scenes/scenes_input.json 의 씬 (target_chars, role). scene_out: 3_script/scenes.json 의 씬 (bullets, image).
    """
    target = scene_in["target_chars"]
    n_markers = len(scene_markers(scene_out))
    rule = marker_order_rule(scene_out.get("template", ""))
    bad_no_cue = no_cue_violation(scene_out.get("no_cue"), scene_out)
    no_cue = scene_no_cue(scene_out) if bad_no_cue is None else []
    violations = validate_script(script, target, n_markers, any_order=rule == "free", skip=frozenset(no_cue))
    warnable = WARNABLE_KINDS | ({"marker_order"} if rule == "warn" else set())  # 순서만 바뀐 것은 경고 (개수·번호가 틀리면 그대로 거절)
    hard = [v for v in violations if not v.soft and v.kind not in warnable]
    warnings = [v for v in violations if v.kind in warnable]
    if bad_no_cue is not None:
        hard.append(bad_no_cue)
    elif no_cue and cue_remove_rule(scene_out.get("template", "")) == "warn":
        warnings.append(Violation("cue_removed", {"count": len(no_cue)}))  # 정의·단계·확인 화면: 강조를 뺀 항목이 있다
    chars = _clean_chars(script)
    if chars is not None and chars > target * MAX_LENGTH_RATIO:
        hard.append(Violation("too_long", {"chars": chars, "max": int(target * MAX_LENGTH_RATIO), "target": target}))
    soft = soft_violations(script, scene_in["role"], target, n_markers, bool(scene_out.get("image")))
    if is_explainer(scene_out.get("template", "")):
        soft += pace_violations(script)
    if not hard:  # 씬 렌더가 받는 모양인지 (scene.validate_input) 마지막으로 한 번 더
        try:
            validate_input({**scene_out, "script": script})
        except SceneInputError:
            hard.append(Violation("scene_input_invalid"))
    return {"hard": hard, "warnings": warnings, "soft": soft}


_KEEP = None  # 자막 크기를 보내지 않은 수정: 장면의 "subtitle" 키를 그대로 둔다


def subtitle_change(rd: ResultDir, changes: dict, cur: dict) -> tuple[tuple[int, int], tuple[int, int]] | None:
    """보낸 자막 ((고치기 전 크기, 위치), (고친 뒤 크기, 위치)). 보내지 않았으면 None. 값이 틀리거나 화면 자막(burn)이 아닌 결과면 EditError."""
    if "subtitle" not in changes:
        return None
    try:
        after = check_subtitle(changes["subtitle"], cur.get("template"))
        before = scene_subtitle(cur)
    except SubtitleStyleError as e:
        raise EditError(e.code, str(e)) from None
    if subtitle_mode(rd) != "burn":
        raise EditError("subtitle_not_burned", "자막을 화면에 넣은 영상(burn)만 자막 크기를 고칠 수 있습니다")
    return before, after


_SAME = object()  # 화면 배치를 보내지 않은 수정: 장면의 "placement" 키를 그대로 둔다


def placement_change(changes: dict, cur: dict) -> tuple[dict | None, dict | None] | None:
    """보낸 화면 배치 (고치기 전, 고친 뒤). 기본값은 None. 보내지 않았으면 None. 틀린 값은 EditError(bad_placement)."""
    if "placement" not in changes:
        return None
    try:
        return scene_placement(cur), check_placement(changes["placement"], cur)
    except PlacementError as e:
        raise EditError(e.code, str(e)) from None


SCREEN_KEYS = ("title", "bullets", "columns", "texts", "hub", "badge", "labels", "marks")  # 화면 글 고치기로 바뀔 수 있는 장면 키
INPUT_PENDING = "scenes_input.pending.json"  # 화면 글을 고치는 동안 scenes_input.json 의 원본 (서버가 끊겨도 되돌린다. api/scene_assist 의 PENDING_INPUT 과 같은 파일)


def screen_change(changes: dict, cur: dict) -> dict | None:
    """보낸 화면 글 (바뀐 칸 {title?, bullets?, …}). 내용 검사는 호출하는 쪽(api/scene_text.py)이 이미 했다. 여기서는 모양만 본다."""
    texts = changes.get("screen")
    if texts is None:
        return None
    if not isinstance(texts, dict) or set(texts) - set(SCREEN_KEYS):
        raise EditError("screen_invalid", "화면 글은 title·bullets·columns·texts·hub·badge·labels·marks 만 고칠 수 있습니다")
    if "bullets" in texts and len(texts["bullets"]) != len(cur.get("bullets") or []):
        raise EditError("screen_invalid", "화면 글의 개수는 바꿀 수 없습니다")
    return {k: v for k, v in texts.items() if cur.get(k) != v} or None


def recover_input(rd: ResultDir) -> None:
    """화면 글을 고치다 서버가 끊겨 scenes_input.json 이 새 것인 채 남았으면 원본으로 되돌린다 (아무 수정도 돌고 있지 않을 때 부른다)."""
    pending = rd.edits / INPUT_PENDING
    if pending.is_symlink() or not pending.is_file():
        return
    _write_bytes_atomic(rd.scenes_input, pending.read_bytes())
    pending.unlink(missing_ok=True)


def _new_scene(scene: dict, script: str, subtitle: tuple[int, int] | None, no_cue: object = None, placement: object = _SAME) -> dict:
    """고친 장면. subtitle 이 _KEEP(None)이면 대본만 바꾼다 (지금과 같은 바이트). (크기, 위치)가 (100, 0)이면 "subtitle" 키를 지운다.
    no_cue: _KEEP(None)이면 그대로, 목록이면 바꾼다 ([] 이면 키를 지운다).
    placement: _SAME 이면 그대로, None 이면 "placement" 키를 지우고, dict 면 그 값으로 (media/placement.py 가 정리한 값)."""
    out = {**with_no_cue(scene, no_cue), "script": script}
    if placement is not _SAME:
        out.pop("placement", None)
        if placement is not None:
            out["placement"] = placement
    if subtitle is _KEEP:
        return out
    out.pop("subtitle", None)
    value = subtitle_scene_value(*subtitle)
    return out if value is None else {**out, "subtitle": value}


def _subtitle_record(style: tuple[tuple[int, int], tuple[int, int]]) -> dict:
    """기록 항목의 subtitle: 크기 {"before", "after"} (위치를 쓰지 않으면 지금과 같은 모양), 위치가 하나라도 0 이 아니면 "lift": {"before", "after"}."""
    (s0, l0), (s1, l1) = style
    return {"before": s0, "after": s1, **({"lift": {"before": l0, "after": l1}} if l0 or l1 else {})}


def real_speech_plan(scenes: list[dict], scene: int, script: str, voice: str, folder: Path | None = None,
                     lexicon_for: Callable[[int], Lexicon | None] | None = None) -> dict:  # fmt: skip
    """고친 대본을 넣은 씬 목록의 음성 글자 계획 (lecture.speech_plan, real). 호출하지 않는다. new_chars = 캐시에 없어 새로 부를 글자.

    folder: 결과 폴더. glossary.json(이 영상 용어집)이 있으면 영상을 만들 때와 같은 읽는 법으로 센다."""
    new_scenes = [*scenes[: scene - 1], {**scenes[scene - 1], "script": script}, *scenes[scene:]]
    return speech_plan(new_scenes, "real", voice, job_lexicon(folder) if folder is not None else None, lexicon_for)


def describe(v: Violation) -> str:
    if v.kind == "too_long":
        return f"대본이 너무 김: {v.detail['chars']}자 (목표 {v.detail['target']}자의 {MAX_LENGTH_RATIO:g}배 {v.detail['max']}자 이하)"
    return describe_numbers(v)


# ---------------------------------------------------------------- 상태 기록 (본문 없음)


def _overall(stages: dict) -> str:
    states = [v.get("state") for v in stages.values() if isinstance(v, dict)]  # 흐름 A 는 STAGES 와 같고 흐름 B 는 scenes·script·lecture 만 있다
    for s in ("failed", "running"):
        if s in states:
            return s
    return "done" if all(x == "done" for x in states) else "pending"


# 다시 만들기가 실패했을 때 강의 단계에 남길 상태: "failed"(CLI 기본, 다음 deck_to_video 가 그 단계를 다시 만든다)
# | "done"(API: 영상은 고치기 전 그대로이고 실패는 edit 에만. API 의 finish_edit_failed 가 쓰는 최종 상태와 같다)
ON_FAIL = ("failed", "done")
ON_FAIL_API = "done"  # 웹 API 가 넘기는 값 (api/scene_edit, pronunciation, scene_assist)


def _check_on_fail(on_fail: str) -> None:
    if on_fail not in ON_FAIL:
        raise ValueError(f"on_fail 은 {'|'.join(ON_FAIL)} 중 하나여야 합니다 (현재: {on_fail!r})")


def _update_status(rd: ResultDir, lecture: dict, edit: dict) -> None:
    st = _read_json(rd.status)
    st["stages"]["lecture"].update(lecture)
    st["stage"] = "lecture"
    st["edit"] = {**(st.get("edit") or {}), **edit}
    st["state"] = _overall(st["stages"])
    st["updated_at"] = _now()
    _write_json_atomic(rd.status, st)


def _load_history(rd: ResultDir) -> dict | None:
    if not rd.history.exists():
        return None
    if not _inside(rd.history, rd.out, is_dir=False):
        raise EditError("result_invalid", "edits/history.json 이 일반 파일이 아닙니다")
    return _read_json(rd.history)


def _expected_sha(history: dict) -> str:
    done = [e for e in history.get("edits", []) if e.get("state") == "done"]
    return done[-1]["scenes_sha_after"] if done else history["original_sha256"]


# ---------------------------------------------------------------- 실행


def apply_scene_edit(
    out_dir: Path,
    scene: int,
    changes: dict,
    *,
    dry_run: bool = False,
    tts: TTSProvider | None = None,
    render: Renderer = remotion_render,
    probe: Callable[[Path], dict] = probe_media,
    concat: Callable = ffmpeg_concat,
    say: Callable[[str], None] = print,
    layout: Layout = LAYOUT_DECK,
    allow_real: bool = False,
    on_fail: str = "failed",
) -> dict:
    """씬 하나를 고치고 그 강의들을 다시 만든다. scene 은 1부터 (scenes/NN, deck_result 와 같은 번호).

    changes: {"script": 새 대본, "subtitle": {"scale": 퍼센트, "lift": px}, "no_cue": ["e3", …]} 중 하나 이상 (자막만이면 대본은 그대로).
      no_cue: 사용자가 일부러 강조를 뺀 마커 (보내지 않으면 장면에 저장된 것 그대로, [] 이면 지운다). 대본은 저장 전에 normalize_markers 로 보정한다.
    반환: history.json 항목과 같은 dict (+ changed). 거절·실패는 EditError.
    dry_run: 검사만 하고 아무 파일도 쓰지 않는다. layout: 단계 폴더·결과 파일 이름 (흐름 B 는 LAYOUT_DOC, out 은 <작업>/video).
    allow_real: 진짜 음성 결과도 고친다 (tts 필수: 호출하는 쪽이 만든 provider. 여기서는 키를 읽거나 provider 를 만들지 않는다).
    """
    _check_on_fail(on_fail)
    unknown = sorted(set(changes) - set(CHANGE_KINDS))
    if unknown or not changes:
        raise EditError("unsupported_change", f"지금은 대본(script)·자막 크기(subtitle)·강조 빼기(no_cue)·화면 배치(placement)·화면 글(screen)만 고칠 수 있습니다 (받은 것: {', '.join(unknown) or '없음'})")
    script = changes.get("script")  # 자막 크기만 바꾸면 None (아래에서 지금 대본으로)
    if "script" in changes and (not isinstance(script, str) or not script.strip()):
        raise EditError("script_empty", "대본이 비어 있습니다")
    script = script.strip() if "script" in changes else None

    rd = load_result_dir(out_dir, layout, allow_real)
    models = _read_json(rd.result).get("models") or {}
    real = models.get("tts") == "real"
    voice = models.get("voice_id") if real else None
    if real and tts is None:
        raise EditError("tts_required", "진짜 음성 결과를 고치려면 호출하는 쪽이 만든 TTS provider 가 필요합니다")
    if real and (not isinstance(voice, str) or voice.strip() in ("", "mock")):
        raise EditError("result_invalid", "결과에 진짜 보이스 ID 가 없습니다")
    scenes_bytes = rd.scenes.read_bytes()
    scenes = json.loads(scenes_bytes.decode("utf-8")).get("scenes")
    scenes_in = _read_json(rd.scenes_input).get("scenes")
    if not isinstance(scenes, list) or not isinstance(scenes_in, list) or len(scenes) != len(scenes_in) or not scenes:
        raise EditError("result_invalid", "3_script/scenes.json 과 2_scenes/scenes_input.json 의 씬 수가 다릅니다")
    if isinstance(scene, bool) or not isinstance(scene, int) or not 1 <= scene <= len(scenes):
        raise EditError("scene_out_of_range", f"씬 번호는 1~{len(scenes)} 사이여야 합니다")
    cur, cur_in = scenes[scene - 1], scenes_in[scene - 1]
    if cur.get("template") != cur_in.get("template"):
        raise EditError("result_invalid", f"씬 {scene}의 템플릿이 2_scenes 와 3_script 에서 다릅니다")
    style = subtitle_change(rd, changes, cur)  # 자막 ((크기, 위치) 고치기 전, 고친 뒤). 보내지 않았으면 None (지금과 같은 대본 수정)
    placed = placement_change(changes, cur)  # 화면 배치 (고치기 전, 고친 뒤). 보내지 않았으면 None
    texts = screen_change(changes, cur)  # 화면 글 (바뀐 칸만). 보내지 않았거나 같으면 None
    if texts:  # 검사·보정은 고친 화면 글 기준 (대본과 화면 글의 항목 개수는 그대로)
        cur_in = {**cur_in, **{k: v for k, v in texts.items() if k != "marks" or "marks" in cur_in}}
    if script is None:
        script = cur["script"]  # 자막 크기만: 대본은 그대로 (음성 글자가 같아 음성은 캐시에서 나온다)
    no_cue = changes.get("no_cue", _KEEP)
    target = with_no_cue({**cur, **(texts or {})}, no_cue)  # 검사·보정에 쓰는 장면 (바꾼 no_cue, 고친 화면 글)
    no_cue_changed = target.get("no_cue") != cur.get("no_cue")
    if script != cur["script"] or no_cue_changed:
        script = normalize_for_save(script, target)  # 중복은 첫 것만, no_cue 마커는 빼고, 그 밖에 빠진 마커는 넣는다

    history = _load_history(rd)
    if history is not None and _sha256(scenes_bytes) != _expected_sha(history):
        raise EditError("edits_out_of_sync", "3_script/scenes.json 이 마지막 수정 뒤에 바뀌었습니다 (대본 단계가 다시 돌았나요?). "
                        "새 결과 폴더에서 고치세요")  # fmt: skip

    only_look = (style is not None or placed is not None or "screen" in changes) and script == cur["script"] and not no_cue_changed  # 자막·배치·화면 글만: 대본 검사 없음
    checked = check_script(script, cur_in, target) if not only_look else {"hard": [], "warnings": [], "soft": []}
    for v in checked["hard"]:
        say(f"  거절: 씬 {scene} {describe(v)}")
    for v in checked["warnings"]:
        say(f"  ⚠ 경고: 씬 {scene} {describe(v)}")
    if checked["hard"]:
        raise EditError("script_invalid", f"씬 {scene} 대본이 규칙에 맞지 않습니다 ({', '.join(v.kind for v in checked['hard'])})")

    entry = {
        "kind": "script",
        "scene": scene,
        "before_chars": _clean_chars(cur["script"]),
        "after_chars": _clean_chars(script),
        "target_chars": cur_in["target_chars"],
        "warnings": [v.as_dict() for v in checked["warnings"]],
        "soft": [v.as_dict() for v in checked["soft"]],
    }
    if style is not None:  # 자막 크기를 보냈을 때만 기록에 더한다 (대본만 고치면 기록 항목이 지금과 같다)
        entry = {**entry, **({"kind": "subtitle"} if script == cur["script"] else {}), "subtitle": _subtitle_record(style)}
    if no_cue_changed:  # 강조를 빼거나 되살렸을 때만 기록에 더한다 (번호만)
        entry = {**entry, "no_cue": {"before": scene_no_cue(cur), "after": scene_no_cue(target)}}
    placement_moved = placed is not None and placed[0] != placed[1]
    if placement_moved:  # 화면 배치: 바뀐 상자 수만 (대본이 그대로면 kind 도 placement)
        entry = {**entry, **({"kind": "placement"} if script == cur["script"] else {}), "placement": {"boxes": moved_boxes(*placed)}}
    if texts:  # 화면 글: 바뀐 칸 수만 (대본이 그대로면 kind 도 screen_text)
        entry = {**entry, **({"kind": "screen_text"} if script == cur["script"] else {}), "screen_text": {"fields": len([k for k in texts if k != "marks"]) or 1}}
    if script == cur["script"] and not no_cue_changed and (style is None or style[0] == style[1]) and not placement_moved and not texts:
        say(f"씬 {scene}: 대본이 그대로라 다시 만들지 않습니다")
        return {**entry, "changed": False}
    if real and script != cur["script"]:  # 숫자만 남긴다 (새로 부를 음성 글자 = 캐시에 없는 씬의 음성 글자 합계). 자막 크기만이면 음성 수정이 아니다
        after = [*scenes[: scene - 1], {**scenes[scene - 1], "script": script}, *scenes[scene:]]
        entry = {**entry, "tts_mode": "real",
                 "speech_chars_new": real_speech_plan(scenes, scene, script, voice, rd.out, scene_lexicon_for(rd, after, {scene}))["new_chars"]}  # fmt: skip
    if dry_run:
        say(f"[dry-run] 씬 {scene}: 검사 통과 (경고 {len(checked['warnings'])}개). 파일을 쓰지 않았습니다")
        return {**entry, "changed": True, "dry_run": True}

    rd.edits.mkdir(exist_ok=True)
    try:
        fd = os.open(rd.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise EditError("edit_busy", "다른 수정이 진행 중입니다 (edits/.lock). 끝난 뒤 다시 하세요") from None
    os.close(fd)
    try:
        return _apply_locked(rd, scene, script, scenes, scenes_bytes, entry, history, tts, render, probe, concat, say, voice,
                             subtitle=style[1] if style is not None else _KEEP, on_fail=on_fail, no_cue=no_cue,
                             placement=placed[1] if placement_moved else _SAME, screen=texts)  # fmt: skip
    finally:
        rd.lock.unlink(missing_ok=True)


def _apply_locked(rd, scene, script, scenes, scenes_bytes, entry, history, tts, render, probe, concat, say, voice=None, subtitle=None, on_fail="failed", no_cue=None, placement=_SAME, screen=None) -> dict:  # noqa: ANN001
    if not rd.original.exists():  # 첫 수정 전 대본 (덮어쓰지 않는다)
        _write_bytes_atomic(rd.original, scenes_bytes)
    if history is None:
        history = {"version": HISTORY_VERSION, "original_sha256": _sha256(rd.original.read_bytes()), "edits": []}
    n = len(history["edits"]) + 1
    new_scenes = [*scenes[: scene - 1], {**_new_scene(scenes[scene - 1], script, subtitle, no_cue, placement), **(screen or {})}, *scenes[scene:]]
    if screen and v4_shape.FIELD in new_scenes[scene - 1]:  # 화면 글이 바뀌어 저장된 v4 모양을 그릴 수 없으면 이 장면만 다시 고른다 (이웃 고정)
        v4_shape.refit_shape(new_scenes, scene - 1)
    new_bytes = (json.dumps({"scenes": new_scenes}, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    entry = {"n": n, **entry, "at": _now(), "finished_at": None, "state": "running", "error": None,
             "scenes_sha_before": _sha256(scenes_bytes), "scenes_sha_after": _sha256(new_bytes)}  # fmt: skip
    scripts_dir = rd.edits / "scripts"
    scripts_dir.mkdir(exist_ok=True)
    body = {"scene": scene, "before": scenes[scene - 1]["script"], "after": script}
    if screen:  # 화면 글 본문은 기록(history)이 아니라 여기에만 (대본 본문과 같은 곳)
        body["screen"] = {"before": {k: scenes[scene - 1].get(k) for k in screen}, "after": screen}
    _write_json_atomic(scripts_dir / f"{n:04d}.json", body)

    input_bytes = None
    pending = rd.edits / INPUT_PENDING
    if screen:  # 화면 글은 입력 장면(2_scenes/scenes_input.json)에도 같이 넣는다 (도우미 [적용]과 같은 두 파일)
        input_bytes = rd.scenes_input.read_bytes()
        inputs = json.loads(input_bytes.decode("utf-8"))
        cur_in = inputs["scenes"][scene - 1]
        inputs["scenes"][scene - 1] = {**cur_in, **{k: v for k, v in screen.items() if k != "marks" or "marks" in cur_in}}
        _write_bytes_atomic(pending, input_bytes)  # 서버가 끊겨도 입력 원본을 되돌릴 수 있게
        _write_bytes_atomic(rd.scenes_input, (json.dumps(inputs, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    _write_bytes_atomic(rd.scenes, new_bytes)

    def restore() -> None:  # 대본(과 화면 글)은 고치기 전으로 (4_lecture 는 일부 바뀌었을 수 있다)
        _write_bytes_atomic(rd.scenes, scenes_bytes)
        if input_bytes is not None:
            _write_bytes_atomic(rd.scenes_input, input_bytes)
            pending.unlink(missing_ok=True)

    res = _relecture(rd, entry, history, new_scenes, restore, {"scene": scene}, f"씬 {scene}",
                     tts, render, probe, concat, voice, job_lexicon(rd.out), scene_lexicon_for(rd, new_scenes, {scene}), on_fail)  # fmt: skip
    if input_bytes is not None:
        pending.unlink(missing_ok=True)
    return res


def _relecture(rd, entry, history, scenes, restore, edit_info, label, tts, render, probe, concat, voice, lexicon, lexicon_for=None, on_fail: str = "failed") -> dict:  # noqa: ANN001
    """강의 단계를 다시 돌리고 기록한다 (대본 수정·용어집 수정 공통). 캐시 덕에 음성 글자가 바뀐 씬만 새로 만든다.

    실패하면 restore() 로 고친 것을 되돌리고 history·status 에 실패를 남긴 뒤 EditError. edit_info 는 status.edit 에 들어갈 값.
    on_fail: 실패했을 때 강의 단계 상태 (ON_FAIL). API 는 "done" 을 넘겨 최종 상태를 한 번에 쓴다."""
    _check_on_fail(on_fail)
    mode = subtitle_mode(rd)
    _update_status(rd, {"state": "running", "started_at": _now(), "finished_at": None, "error": None, "reused": False},
                   {"state": "running", **edit_info, "started_at": _now(), "finished_at": None, "error": None})  # fmt: skip

    rendered: list[int] = []

    def counting_render(props_path: Path, public_dir: Path, out_mp4: Path) -> None:
        render(props_path, public_dir, out_mp4)
        rendered.append(int(Path(out_mp4).parent.name))  # scenes/NN/clip.mp4 (캐시 적중이면 불리지 않는다)

    counting_render.supports = getattr(render, "supports", None)
    tts_kw = {"tts_mode": "mock"} if voice is None else {"tts_mode": "real", "voice_id": voice}  # mock 은 예전과 같은 인자
    try:
        res = run_lecture(rd.scenes, rd.lecture_dir, **tts_kw, tts=tts, render=counting_render, probe=probe, concat=concat,
                          **({"subtitles": mode} if mode != "off" else {}),
                          **({"lexicon": lexicon} if lexicon is not None else {}),
                          **({"lexicon_for": lexicon_for} if lexicon_for is not None else {}))  # fmt: skip
    except BaseException as e:
        code = next((c for t, c in ERROR_IDS.items() if isinstance(e, t)), "unexpected_error")
        restore()
        entry.update(state="failed", error=code, finished_at=_now(), rendered_scenes=rendered)
        history["edits"].append(entry)
        _write_json_atomic(rd.history, history)
        now = _now()
        # on_fail="done"(API): 최종 상태(강의 단계·작업 done + edit 에만 실패)를 한 번에 쓴다. API 는 어차피 finish_edit_failed 로 done 을 쓰므로
        # 여기서 failed 를 먼저 쓰면 그 사이(수 ms) 폴링이 작업 failed 를 보고 멈출 수 있다.
        # 기본 "failed"(CLI): 강의 단계를 failed 로 남겨 다음 deck_to_video 다시 실행이 그 단계를 다시 만들게 한다 (예전과 같다)
        lecture = {"state": "done", "finished_at": now, "error": None} if on_fail == "done" else {"state": "failed", "finished_at": now, "error": code}
        _update_status(rd, lecture, {"state": "failed", "finished_at": now, "error": code})
        if isinstance(e, Exception):
            msg = str(e) if code != "unexpected_error" else type(e).__name__
            raise EditError(code, f"{label} 다시 만들기 실패: {msg}") from e
        raise

    summary, lectures = summarize_lecture(res, scenes)
    if rd.layout.lecture != STAGE_DIRS["lecture"]:  # summarize_lecture 는 흐름 A 폴더 이름을 붙인다
        old, new = f"{STAGE_DIRS['lecture']}/", f"{rd.layout.lecture}/"
        for lec in lectures:
            lec["file"] = new + lec["file"].removeprefix(old)
            if "subtitles" in lec:
                lec["subtitles"] = {k: new + v.removeprefix(old) for k, v in lec["subtitles"].items()}
    done = [e for e in history["edits"] if e.get("state") == "done"]
    entry.update(state="done", finished_at=_now(), rendered_scenes=rendered, lecture_count=summary["lecture_count"],
                 total_duration_sec=summary["total_duration_sec"])  # fmt: skip
    history["edits"].append(entry)
    _write_json_atomic(rd.history, history)

    result = _read_json(rd.result)
    result["lectures"] = lectures
    result["total_duration_sec"] = summary["total_duration_sec"]
    result.setdefault("stages", {})["lecture"] = {"lecture_count": summary["lecture_count"], "warning_count": summary["warning_count"]}
    result["edits"] = {"count": len(done) + 1, "last_at": entry["finished_at"],
                       "edited_scenes": sorted({n for e in [*done, entry] for n in _edited_scenes(e)})}  # fmt: skip
    _write_json_atomic(rd.result, result)
    _update_status(rd, {"state": "done", "finished_at": _now(), "error": None, "scene_count": len(scenes),
                        "warning_count": summary["warning_count"]},
                   {"state": "done", "finished_at": _now(), "error": None, "count": len(done) + 1})  # fmt: skip
    _tidy_applied(rd)  # 저장만 해 둔 읽는 법이 모두 반영됐으면 표시 파일을 지운다 (없으면 아무것도 안 한다)
    return {**entry, "changed": True}


def split_entries(entries: dict) -> dict[str, dict]:
    """{"낱말": "읽는 법" | None} -> {"words": {...}, "phrases": {...}}. 영어·숫자만이고 영어로 시작하면 words, 아니면 phrases (공통 사전과 같은 구분)."""
    out: dict[str, dict] = {"words": {}, "phrases": {}}
    for k, v in entries.items():
        out["words" if isinstance(k, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", k) else "phrases"][k] = v  # v2.0 같은 기호 표기는 phrases
    return out


def glossary_plan(rd: ResultDir, entries: dict) -> tuple[dict, list[int], Lexicon | None]:
    """새 용어집, 음성 글자가 바뀌는 씬 번호(1부터), 새 표. entries 값이 None 이면 그 낱말을 지운다. 형식 오류는 EditError."""
    if not isinstance(entries, dict) or not entries:
        raise EditError("glossary_empty", '바꿀 낱말이 없습니다 ({"낱말": "읽는 법"})')
    path = rd.out / GLOSSARY_FILE
    try:
        old = load_glossary(path) if path.is_file() else Lexicon({}, {})
    except PronunciationError as e:
        raise EditError("result_invalid", f"{GLOSSARY_FILE}: {e}") from None
    new = {"words": dict(old.words), "phrases": dict(old.phrases), **({"display": dict(old.display)} if old.display else {})}  # 표시 글자는 그대로 둔다
    for part, items in split_entries(entries).items():
        for k, v in items.items():
            if v is None:
                new[part].pop(k, None)
            else:
                new[part][k] = v.strip() if isinstance(v, str) else v
    try:
        new_lex = build_lexicon(check_glossary(new))
    except PronunciationError as e:
        raise EditError("glossary_invalid", str(e)) from None
    old_lex = build_lexicon(old) if path.is_file() else None
    scenes = json.loads(rd.scenes.read_text(encoding="utf-8")).get("scenes") or []
    changed = [n for n, s in enumerate(scenes, 1)
               if to_speech(parse_markers(s["script"]), lexicon=old_lex).text != to_speech(parse_markers(s["script"]), lexicon=new_lex).text]  # fmt: skip
    return new, changed, new_lex


# ---------------------------------------------------------------- 읽는 법을 저장만 한 뒤 아직 안 만든 씬 (낡은 씬)


def _recorded_speech(rd: ResultDir, n: int) -> str | None:
    """씬 n 이 마지막으로 만들어질 때의 음성 글자 (씬 폴더의 timing.json). 없거나 읽을 수 없으면 None (예전 결과)."""
    path = rd.lecture_dir / "scenes" / f"{n:02d}" / "timing.json"
    if not _inside(path, rd.out, is_dir=False):
        return None
    try:
        text = json.loads(path.read_text(encoding="utf-8")).get("speech_text")
    except (OSError, ValueError, AttributeError):
        return None
    return text if isinstance(text, str) else None


def stale_scenes(rd: ResultDir, scenes: list[dict] | None = None, voice: str | None = None) -> list[int]:
    """지금 용어집이면 음성 글자가 달라지는데 아직 그렇게 만들지 않은 씬 번호 (1부터). 읽기만 한다.

    기준은 씬 폴더의 timing.json 에 적힌 음성 글자다. 그게 없는 예전 결과는 voice(진짜 음성)가 있을 때만 음성 캐시에 없는 씬을 낡은 것으로 보고,
    그것도 안 되면(mock) 낡은 씬 없이 둔다 (알 수 없을 때는 안내를 생략한다)."""
    if scenes is None:
        scenes = json.loads(rd.scenes.read_text(encoding="utf-8")).get("scenes") or []
    lex = job_lexicon(rd.out)
    plan = None
    out = []
    for n, s in enumerate(scenes, 1):
        now = to_speech(parse_markers(s["script"]), lexicon=lex).text
        rec = _recorded_speech(rd, n)
        if rec is not None:
            if rec != now:
                out.append(n)
        elif voice:
            plan = plan or speech_plan(scenes, "real", voice, lex)
            if not plan["scenes"][n - 1]["cached"]:
                out.append(n)
    return out


def scene_lexicon_for(rd: ResultDir, scenes: list[dict], targets: set[int]) -> Callable[[int], Lexicon | None] | None:
    """읽는 법을 저장만 해 둔 작업(glossary_applied.json 이 있음)에서, targets 의 씬만 지금 용어집으로 만들고
    나머지 씬은 만들어진 그대로(옛 용어집)로 두는 씬별 표. 표시 파일이 없으면 None (모든 씬이 지금 용어집, 예전과 같다).
    targets 가 아닌 씬은 기록된 음성 글자와 같게 만드는 쪽(지금 / 옛 용어집)을 고르고, 둘 다 아니면 지금 용어집(안전하게 새로)."""
    path = rd.out / APPLIED_FILE
    if not path.is_file() or path.is_symlink():
        return None
    try:
        old = build_lexicon(load_glossary(path))
    except PronunciationError:
        return None  # 깨진 표시 파일은 없는 것으로 (모든 씬이 지금 용어집)
    new = job_lexicon(rd.out)

    def pick(n: int) -> Lexicon | None:
        if n in targets or not 1 <= n <= len(scenes):
            return new
        rec = _recorded_speech(rd, n)
        if rec is None:
            return new
        parsed = parse_markers(scenes[n - 1]["script"])
        if to_speech(parsed, lexicon=new).text == rec:
            return new
        return old if to_speech(parsed, lexicon=old).text == rec else new

    return pick


def _tidy_applied(rd: ResultDir) -> None:
    """낡은 씬이 하나도 없으면 glossary_applied.json 을 지운다 (없으면 아무것도 안 한다)."""
    path = rd.out / APPLIED_FILE
    if path.is_file() and not path.is_symlink() and not stale_scenes(rd):
        path.unlink(missing_ok=True)


def glossary_reasons(rd: ResultDir, entries: dict, changed: list[int]) -> dict[str, str]:
    """[검사]의 낱말별 이유 (문제가 있는 낱말만): not_found(저장된 대본에 그 낱말이 없다: 철자·띄어쓰기·조사 위치·다른 글자),
    same_reading(이미 같은 읽는 법으로 읽는다), not_registered(지우려는 낱말이 이 영상에 등록돼 있지 않다)."""
    path = rd.out / GLOSSARY_FILE
    registered = load_glossary(path) if path.is_file() else Lexicon({}, {})
    scenes = json.loads(rd.scenes.read_text(encoding="utf-8")).get("scenes") or []
    cleans = [parse_markers(s["script"]).clean_text for s in scenes]
    reasons: dict[str, str] = {}
    for word, say in entries.items():
        if say is None:
            if word not in registered.words and word not in registered.phrases:
                reasons[word] = "not_registered"
            continue
        if changed:
            continue  # 어느 씬이든 바뀌면 그 낱말이 일하는 중
        part = split_entries({word: say})
        only = build_lexicon(check_glossary({"words": part["words"], "phrases": part["phrases"]}))
        found = any(not r.native for s in scenes for r in to_speech(parse_markers(s["script"]), lexicon=only).replacements) if cleans else False  # 고유어 숫자는 그 낱말이 아니다
        reasons[word] = "same_reading" if found else "not_found"
    return reasons


def apply_glossary_edit(
    out_dir: Path,
    entries: dict,
    *,
    dry_run: bool = False,
    tts: TTSProvider | None = None,
    render: Renderer = remotion_render,
    probe: Callable[[Path], dict] = probe_media,
    concat: Callable = ffmpeg_concat,
    say: Callable[[str], None] = print,
    layout: Layout = LAYOUT_DECK,
    allow_real: bool = False,
    rebuild: bool = True,
    stale_targets: list[int] | None = None,
    on_fail: str = "failed",
) -> dict:
    """이 영상 용어집(glossary.json)의 읽는 법을 바꾸고, 음성 글자가 바뀐 씬만 다시 만든다. 대본·자막 글자는 그대로다.

    entries: {"ElevenLabs": "일레븐랩스", "옛낱말": None(지우기)}. 영어로 시작하면 words, 아니면 phrases.
    바뀌는 씬이 없으면 용어집만 저장하고 다시 만들지 않는다 (changed False, 다음에 그 낱말이 들어오면 적용).
    rebuild=False: 바뀌는 씬이 있어도 저장만 한다 (고친 대본을 만들 때 함께 적용). 그 씬들은 glossary_applied.json 으로 낡은 씬이 된다 (stale_scenes).
    기록(history.json)에는 낱말 수와 씬 번호만 남기고 낱말은 edits/glossary/NNNN.json 에 둔다.
    """
    _check_on_fail(on_fail)
    if stale_targets is not None:  # 용어집은 그대로, 저장만 해 둔 읽는 법을 아직 안 만든 씬 중 이 씬들만 다시 만든다
        return apply_stale_rebuild(out_dir, stale_targets, dry_run=dry_run, tts=tts, render=render, probe=probe, concat=concat, say=say,
                                   layout=layout, allow_real=allow_real, on_fail=on_fail)
    rd = load_result_dir(out_dir, layout, allow_real)
    models = _read_json(rd.result).get("models") or {}
    real = models.get("tts") == "real"
    voice = models.get("voice_id") if real else None
    if real and tts is None:
        raise EditError("tts_required", "진짜 음성 결과를 고치려면 호출하는 쪽이 만든 TTS provider 가 필요합니다")
    if real and (not isinstance(voice, str) or voice.strip() in ("", "mock")):
        raise EditError("result_invalid", "결과에 진짜 보이스 ID 가 없습니다")
    scenes_bytes = rd.scenes.read_bytes()
    history = _load_history(rd)
    if history is not None and _sha256(scenes_bytes) != _expected_sha(history):
        raise EditError("edits_out_of_sync", "3_script/scenes.json 이 마지막 수정 뒤에 바뀌었습니다. 새 결과 폴더에서 고치세요")

    new, changed, new_lex = glossary_plan(rd, entries)
    scenes = json.loads(scenes_bytes.decode("utf-8"))["scenes"]
    sha = _sha256(scenes_bytes)
    entry = {"kind": "glossary", "scenes": changed, "set_count": sum(v is not None for v in entries.values()),
             "removed_count": sum(v is None for v in entries.values()), "scenes_sha_before": sha, "scenes_sha_after": sha}  # fmt: skip
    if real and changed and rebuild:
        entry["tts_mode"] = "real"
        entry["speech_chars_new"] = speech_plan(scenes, "real", voice, new_lex)["new_chars"]
    say(f"읽는 법이 바뀌는 씬: {', '.join(map(str, changed)) or '없음'}")
    if dry_run:
        return {**entry, "changed": bool(changed), "dry_run": True}

    rd.edits.mkdir(exist_ok=True)
    try:
        fd = os.open(rd.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise EditError("edit_busy", "다른 수정이 진행 중입니다 (edits/.lock). 끝난 뒤 다시 하세요") from None
    os.close(fd)
    try:
        path = rd.out / GLOSSARY_FILE
        old_bytes = path.read_bytes() if path.is_file() else None
        _write_bytes_atomic(path, (json.dumps(new, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        if not changed or not rebuild:  # 지금 대본에는 그 낱말이 없다 / 저장만 하기로 했다: 다시 만들 씬 없음
            if changed:
                applied = rd.out / APPLIED_FILE
                if not applied.exists():  # 낡은 씬이 만들어진 때의 용어집(저장 전 것)을 남긴다. 이미 있으면 가장 오래된 것을 그대로 둔다
                    _write_bytes_atomic(applied, old_bytes if old_bytes is not None else b'{"words": {}, "phrases": {}}\n')
                _tidy_applied(rd)
            return {**entry, "changed": False}
        if history is None:
            history = {"version": HISTORY_VERSION, "original_sha256": sha, "edits": []}
            if not rd.original.exists():
                _write_bytes_atomic(rd.original, scenes_bytes)
        n = len(history["edits"]) + 1
        entry = {"n": n, **entry, "at": _now(), "finished_at": None, "state": "running", "error": None}
        gdir = rd.edits / "glossary"
        gdir.mkdir(exist_ok=True)
        _write_json_atomic(gdir / f"{n:04d}.json", {"entries": entries, "scenes": changed})

        def restore() -> None:  # 용어집을 고치기 전으로
            if old_bytes is None:
                path.unlink(missing_ok=True)
            else:
                _write_bytes_atomic(path, old_bytes)

        return _relecture(rd, entry, history, scenes, restore, {"kind": "glossary", "scenes": changed}, "읽는 법 바꾼 씬",
                          tts, render, probe, concat, voice, new_lex, on_fail=on_fail)  # fmt: skip
    finally:
        rd.lock.unlink(missing_ok=True)


def apply_stale_rebuild(
    out_dir: Path,
    targets: list[int],
    *,
    dry_run: bool = False,
    tts: TTSProvider | None = None,
    render: Renderer = remotion_render,
    probe: Callable[[Path], dict] = probe_media,
    concat: Callable = ffmpeg_concat,
    say: Callable[[str], None] = print,
    layout: Layout = LAYOUT_DECK,
    allow_real: bool = False,
    on_fail: str = "failed",
) -> dict:
    """저장만 해 둔 읽는 법을 아직 안 만든 씬(stale_scenes) 중 targets 만 지금 용어집으로 다시 만든다. 용어집·대본·자막은 그대로다.

    표시 파일(glossary_applied.json)이 없으면 씬을 골라 만들 수 없으므로 낡은 씬 전부를 골라야 한다 (아니면 EditError stale_selection)."""
    _check_on_fail(on_fail)
    rd = load_result_dir(out_dir, layout, allow_real)
    models = _read_json(rd.result).get("models") or {}
    real = models.get("tts") == "real"
    voice = models.get("voice_id") if real else None
    if real and tts is None:
        raise EditError("tts_required", "진짜 음성 결과를 고치려면 호출하는 쪽이 만든 TTS provider 가 필요합니다")
    if real and (not isinstance(voice, str) or voice.strip() in ("", "mock")):
        raise EditError("result_invalid", "결과에 진짜 보이스 ID 가 없습니다")
    scenes_bytes = rd.scenes.read_bytes()
    history = _load_history(rd)
    if history is not None and _sha256(scenes_bytes) != _expected_sha(history):
        raise EditError("edits_out_of_sync", "3_script/scenes.json 이 마지막 수정 뒤에 바뀌었습니다. 새 결과 폴더에서 고치세요")
    scenes = json.loads(scenes_bytes.decode("utf-8"))["scenes"]
    stale = stale_scenes(rd, scenes, voice)
    chosen = sorted(set(targets))
    keep_for = scene_lexicon_for(rd, scenes, set(chosen))
    if not chosen or not set(chosen) <= set(stale) or (keep_for is None and chosen != stale):
        raise EditError("stale_selection", "다시 만들 씬이 낡은 씬이 아니거나, 낡은 씬 전부를 골라야 합니다")
    new_lex = job_lexicon(rd.out)
    sha = _sha256(scenes_bytes)
    entry = {"kind": "glossary", "scenes": chosen, "set_count": 0, "removed_count": 0, "scenes_sha_before": sha, "scenes_sha_after": sha}
    if real:
        entry["tts_mode"] = "real"
        entry["speech_chars_new"] = speech_plan(scenes, "real", voice, new_lex, keep_for)["new_chars"]
    say(f"읽는 법을 다시 만들 씬: {', '.join(map(str, chosen))}")
    if dry_run:
        return {**entry, "changed": True, "dry_run": True}

    rd.edits.mkdir(exist_ok=True)
    try:
        fd = os.open(rd.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise EditError("edit_busy", "다른 수정이 진행 중입니다 (edits/.lock). 끝난 뒤 다시 하세요") from None
    os.close(fd)
    try:
        if history is None:
            history = {"version": HISTORY_VERSION, "original_sha256": sha, "edits": []}
            if not rd.original.exists():
                _write_bytes_atomic(rd.original, scenes_bytes)
        n = len(history["edits"]) + 1
        entry = {"n": n, **entry, "at": _now(), "finished_at": None, "state": "running", "error": None}
        gdir = rd.edits / "glossary"
        gdir.mkdir(exist_ok=True)
        _write_json_atomic(gdir / f"{n:04d}.json", {"entries": {}, "scenes": chosen})
        return _relecture(rd, entry, history, scenes, lambda: None, {"kind": "glossary", "scenes": chosen}, "읽는 법 바꾼 씬",
                          tts, render, probe, concat, voice, new_lex, keep_for, on_fail)  # fmt: skip
    finally:
        rd.lock.unlink(missing_ok=True)


def _edited_scenes(e: dict) -> list[int]:
    """기록 항목이 바꾼 씬 번호들: 대본 수정은 scene 하나, 용어집 수정은 음성 글자가 바뀐 scenes."""
    return [e["scene"]] if "scene" in e else list(e.get("scenes") or [])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline.edit_scene", description="결과 폴더의 씬 하나 대본, 또는 읽는 법(용어집)을 고치고 바뀐 씬만 다시 렌더 (mock 결과만)")
    ap.add_argument("out", type=Path, help="deck_to_video 의 --out 폴더")
    ap.add_argument("--scene", type=int, help="고칠 씬 번호 (1부터)")
    ap.add_argument("--script-file", type=Path, help="새 대본 (UTF-8, 마커 {{eN}} 포함)")
    ap.add_argument("--word", action="append", default=[], metavar="낱말=읽는법",
                    help="읽는 법 등록 (여러 번 가능, 예: --word ElevenLabs=일레븐랩스). 그 낱말이 든 씬만 다시 만든다")  # fmt: skip
    ap.add_argument("--remove-word", action="append", default=[], metavar="낱말", help="등록한 읽는 법 지우기")
    ap.add_argument("--dry-run", action="store_true", help="검사만 하고 파일을 쓰지 않음")
    args = ap.parse_args(argv)
    glossary_mode = bool(args.word or args.remove_word)
    if glossary_mode == bool(args.scene or args.script_file) or (not glossary_mode and not (args.scene and args.script_file)):
        ap.error("--scene 과 --script-file 로 대본을 고치거나, --word/--remove-word 로 읽는 법을 고치세요 (둘 중 하나)")
    try:
        if glossary_mode:
            entries: dict[str, str | None] = {w: None for w in args.remove_word}
            for item in args.word:
                k, sep, v = item.partition("=")
                if not sep or not k.strip() or not v.strip():
                    raise EditError("glossary_invalid", f"--word 는 낱말=읽는법 형식이어야 합니다 (받은 것: {item!r})")
                entries[k.strip()] = v.strip()
            entry = apply_glossary_edit(args.out, entries, dry_run=args.dry_run)
            if entry.get("changed") and not entry.get("dry_run"):
                print(f"수정 {entry['n']}: 읽는 법 {entry['set_count']}개 등록, {entry['removed_count']}개 지움, "
                      f"다시 렌더한 씬 {entry['rendered_scenes']}, 강의 {entry['lecture_count']}개 {entry['total_duration_sec']}s")  # fmt: skip
            return 0
        script = read_script_file(args.script_file)
        entry = apply_scene_edit(args.out, args.scene, {"script": script}, dry_run=args.dry_run)
    except EditError as e:
        print(f"error[{e.code}]: {e}", file=sys.stderr)
        return 1
    if entry.get("changed") and not entry.get("dry_run"):
        print(f"수정 {entry['n']}: 씬 {entry['scene']} {entry['before_chars']}자 -> {entry['after_chars']}자, "
              f"다시 렌더한 씬 {entry['rendered_scenes']}, 강의 {entry['lecture_count']}개 {entry['total_duration_sec']}s")  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

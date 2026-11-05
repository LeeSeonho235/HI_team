"""웹의 자막 크기 수정 (대본 수정 화면): POST .../scenes/{n}/edit 의 선택 필드 subtitle 과 GET .../scenes 의 장면별 자막 크기.

- 수정 본문: {"script"} 는 지금과 같다 (scene_edit.parse_script 그대로). {"script", "subtitle"} 은 대본과 크기를 같이, {"subtitle"} 은 크기만.
  subtitle 은 {"scale": 퍼센트 정수} (규칙은 media/subtitles.py: 80~140, 5 단위, image_focus 는 100 이하). 틀리면 bad_subtitle (400).
  템플릿별 상한과 "화면에 넣은 자막(burn)인지"는 장면을 읽은 뒤 scene_edit.start_edit 가 본다 (같은 bad_subtitle).
- GET .../scenes: 자막을 화면에 넣은 작업(burn)일 때만 장면마다 subtitle {scale, min, max, step, default} 를 더한다. 아니면 응답이 지금과 같다.
"""

import json

from api import scene_edit
from api.jobs import JobStore, read_json
from api.uploads import ApiError
from media.subtitles import (
    SUBTITLE_SCALE_DEFAULT,
    SUBTITLE_SCALE_MAX,
    SUBTITLE_SCALE_MAX_BY_TEMPLATE,
    SUBTITLE_SCALE_MIN,
    SUBTITLE_SCALE_STEP,
    SubtitleStyleError,
    check_subtitle_style,
    scene_subtitle_scale,
)
from pipeline import edit_scene as es

FIELD = "subtitle"


def parse_edit_body(raw: bytes) -> tuple[str | None, dict | None]:
    """수정 본문 -> (대본 또는 None, 자막 크기 {"scale": N} 또는 None). subtitle 이 없으면 parse_script 와 같은 결과·오류다."""
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        body = None
    if not isinstance(body, dict) or FIELD not in body:
        return scene_edit.parse_script(raw), None
    rest = {k: v for k, v in body.items() if k != FIELD}
    if set(rest) - {"script"}:
        raise ApiError("bad_request")  # script·subtitle 외의 필드(llm, tts, allow_real 등)는 무시하지 않고 거절
    script = scene_edit.parse_script(json.dumps(rest, ensure_ascii=False).encode("utf-8")) if rest else None
    try:
        scale = check_subtitle_style(body[FIELD], None)  # 템플릿별 상한은 장면을 읽은 뒤 start_edit 가 본다
    except SubtitleStyleError:
        raise ApiError("bad_subtitle") from None
    return script, {"scale": scale}


def add_to_view(body: dict, store: JobStore, job_id: str) -> None:
    """GET .../scenes 응답에 장면별 자막 크기를 더한다. 고칠 수 있고 자막을 화면에 넣은 작업(burn)일 때만 (아니면 그대로)."""
    if not body.get("editable") or not body.get("scenes"):
        return
    out, layout = scene_edit.target(store, store.job_dir(job_id))
    rd = es.ResultDir(out, layout)
    try:
        if es.subtitle_mode(rd) != "burn":
            return
    except es.EditError:
        return
    scenes = (read_json(rd.scenes) or {}).get("scenes")
    if not isinstance(scenes, list) or len(scenes) != len(body["scenes"]):
        return
    for view, cur in zip(body["scenes"], scenes, strict=True):
        try:
            scale = scene_subtitle_scale(cur)
        except SubtitleStyleError:
            scale = SUBTITLE_SCALE_DEFAULT  # 손으로 고친 틀린 값: 기본으로 보여 준다 (다시 만들 때 렌더가 거절한다)
        top = SUBTITLE_SCALE_MAX_BY_TEMPLATE.get(cur.get("template") or "", SUBTITLE_SCALE_MAX)
        view[FIELD] = {"scale": scale, "min": SUBTITLE_SCALE_MIN, "max": top, "step": SUBTITLE_SCALE_STEP, "default": SUBTITLE_SCALE_DEFAULT}

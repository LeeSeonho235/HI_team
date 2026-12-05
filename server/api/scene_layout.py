"""웹의 화면 배치 (대본 수정 화면의 [화면 배치]): GET .../scenes 의 장면별 배치, 편집 화면용 장면 그림 재료(stage), 장면 사진.

- 수정은 POST .../scenes/{n}/edit 의 선택 필드 "placement" (split_placement 가 떼어 내고, 값 검사는 장면을 읽은 뒤 start_edit 가 한다).
  값 규칙은 media/placement.py. 틀리면 bad_placement (400). 대본이 그대로면 대본 검사·음성 예약 없이 그 장면만 다시 렌더한다.
- GET .../scenes: 고칠 수 있는 작업이면 장면마다 "placeable"(옮길 수 있는 상자 이름 목록, slide_image·v4 설명형·표지는 [])과
  (v4 설명형·표지만) "placeable_reason": "v4_pending" (화면 배치 준비 중), 
  저장된 배치 "placement"(기본값이면 키 없음)를 더한다.
- GET .../scenes/{n}/stage: 웹이 렌더러 Scene 을 @remotion/player 로 띄울 props. 마지막 렌더에 쓴 props.json 에서
  소리(audioSrc)·강조 시각(cues)·자막(subtitles)을 빼고, 사진 주소를 아래 image 경로로 바꾼다. 대본 본문은 들어 있지 않다.
  subtitle_line: 그 장면 자막 중 가장 넓은 한 줄 (자막을 화면에 넣은 작업만, 겹침 확인용). 자막 언어가 여럿이면 모두 본다.
- GET .../scenes/{n}/image: 그 장면 사진 (<img> 는 헤더를 못 보내서 영상처럼 서명 주소로 연다, api/auth.py MEDIA_RE).
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.responses import FileResponse

from api import scene_edit, scene_text, subtitle_size
from api.jobs import JobStore, read_json
from api.uploads import ApiError
from media.placement import PENDING_REASON, PlacementError, placeable, placement_pending, scene_placement
from media.screen_text import text_rules
from media.text_budget import char_em
from pipeline import edit_scene as es

FIELD = "placement"
STAGE_DROP = ("audioSrc", "cues", "subtitles")  # 편집 화면에서는 멈춘 그림만 그린다 (소리·강조·흐르는 자막 없음)
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


def split_placement(raw: bytes) -> tuple[bytes, object, bool]:
    """수정 본문에서 "placement" 를 떼어 낸다 -> (나머지 본문, 값, 보냈는지). 값 검사는 장면을 읽은 뒤 (start_edit)."""
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return raw, None, False  # 모양 오류는 뒤의 parse 가 낸다
    if not isinstance(body, dict) or FIELD not in body:
        return raw, None, False
    value = body.pop(FIELD)
    if not isinstance(value, dict):
        raise ApiError("bad_placement")
    return json.dumps(body, ensure_ascii=False).encode("utf-8"), value, True


def parse_edit(raw: bytes) -> tuple[str | None, dict | None, list[str] | None, object, dict | None]:
    """POST .../edit 본문 -> (대본 또는 None, 자막 크기 또는 None, no_cue 또는 None, 화면 배치 또는 es._SAME, 화면 글 또는 None).
    placement·화면 글(api/scene_text.py)을 떼어 낸 나머지는 지금과 같은 규칙 (subtitle_size.parse_edit_body).
    placement·화면 글만 보냈으면 대본·자막은 None."""
    rest, no_cue = scene_edit.split_no_cue(raw)
    rest, placement, sent = split_placement(rest)
    rest, screen = scene_text.split_screen(rest)
    if (sent or screen) and json.loads(rest.decode("utf-8")) == {}:
        return None, None, no_cue, placement if sent else es._SAME, screen
    return (*subtitle_size.parse_edit_body(rest), no_cue, placement if sent else es._SAME, screen)


def add_to_view(body: dict, store: JobStore, job_id: str) -> None:
    """GET .../scenes 응답에 장면별 placeable·placement 를 더한다 (고칠 수 있는 작업만)."""
    if not body.get("editable") or not body.get("scenes"):
        return
    try:
        _, cur, _ = scene_edit._scene_files(store, store.job_dir(job_id))
    except ApiError:
        return
    if len(cur) != len(body["scenes"]):
        return
    for view, scene in zip(body["scenes"], cur, strict=True):
        view["placeable"] = list(placeable(scene))
        if placement_pending(scene):
            view["placeable_reason"] = PENDING_REASON  # v4 설명형·표지: 화면 배치 준비 중 (웹이 버튼을 비활성 + 이유)
        try:
            saved = scene_placement(scene)
        except PlacementError:
            saved = None  # 손으로 고친 틀린 값: 기본으로 보여 준다 (다시 만들 때 렌더가 거절한다)
        if saved:
            view[FIELD] = saved


def _scene_dir(store: JobStore, job_id: str, n: str) -> tuple[Path, dict]:
    """마지막 렌더의 장면 폴더(4_lecture/scenes/NN)와 그 장면 (scenes.json). 고칠 수 없는 작업은 그 이유 코드."""
    job_dir = store.job_dir(job_id)
    scene_edit.require_editable(store, job_dir, True)  # 진짜 음성 영상도 배치는 볼 수 있다 (수정 가능 여부는 edit 가 다시 본다)
    rd, cur, cur_in = scene_edit._scene_files(store, job_dir)
    scene, _ = scene_edit.pick(n, cur, cur_in)
    sdir = rd.lecture_dir / "scenes" / f"{int(n):02d}"
    if not es._inside(sdir, rd.out, is_dir=True) or not es._inside(sdir / "props.json", rd.out, is_dir=False):
        raise ApiError("not_done")
    return sdir, scene


def _width_em(line: str) -> float:
    return sum(char_em(ch) for ch in line)


def longest_subtitle_line(tracks: list[list[dict]]) -> str | None:
    """자막 묶음들(언어마다 [{start, end, lines}]) 중 화면에서 가장 넓은 한 줄. 없으면 None."""
    lines = [ln for track in tracks for cue in track if isinstance(cue, dict)
             for ln in (cue.get("lines") or []) if isinstance(ln, str) and ln.strip()]  # fmt: skip
    return max(lines, key=_width_em) if lines else None


def stage(job_id: str, n: str, store: JobStore) -> dict:
    """편집 화면이 렌더러 Scene 에 넘길 props 와 가장 넓은 자막 한 줄."""
    sdir, scene = _scene_dir(store, job_id, n)
    props = read_json(sdir / "props.json")
    if not isinstance(props, dict):
        raise ApiError("not_done")
    tracks = [props["subtitles"]] if isinstance(props.get("subtitles"), list) else []  # 자막 언어가 늘면 여기에 더한다
    out = {k: v for k, v in props.items() if k not in STAGE_DROP}
    if isinstance(out.get("image"), dict):
        out["image"] = {**out["image"], "src": f"/api/jobs/{job_id}/scenes/{int(n)}/image"}
    return {"props": out, "placeable": list(placeable(scene)), **({"placeable_reason": PENDING_REASON} if placement_pending(scene) else {}), "subtitle_line": longest_subtitle_line(tracks), "text_rules": text_rules(scene)}


def image(job_id: str, n: str, store: JobStore) -> FileResponse:
    """그 장면 사진 파일 (마지막 렌더에 쓴 것). 사진이 없는 장면이면 image_not_found."""
    sdir, _ = _scene_dir(store, job_id, n)
    src = ((read_json(sdir / "props.json") or {}).get("image") or {}).get("src")
    if not isinstance(src, str) or not src.startswith("images/"):
        raise ApiError("image_not_found")
    path = sdir / "public" / src
    media = IMAGE_TYPES.get(path.suffix.lower())
    if media is None or not es._inside(path, sdir, is_dir=False):
        raise ApiError("image_not_found")
    return FileResponse(path, media_type=media, content_disposition_type="inline")

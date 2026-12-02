"""웹의 화면 글 고치기 (대본 수정 화면의 [화면 배치] → 연필 버튼): POST .../scenes/{n}/edit 의 선택 필드 title·bullets 등.

- 본문 필드 (모두 선택): "title"(문자열), "bullets"(문자열 목록), 설명형 추가 칸 "hub"·"badge"(문자열), "columns"·"labels"(문자열 목록),
  "texts"(문자열 목록의 목록). 모양이 틀리면 bad_request(400).
- 그 장면에 있는 칸만, 개수(화면 글·표의 행·열·칸 라벨)는 그대로다 (늘리거나 빼기는 도우미). 아니면 assist_edit_invalid(422).
- 내용 검사는 도우미 [적용]과 같다 (media/screen_text.py: 제목 40자, 개수, 기본 템플릿 글자 수, 설명형 줄 수, 위험한 글).
  강조 낱말(marks)은 고친 글에 남아 있으면 유지하고 없으면 뺀다 (check_explainer snap). 통과 못 하면 assist_edit_invalid(422).
- 화면 글만 바뀌고 대본은 그대로다. 대본이 그대로면 대본 검사·음성 예약 없이 그 장면만 다시 렌더한다 (scene_edit.start_edit).
"""

from __future__ import annotations

import json

from api.uploads import ApiError
from media.screen_text import check_screen_text
from media.templates import CONTRAST_DEFAULT_LABELS, EXPLAINER_FIELDS

STR_KEYS = ("title", "hub", "badge")
LIST_KEYS = ("bullets", "columns", "labels")
TEXT_KEYS = (*STR_KEYS, *LIST_KEYS, "texts")


def _str_list(v: object, depth: int = 1) -> bool:
    if not isinstance(v, list):
        return False
    return all(isinstance(x, str) for x in v) if depth == 1 else all(_str_list(x, depth - 1) for x in v)


def split_screen(raw: bytes) -> tuple[bytes, dict | None]:
    """수정 본문에서 화면 글 필드를 떼어 낸다 -> (나머지 본문, 화면 글 {키: 값} 또는 None). 모양만 본다."""
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return raw, None  # 모양 오류는 뒤의 parse 가 낸다
    if not isinstance(body, dict) or not set(body) & set(TEXT_KEYS):
        return raw, None
    edits = {k: body.pop(k) for k in TEXT_KEYS if k in body}
    if any(not isinstance(edits[k], str) for k in STR_KEYS if k in edits):
        raise ApiError("bad_request")
    if any(not _str_list(edits[k]) for k in LIST_KEYS if k in edits) or ("texts" in edits and not _str_list(edits["texts"], 2)):
        raise ApiError("bad_request")
    return json.dumps(body, ensure_ascii=False).encode("utf-8"), edits


def _current(scene: dict, key: str) -> object:
    if key == "labels" and scene.get("template") == "explain_contrast" and "labels" not in scene:
        return list(CONTRAST_DEFAULT_LABELS)  # 칸 라벨이 없으면 화면은 기본 라벨을 그린다 (그 글을 고칠 수 있다)
    return scene.get(key)


def _same_shape(before: object, after: object, key: str) -> bool:
    if not isinstance(before, list) or len(before) != len(after):
        return False
    return key != "texts" or all(isinstance(r, list) and len(a) == len(r) for a, r in zip(after, before, strict=True))


def screen_change(scene: dict, edits: dict | None) -> dict | None:
    """보낸 화면 글을 그 장면에 맞춰 검사해 바뀐 칸만 돌려준다 ({title?, bullets?, hub?, …, marks?}). 바뀐 게 없으면 None."""
    if not edits:
        return None
    template = scene.get("template") or "title_bullets"
    if template == "slide_image":
        raise ApiError("assist_edit_invalid")  # 원본 슬라이드 그림 장면은 화면 글이 그림 안에 있다
    allowed = {"title", "bullets", *(k for k in EXPLAINER_FIELDS.get(template, ()) if k in TEXT_KEYS)}
    for key, value in edits.items():
        if key not in allowed or (key not in STR_KEYS and not _same_shape(_current(scene, key), value, key)):
            raise ApiError("assist_edit_invalid")  # 그 장면에 없는 칸이거나 개수가 다르다
        if key in STR_KEYS and key != "title" and not isinstance(scene.get(key), str):
            raise ApiError("assist_edit_invalid")
    fields = {k: scene[k] for k in EXPLAINER_FIELDS.get(template, ()) if k in scene}
    fields.update({k: v for k, v in edits.items() if k not in ("title", "bullets")})
    checked = check_screen_text(template, edits.get("title", scene.get("title", "")), edits.get("bullets", scene.get("bullets") or []),
                                fields, has_image=scene.get("image") is not None)  # fmt: skip
    if not checked.ok:
        raise ApiError("assist_edit_invalid")
    after = {"title": checked.title, "bullets": checked.bullets, **checked.fields}
    changed = {k: v for k, v in after.items() if v != _current(scene, k)}
    if "labels" in changed and "labels" not in scene and changed["labels"] == list(CONTRAST_DEFAULT_LABELS):
        changed.pop("labels")
    return changed or None

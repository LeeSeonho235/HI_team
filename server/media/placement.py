"""화면 배치: 장면의 제목·사진·글상자를 옮기고 키운 값 (대본 수정 화면의 [화면 배치]).

장면(3_script/scenes.json)의 선택 키 "placement": {"title"|"body"|"image": {"dx": px, "dy": px, "s": 배율}}.
1920x1080 기준으로 상자를 원래 자리에서 옮긴 거리와 배율이다 (기준점 왼쪽 위, renderer/src/placement.tsx 가 translate + scale 로 그린다).
기본값(0, 0, 1)인 상자는 쓰지 않고, 모두 기본값이면 키 자체를 쓰지 않는다. 그래야 props·클립이 예전과 바이트까지 같다.
옮길 수 있는 상자는 템플릿마다 다르다 (PLACEABLE, 렌더러의 <Placed> 와 같아야 한다). 원본 슬라이드 그림(slide_image)은 옮기지 않는다:
대본에 맞춰 밝히는 영역이 그림 좌표에 묶여 있어서다.
"""

from __future__ import annotations

import math

from media.templates import TEMPLATES

BOXES = ("title", "body", "image")
SCALE_MIN = 0.4
SCALE_MAX = 1.6
MAX_DX = 1920  # 화면 폭: 이보다 멀리 옮기면 어떤 상자든 화면 밖이다
MAX_DY = 1080

_TITLE_BODY = ("title", "body")
# 템플릿 -> 옮길 수 있는 상자 (화면에 그리는 순서). 새 템플릿은 렌더러에서 <Placed> 로 감싸고 여기에 한 줄을 더한다
PLACEABLE: dict[str, tuple[str, ...]] = {
    "title_bullets": _TITLE_BODY,
    "image_focus": ("title", "image", "body"),  # 설명 글(bullets)이 없으면 글상자는 없다 (placeable 함수)
    "slide_image": (),
    "steps": _TITLE_BODY,  # 글상자: 띠 안 카드 줄 (띠는 배경이라 고정)
    "cards": _TITLE_BODY,
    "section_title": ("title",),  # 라벨 + 큰 제목 + 선을 한 덩어리로, 글상자 없음
    "big_statement": _TITLE_BODY,
    "definition": _TITLE_BODY,  # 글상자: 오른쪽 정의 글만 (왼쪽 용어 칸은 화면 높이 전체 배경이라 고정)
    "checklist": _TITLE_BODY,
    "explain_lines": _TITLE_BODY,
    "explain_fanout": _TITLE_BODY,
    "explain_table": _TITLE_BODY,
    "explain_flow": _TITLE_BODY,
    "explain_callout": _TITLE_BODY,
    "explain_contrast": _TITLE_BODY,
    "explain_checklist": _TITLE_BODY,
}


# 배치 버전 4(v4) 설명형·표지에서 위 표와 다른 것 (renderer/src/v4: 머리(V4Header)가 "title", 본문 덩어리(V4Body)가 "body").
# v4 강조(Callout)는 칩·문장·부제가 카드 한 장이라 카드 전체가 "body" 하나다 (제목 상자가 따로 없다).
PLACEABLE_V4: dict[str, tuple[str, ...]] = {
    "explain_callout": ("body",),
}


class PlacementError(ValueError):
    code = "bad_placement"


def is_v4(scene: dict) -> bool:
    """배치 버전 4 로 그리는 설명형·표지 장면 (pipeline/scene.py 가 props.layoutVersion 4 를 넣는 장면과 같은 조건)."""
    template = scene.get("template") or "title_bullets"
    spec = TEMPLATES.get(template)
    return scene.get("layout_version") == 4 and (bool(spec and spec.explainer) or template == "section_title")


def placeable(scene: dict) -> tuple[str, ...]:
    """이 장면에서 옮길 수 있는 상자 이름 (모르는 템플릿이면 없음)."""
    template = scene.get("template") or "title_bullets"
    boxes = PLACEABLE_V4.get(template, PLACEABLE.get(template, ())) if is_v4(scene) else PLACEABLE.get(template, ())
    if scene.get("template") == "image_focus" and not scene.get("bullets"):
        boxes = tuple(b for b in boxes if b != "body")
    return boxes


def _number(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def check_placement(value: object, scene: dict) -> dict | None:
    """보낸(또는 저장된) 배치를 검사해 정리한 값. 모두 기본값이면 None. 틀리면 PlacementError.

    상자 이름은 그 장면의 placeable 안에서만, 각 상자는 {"dx", "dy", "s"} 중 일부 (빠진 것은 기본값).
    dx·dy 는 정수 px (화면 폭·높이 안), s 는 0.4~1.6 (소수 둘째 자리까지 반올림).
    """
    if not isinstance(value, dict):
        raise PlacementError("placement 는 객체여야 합니다")
    allowed = placeable(scene)
    out: dict[str, dict] = {}
    for box, v in value.items():
        if box not in allowed:
            raise PlacementError(f"{scene.get('template')} 장면에서 옮길 수 없는 상자: {box!r}")
        if not isinstance(v, dict) or set(v) - {"dx", "dy", "s"}:
            raise PlacementError(f"{box} 는 dx, dy, s 만 받습니다")
        dx, dy, s = v.get("dx", 0), v.get("dy", 0), v.get("s", 1)
        for name, n, lim in (("dx", dx, MAX_DX), ("dy", dy, MAX_DY)):
            if not isinstance(n, int) or isinstance(n, bool) or abs(n) > lim:
                raise PlacementError(f"{box}.{name} 는 -{lim}~{lim} 정수여야 합니다")
        if not _number(s) or not SCALE_MIN <= s <= SCALE_MAX:
            raise PlacementError(f"{box}.s 는 {SCALE_MIN}~{SCALE_MAX} 사이 숫자여야 합니다")
        s = round(float(s), 2)
        if dx or dy or s != 1:
            out[box] = {"dx": dx, "dy": dy, "s": int(s) if s == int(s) else s}
    return {b: out[b] for b in allowed if b in out} or None  # 상자 순서를 고정해 같은 배치면 같은 바이트


def scene_placement(scene: dict) -> dict | None:
    """장면에 저장된 배치 (없으면 None). 손으로 고친 틀린 값은 PlacementError.
    v4 장면은 지금 옮길 수 없는 상자의 저장값을 버린다: v4 화면 배치가 준비 중이던 때(그때는 그리지 않았다) 저장된 값이
    지금 상자 표(PLACEABLE_V4)와 달라도 다시 만들기를 막지 않는다."""
    if "placement" not in scene:
        return None
    value = scene["placement"]
    if is_v4(scene) and isinstance(value, dict):
        allowed = placeable(scene)
        value = {k: v for k, v in value.items() if k in allowed}
    return check_placement(value, scene)


def moved_boxes(before: dict | None, after: dict | None) -> int:
    """바뀐 상자 수 (기록에 숫자만 남긴다)."""
    b, a = before or {}, after or {}
    return sum(1 for box in BOXES if b.get(box) != a.get(box))

"""설명형 장면(explain_*)의 추가 필드 검사와 정리. script_gen(입력 검증)과 scene(렌더 입력 검증)이 같은 함수를 쓴다.

계약 위반(거절): 필수 필드 없음, 모양·값이 틀림, 화면 글이 가장 작은 글자 단계로도 들어가지 않음(media/text_budget).
계약 위반이 아닌 것(경고만): 아이콘 이름이 허용 목록(renderer/src/icons/catalog.json) 밖 -> null (icon_unknown),
밑줄 핵심어가 그 문장 안에 없거나 12자 초과 -> null (mark_dropped). 렌더러도 이 경우 아이콘·밑줄 없이 그린다.
LLM 장면(snap_marks=True)은 버리기 전에 문장 속 가까운 구간으로 바꿔 보고, 바꿨으면 mark_snapped 경고를 남긴다.
"""

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from media import text_budget as tb
from media.templates import ALL_EXPLAINER_KEYS, CONTRAST_DEFAULT_LABELS, EXPLAINER_FIELDS, SLIDE_FIELDS, TEMPLATES

ICON_CATALOG = Path(__file__).resolve().parents[2] / "renderer" / "src" / "icons" / "catalog.json"
TONES = ("normal", "warn")
CALLOUT_TONES = ("warn", "info")


@lru_cache(maxsize=1)
def icon_names() -> frozenset[str]:
    data = json.loads(ICON_CATALOG.read_text(encoding="utf-8"))
    return frozenset(i["name"] for i in data["icons"])


def is_explainer(template: str) -> bool:
    spec = TEMPLATES.get(template)
    return bool(spec and spec.explainer)


@dataclass
class ExplainerCheck:
    error: str | None = None
    fields: dict = field(default_factory=dict)  # 정리된 추가 필드 (EXPLAINER_FIELDS 순서, 입력에 있던 것만)
    warnings: list[dict] = field(default_factory=list)  # {"code": "icon_unknown"|"mark_dropped"|"mark_snapped", "field", "index", ...}


def foreign_keys(template: str, data: dict) -> list[str]:
    """이 템플릿이 받지 않는 설명형 전용 키."""
    allowed = set(EXPLAINER_FIELDS.get(template, ())) | (set(SLIDE_FIELDS) if is_explainer(template) else set())
    return sorted(k for k in ALL_EXPLAINER_KEYS if k in data and k not in allowed)


def _text(v: object) -> str | None:
    return v.strip() if isinstance(v, str) and v.strip() else None


def _per_item(name: str, value: object, n: int) -> str | None:
    if not isinstance(value, list) or len(value) != n:
        return f"'{name}' 는 bullets 와 같은 길이({n})의 목록이어야 합니다"
    return None


def check_explainer(template: str, data: dict, *, snap_marks: bool = False) -> ExplainerCheck:
    """data: title, bullets(비어 있지 않은 문자열 목록, 개수는 check_shape 로 이미 확인) + 추가 필드.

    snap_marks: 문장에 그대로 없는 밑줄 핵심어를 문장 안의 가까운 구간으로 바꿔 끼운다 (LLM 장면만, 기본 꺼짐. 바꾸면 mark_snapped 경고).
    """
    res = ExplainerCheck()

    def fail(msg: str) -> ExplainerCheck:
        res.error = f"{template}: {msg}"
        return res

    bad = foreign_keys(template, data)
    if bad:
        return fail(f"이 템플릿이 받지 않는 필드: {', '.join(bad)}")
    for k in SLIDE_FIELDS:
        if k in data and not isinstance(data[k], bool):
            return fail(f"'{k}' 는 true 또는 false 여야 합니다")
    bullets: list[str] = data["bullets"]
    n = len(bullets)
    allowed = EXPLAINER_FIELDS[template]

    if "hub" in allowed:
        hub = _text(data.get("hub"))
        if hub is None:
            return fail("'hub'(중심 개념)는 비어 있지 않은 문자열이어야 합니다")
        res.fields["hub"] = hub
    if "columns" in allowed:
        cols = data.get("columns")
        if not isinstance(cols, list) or not all(_text(c) for c in cols):
            return fail("'columns'(열 이름)는 비어 있지 않은 문자열 목록이어야 합니다")
        res.fields["columns"] = [c.strip() for c in cols]
    texts = data.get("texts") if "texts" in allowed else None
    if "cells" in allowed and texts is None:
        res.fields["cells"] = data.get("cells")
    if texts is not None:  # 글 칸 표: cells 대신 칸마다 짧은 글
        if data.get("cells") is not None:
            return fail("'cells' 와 'texts' 는 함께 쓸 수 없습니다")
        if not isinstance(texts, list) or not all(isinstance(r, list) and all(isinstance(v, str) for v in r) for r in texts):
            return fail("'texts'(칸 글)는 문자열 목록의 목록이어야 합니다")
        res.fields["texts"] = [[v.strip() for v in r] for r in texts]
    if "badge" in allowed:
        badge = _text(data.get("badge"))
        if badge is None:
            return fail("'badge'(강조 라벨)는 비어 있지 않은 문자열이어야 합니다")
        res.fields["badge"] = badge
    if "labels" in allowed and data.get("labels") is not None:
        labels = data["labels"]
        if not isinstance(labels, list) or len(labels) != n or not all(_text(v) for v in labels):
            return fail(f"'labels'(칸 라벨)는 비어 있지 않은 문자열 {n}개의 목록이어야 합니다")
        res.fields["labels"] = [v.strip() for v in labels]
    if "tone" in allowed and data.get("tone") is not None:
        if data["tone"] not in CALLOUT_TONES:
            return fail(f"'tone' 은 {'|'.join(CALLOUT_TONES)} 중 하나여야 합니다")
        res.fields["tone"] = data["tone"]
    if "icons" in allowed and data.get("icons") is not None:
        err = _per_item("icons", data["icons"], n)
        if err:
            return fail(err)
        icons = []
        for i, v in enumerate(data["icons"]):
            if v is not None and not isinstance(v, str):
                return fail(f"icons[{i}] 는 문자열 또는 null 이어야 합니다")
            name = v.strip() if isinstance(v, str) else ""
            if name and name not in icon_names():
                res.warnings.append({"code": "icon_unknown", "field": "icons", "index": i, "value": name})
                name = ""
            icons.append(name or None)
        res.fields["icons"] = icons
    if "marks" in allowed and data.get("marks") is not None:
        err = _per_item("marks", data["marks"], n)
        if err:
            return fail(err)
        marks = []
        for i, v in enumerate(data["marks"]):
            if v is not None and not isinstance(v, str):
                return fail(f"marks[{i}] 는 문자열 또는 null 이어야 합니다")
            ok = tb.valid_mark(bullets[i], v)
            if ok is None and snap_marks:
                ok = tb.trim_mark(bullets[i], v) or tb.snap_mark(bullets[i], v)
                if ok is not None:
                    res.warnings.append({"code": "mark_snapped", "field": "marks", "index": i, "from": v, "to": ok})
            if ok is None and isinstance(v, str) and v:
                res.warnings.append({"code": "mark_dropped", "field": "marks", "index": i})
            marks.append(ok)
        res.fields["marks"] = marks
    if "tones" in allowed and data.get("tones") is not None:
        err = _per_item("tones", data["tones"], n)
        if err:
            return fail(err)
        if not all(t in TONES for t in data["tones"]):
            return fail(f"'tones' 의 값은 {'|'.join(TONES)} 중 하나여야 합니다")
        res.fields["tones"] = list(data["tones"])
    if "preview" in allowed and "preview" in data:  # 목차 미리 보기 도입: true 일 때만 키를 넣는다 (없거나 false 면 props 가 예전과 같다)
        if not isinstance(data["preview"], bool):
            return fail("'preview' 는 true 또는 false 여야 합니다")
        if data["preview"]:
            res.fields["preview"] = True
    res.fields = {k: res.fields[k] for k in allowed if k in res.fields}  # 순서 고정

    # 화면 글 한도: 가장 작은 글자 단계로 들어가는지 (렌더러 textBudget.ts 와 같은 규칙)
    if not tb.title_fits(data["title"]):
        return fail(f"제목이 한 줄({tb.LIMITS['title']['size']}px, 글 폭 {tb.TEXT_W['title']}px)에 들어가지 않습니다")
    if template == "explain_lines":
        st = tb.lines_step(bullets, res.fields.get("marks"))
        if not st["ok"]:
            return fail(f"문장이 한도를 넘습니다 (48px 에서 줄 수 {st['lines']}, 문장당 2줄·합계 6줄 이내)")
    elif template == "explain_fanout":
        hs = tb.hub_step(res.fields["hub"])
        if not hs["ok"]:
            return fail("hub 가 42px 에서도 2줄 안에 들어가지 않거나 단어 중간에서 끊깁니다")
        if not tb.item_step(bullets)["ok"]:
            return fail("항목이 40px 에서도 한 줄(14.4em)에 들어가지 않습니다")
    elif template == "explain_table" and "texts" in res.fields:
        cols, texts = res.fields["columns"], res.fields["texts"]
        if not 2 <= len(cols) <= 4:
            return fail(f"columns 는 2~4개여야 합니다 (현재: {len(cols)})")
        if len(texts) != n or any(len(r) != len(cols) for r in texts):
            return fail(f"texts 는 {n}행 x {len(cols)}열 목록이어야 합니다")
        if not tb.table_text_step(bullets, cols, texts)["ok"]:
            return fail("행 이름(40px)·열 이름(32px)이 한 줄에, 칸 글(32px)이 두 줄 안에 들어가지 않거나 칸 글이 모두 비었습니다")
    elif template == "explain_table":
        cols, cells = res.fields["columns"], res.fields["cells"]
        if not 2 <= len(cols) <= 4:
            return fail(f"columns 는 2~4개여야 합니다 (현재: {len(cols)})")
        shape = tb.table_step(bullets, cols, cells)
        if not shape["ok"]:
            if not (isinstance(cells, list) and len(cells) == n
                    and all(isinstance(r, list) and len(r) == len(cols) and all(v in tb.CELL_VALUES for v in r) for r in cells)):  # fmt: skip
                return fail(f"cells 는 {n}행 x {len(cols)}열 목록이고 값은 {'|'.join(tb.CELL_VALUES)} 여야 합니다")
            return fail("행 이름(40px) 또는 열 이름(32px)이 한 줄에 들어가지 않습니다")
    elif template == "explain_flow":
        if not tb.flow_step(bullets)["ok"]:
            return fail("단계 글이 40px 에서도 2줄 안에 들어가지 않거나 단어 중간에서 끊깁니다")
    elif template == "explain_callout":
        if not tb.callout_badge_step(res.fields["badge"])["ok"]:
            return fail("badge 가 64px 에서도 한 줄(12자 안팎)에 들어가지 않습니다")
        st = tb.callout_step(bullets, res.fields.get("marks"))
        if not st["ok"]:
            return fail("문장이 한도를 넘습니다 (48px 에서 문장당 2줄·합계 4줄 이내)")
    elif template == "explain_contrast":
        if not tb.contrast_label_step(res.fields.get("labels", list(CONTRAST_DEFAULT_LABELS)))["ok"]:
            return fail("labels 가 40px 한 줄(한글 17자 안팎)에 들어가지 않습니다")
        if not tb.contrast_step(bullets)["ok"]:
            return fail("전·후 글이 40px 에서도 칸마다 3줄 안에 들어가지 않거나 단어 중간에서 끊깁니다")
    elif template == "explain_checklist":
        if not tb.checklist_step(bullets)["ok"]:
            return fail("확인 항목이 한도를 넘습니다 (44px 에서 항목당 2줄·합계 7줄 이내, 항목 3~5개)")
    return res


def describe_warning(w: dict) -> str:
    if w["code"] == "icon_unknown":
        return f"icon_unknown: icons[{w['index']}] '{w['value']}' 는 허용 목록 밖이라 아이콘 없이 그림"
    if w["code"] == "mark_snapped":
        return f"mark_snapped: marks[{w['index']}] '{w['from']}' 를 문장 속 '{w['to']}' 로 바꿔 밑줄"
    return f"mark_dropped: marks[{w['index']}] 는 그 문장 안에 없거나 12자를 넘어 밑줄 없이 그림"

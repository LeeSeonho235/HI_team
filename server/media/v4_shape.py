"""배치 버전 4 (renderer/src/v4) 장면 모양을 서버가 정한다: scenes.json 의 선택 키 "v4_shape" = {"kind", "variant"?}.

- 후보(candidates): 장면 하나에 그릴 수 있는 v4 모양을 선호 순서로. 첫 후보 = renderer/src/v4/adapter.ts 가 v4_shape 없이 고르는 모양
  (규칙을 그대로 옮겼다: 수치 감지 METRIC_RE·연도 YEAR_RE·캡션 정리, 3항목 섹션 변주, fanout·flow 변형).
  합계 100% 비율(도넛 조건)이면 donut_chart 를 맨 앞에 붙이고 예전 후보는 그 뒤에 그대로 둔다 (도넛 전에 저장된 모양도 계속 후보).
  도넛이 아니고 시기별 수치(꺾은선 조건, _period_series)이면 line_chart 를 맨 앞에 붙이고 예전 후보는 그 뒤에 그대로 둔다.
  두 구현이 같은지는 shared/v4_shape_cases.json 을 tests/test_v4_shape.py 와 renderer/scripts/check-v4-adapter.mjs 가 함께 읽어 확인한다.
- 생김새 그룹(GROUPS·SHAPE_GROUP, 이 파일 한 곳): 이름(kind)이 달라도 생김새가 비슷한 모양 묶음 (줄 목록형·카드 나란히형·가운데 강조형·그래프형).
  표지(cover)는 그룹 없음 (그룹 규칙 제외).
- 배정(assign_shapes): 덱 순서로 이웃(앞 장면)과 같은 그룹이 이어지지 않게(먼저), 그다음 같은 모양(kind + variant)이 이어지지 않게,
  후보 순서 비용 + 이웃 반복 비용이 가장 작은 조합을 고른다 (동적 계획법, 같으면 앞 후보, 무작위 없음).
  피할 수 없으면 경고만: 같은 모양이면 v4_shape_repeat, 모양은 다르고 그룹이 같으면 v4_group_repeat.
- 장면 하나 편집(refit_shape): 저장된 모양을 더 그릴 수 없을 때만(항목 수·글이 바뀜) 그 장면만 다시 고른다. 이웃의 저장된 그룹·모양은 그대로 피한다.
- 렌더러는 props.v4Shape 가 있고 그 장면에 그릴 수 있으면 그 모양, 아니면 지금 adapter 규칙 (되돌리기·옛 작업 대비: 모르는 값은 무시).
대상: layout_version 4 의 설명형·표지 (pipeline/scene.py 가 props.layoutVersion 을 넣는 장면과 같은 조건).
"""

from __future__ import annotations

import math
import re

from media.templates import TEMPLATES

FIELD = "v4_shape"
KINDS = ("cover", "list_red", "columns", "bento", "big_numbers", "bar_chart", "donut_chart", "line_chart", "callout", "timeline", "compare",
         "label_rows", "fanout", "table")  # fmt: skip
VARIANTS = {"fanout": ("left", "top"), "timeline": ("horizontal", "vertical")}
ADJACENT_COST = 100  # 같은 모양 이웃 한 곳 (후보 순서 비용보다 훨씬 커서 반복을 먼저 없앤다)
GROUP_COST = 10_000  # 같은 생김새 그룹 이웃 한 곳 (같은 모양 비용보다 우선: 그룹 반복을 먼저 없앤다)

# 생김새 그룹: 이름이 달라도 영상에서 비슷해 보이는 모양 묶음. 이웃에 같은 그룹이 오면 같은 장면이 반복되는 것처럼 보인다
GROUPS = {"rows": "줄 목록형", "cards": "카드 나란히형", "center": "가운데 강조형", "chart": "그래프형"}
SHAPE_GROUP: dict[tuple[str, str | None], str] = {
    ("table", None): "rows", ("label_rows", None): "rows", ("timeline", "vertical"): "rows", ("list_red", None): "rows",
    ("fanout", "left"): "rows",
    ("columns", None): "cards", ("bento", None): "cards", ("timeline", "horizontal"): "cards", ("fanout", "top"): "cards",
    ("big_numbers", None): "cards", ("compare", None): "cards",
    ("callout", None): "center",
    ("bar_chart", None): "chart", ("donut_chart", None): "chart", ("line_chart", None): "chart",
}  # fmt: skip  # cover(표지)는 그룹 없음 = 그룹 규칙 제외

# adapter.ts METRIC_RE·YEAR_RE (JS 정규식은 \d·\b 가 ASCII 라 re.ASCII 로 맞춘다)
METRIC_RE = re.compile(r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(장면|편|번|회|분|초|시간|일|주|개월|명|개|건|단계|가지|배|%|만원|억원|천원|원|MB|GB|KB|TB|px|점)",
                       re.ASCII)  # fmt: skip
YEAR_RE = re.compile(r"\b(19|20)\d{2}\s*년", re.ASCII)


def _is_donut_sum(items: list[dict]) -> bool:
    """adapter.ts isDonutSum: 2~4개, 모두 0보다 큰 %, 합계 100 (±0.5)."""
    if not 2 <= len(items) <= 4:
        return False
    if not all(it["unit"] == "%" and math.isfinite(it["value"]) and it["value"] > 0 for it in items):
        return False
    return abs(sum(it["value"] for it in items) - 100.0) <= 0.5


def _clean_caption(raw: str) -> str:
    s = re.sub(r"^[\s:：\-—·]+", "", raw)
    s = re.sub(r"[\s:：\-—·.,!?]+$", "", s)
    s = re.sub(r"\s*(까지|이상|이하|이내|안팎|정도)?\s*(만들어요|할 수 있어요|가능해요|걸려요|필요해요|예요|이에요|입니다|됩니다|돼요)\s*$", "", s)
    s = re.sub(r"\s*(최대|약|총)\s*$", "", s)
    s = re.sub(r"\s{2,}", " ", s)
    return s.strip()


def _metric(text: str) -> dict | None:
    """adapter.ts extractMetric: 수치 하나 + 짧은 캡션 (2~22자). 연도가 있거나 수치가 하나가 아니면 None."""
    if YEAR_RE.search(text):
        return None
    ms = list(METRIC_RE.finditer(text))
    if len(ms) != 1:
        return None
    m = ms[0]
    value = float(m.group(1).replace(",", ""))
    if not math.isfinite(value) or value <= 0:
        return None
    caption = ""
    for sep in (" — ", " - ", ": ", "："):
        idx = text.find(sep)
        if idx > 0:
            left, right = text[:idx].strip(), text[idx + len(sep):].strip()
            if m.group(0) in right and m.group(0) not in left:
                caption = _clean_caption(left)
                break
    if not caption:
        caption = _clean_caption(f"{text[:m.start()]} {text[m.end():]}")
    if len(caption) < 2 or len(caption) > 22:
        return None
    return {"value": value, "unit": m.group(2)}


def _table_values(scene: dict) -> list[dict] | None:
    """adapter.ts extractTableValues: 2열 수치 표의 행마다 수치 하나 [{value, unit}]. 아니면 None."""
    texts, bullets = scene.get("texts"), scene.get("bullets") or []
    if not isinstance(texts, list) or not 2 <= len(texts) <= 4 or len(bullets) != len(texts):
        return None
    first = texts[0] if isinstance(texts[0], list) else []
    vi = 0 if len(first) == 1 else 1 if len(first) == 2 else -1
    if vi < 0:
        return None
    parsed = []
    for i in range(len(bullets)):
        row = texts[i] if isinstance(texts[i], list) else []
        cell = row[vi] if vi < len(row) and isinstance(row[vi], str) else ""
        ms = list(METRIC_RE.finditer(cell))
        if len(ms) != 1:
            return None
        value = float(ms[0].group(1).replace(",", ""))
        if not math.isfinite(value) or value <= 0:
            return None
        parsed.append({"value": value, "unit": ms[0].group(2)})
    return parsed


def _table_bars(scene: dict) -> bool:
    """adapter.ts extractTableBars 가 막대 그래프로 바꿀 수 있는지."""
    parsed = _table_values(scene)
    return parsed is not None and all(it["unit"] == parsed[0]["unit"] for it in parsed) and len({it["value"] for it in parsed}) >= 2


def _donut(scene: dict) -> bool:
    """adapter.ts 도넛 조건: 항목(explain_lines 2~4개, 목차 미리 보기 아님)이나 표 값 칸(explain_table)의 수치가 모두 % 하나씩이고 합계 100."""
    t = scene.get("template")
    if t == "explain_lines":
        bullets = scene.get("bullets") or []
        if not 2 <= len(bullets) <= 4 or scene.get("preview"):
            return False
        hits = [_metric(b) for b in bullets]
        return all(h is not None for h in hits) and _is_donut_sum(hits)  # type: ignore[arg-type]
    if t == "explain_table":
        values = _table_values(scene)
        return values is not None and _is_donut_sum(values)
    return False


# ---- 꺾은선 그래프 (line_chart): 시기별 수치. adapter.ts extractPeriodPoint·extractPeriodSeries·extractTablePeriodSeries 와 같다 ----
# 기존 수치 읽기(_metric·METRIC_RE)는 "1분기"의 "1분", "1주차"의 "1주"를 수치로 읽고 연도가 있으면 포기한다. 그 동작은 그대로 두고,
# 꺾은선은 항목 맨 앞의 시기를 먼저 떼어 낸 뒤 나머지에서 숫자를 읽는 따로 된 함수로 판단한다.
# 시기: 항목 맨 앞, 바로 뒤에 숫자가 붙으면 시기로 보지 않는다 ("1분기12건" 은 아님, "1분기 12건" 은 맞음). "1단계" 같은 순서는 시기가 아니다.
PERIOD_RES = (
    ("year", re.compile(r"(?:19|20)\d{2}\s*년(?:도)?(?!\d)", re.ASCII)),
    ("quarter", re.compile(r"[1-4]\s*분기(?!\d)", re.ASCII)),
    ("month", re.compile(r"(?:1[0-2]|[1-9])\s*월(?!\d)", re.ASCII)),
    ("week", re.compile(r"\d{1,2}\s*주\s*차(?!\d)", re.ASCII)),
    ("day", re.compile(r"\d{1,3}\s*일\s*차(?!\d)", re.ASCII)),
    ("round", re.compile(r"\d{1,3}\s*회\s*차(?!\d)", re.ASCII)),
)
NUMBER_RE = re.compile(r"\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?", re.ASCII)  # METRIC_RE 의 숫자 모양
# METRIC_RE 의 단위 목록 그대로 (tests/test_v4_shape.py 가 같은지 확인한다)
LINE_UNITS = "장면|편|번|회|분|초|시간|일|주|개월|명|개|건|단계|가지|배|%|만원|억원|천원|원|MB|GB|KB|TB|px|점"
UNIT_AFTER_RE = re.compile(rf"\s*({LINE_UNITS})")
LINE_NO_UNITS = {"단계"}  # 순서이지 수치가 아니다
MONTH_DATE_UNITS = {"일", "주"}  # "1월 10일" 은 날짜이지 수치가 아니다
# 숫자 바로 앞의 부호·증감 표시 (지금 숫자 읽기는 부호를 버리므로 쓰지 않는다). 띄어 쓴 " - " 는 구분 기호라 막지 않는다
SIGN_RE = re.compile(r"(?:[-−+±]|[▲▼△▽]\s*)$")
PARTICLE_RE = re.compile(r"^(에는|에선|에서는|에서|엔|에|은|는|의)(?=[\s:：\-—·,]|$)")  # 시기에 붙은 조사


def _period_point(text: str) -> dict | None:
    """항목 하나: 맨 앞 시기 + 나머지의 수치 하나. {kind, order, label, value, num, unit, caption} 또는 None.
    caption = 나머지에서 수치와 단위를 뺀 글 (조사·끝말 정리). 모든 항목에서 같아야 같은 대상의 수치로 본다."""
    s = text.strip() if isinstance(text, str) else ""
    for kind, rx in PERIOD_RES:
        m = rx.match(s)
        if m:
            break
    else:
        return None
    rest = s[m.end():]
    nums = list(NUMBER_RE.finditer(rest))
    if len(nums) != 1:
        return None
    n = nums[0]
    u = UNIT_AFTER_RE.match(rest, n.end())
    if not u or SIGN_RE.search(rest[: n.start()]):
        return None
    unit = u.group(1)
    if unit in LINE_NO_UNITS or (kind == "month" and unit in MONTH_DATE_UNITS):
        return None
    value = float(n.group(0).replace(",", ""))
    if not math.isfinite(value) or value < 0:
        return None
    before = PARTICLE_RE.sub("", rest[: n.start()])
    caption = _clean_caption(f"{before} {rest[u.end():]}")
    return {"kind": kind, "order": int(re.match(r"\d+", m.group(0), re.ASCII).group(0)), "label": m.group(0).strip(),  # type: ignore[union-attr]
            "value": value, "num": n.group(0), "unit": unit, "caption": caption}  # fmt: skip


def _period_series(items: list) -> list[dict] | None:
    """꺾은선 조건: 3~4개, 모두 같은 종류의 시기로 시작, 시기가 앞에서 뒤로 커지고 간격이 일정, 수치 하나씩·같은 단위,
    수치를 뺀 글이 모두 같음(같은 대상), 값이 모두 같지는 않음. 아니면 None."""
    if not isinstance(items, list) or not 3 <= len(items) <= 4:
        return None
    pts = [_period_point(t) for t in items]
    if any(p is None for p in pts):
        return None
    if len({(p["kind"], p["unit"], p["caption"]) for p in pts}) != 1:  # type: ignore[index]
        return None
    steps = {b["order"] - a["order"] for a, b in zip(pts, pts[1:])}  # type: ignore[index]
    if len(steps) != 1 or next(iter(steps)) <= 0:
        return None
    if len({p["value"] for p in pts}) < 2:  # type: ignore[index]
        return None
    return pts  # type: ignore[return-value]


def _table_period_series(scene: dict) -> list[dict] | None:
    """표의 꺾은선 조건: 행 이름(bullets)이 시기 그 자체이고, 2열 수치 표(_table_values 와 같은 칸: 행마다 [값] 또는 [설명, 값])의 값 칸이 수치 하나.
    설명 칸이 있으면 모든 행에서 같아야 한다 (비어 있어도 된다. 행마다 다른 설명은 꺾은선에서 보이지 않으므로 지금 규칙). 나머지는 _period_series 와 같다."""
    texts, bullets = scene.get("texts"), scene.get("bullets") or []
    if not isinstance(texts, list) or not texts or len(texts) != len(bullets) or any(not isinstance(b, str) for b in bullets):
        return None
    width = len(texts[0]) if isinstance(texts[0], list) else 0
    if width not in (1, 2) or any(not isinstance(r, list) or len(r) != width or not all(isinstance(c, str) for c in r) for r in texts):
        return None
    if width == 2 and len({r[0].strip() for r in texts}) != 1:
        return None
    pts = _period_series([f"{b.strip()} {r[-1].strip()}" for b, r in zip(bullets, texts)])
    if pts is None or any(p["label"] != b.strip() for p, b in zip(pts, bullets)):
        return None
    return pts


def _line(scene: dict) -> bool:
    """꺾은선 조건 (도넛 조건이 아닐 때만 본다): explain_lines (목차 미리 보기 아님) 또는 2열 수치 표 explain_table."""
    t = scene.get("template")
    if t == "explain_lines":
        return not scene.get("preview") and _period_series(scene.get("bullets") or []) is not None
    if t == "explain_table":
        return _table_period_series(scene) is not None
    return False


def _section_number(label: object) -> int:
    m = re.search(r"\d+", label, re.ASCII) if isinstance(label, str) else None
    return int(m.group(0)) if m else 0


def applies(scene: dict) -> bool:
    """서버가 v4 모양을 정하는 장면: 배치 버전 4 의 설명형·표지."""
    template = scene.get("template") or "title_bullets"
    spec = TEMPLATES.get(template)
    return scene.get("layout_version") == 4 and (bool(spec and spec.explainer) or template == "section_title")


def _shape(kind: str, variant: str | None = None) -> dict:
    return {"kind": kind, **({"variant": variant} if variant else {})}


def candidates(scene: dict) -> list[dict]:
    """그릴 수 있는 v4 모양 (선호 순서, 첫 후보 = adapter.ts 가 v4_shape 없이 고르는 모양). 모르는 템플릿이면 [].
    도넛 조건이면 donut_chart 가 첫 후보이고 예전 후보가 그 뒤에 그대로 온다 (도넛 전에 저장된 막대·목록·표도 후보라 refit_shape 가 바꾸지 않는다).
    도넛이 아니고 꺾은선 조건이면 line_chart 가 첫 후보이고 예전 후보가 그 뒤에 그대로 온다 (꺾은선 전에 저장된 막대·카드·표도 그대로)."""
    rest = _rule_candidates(scene)
    if _donut(scene):
        return [_shape("donut_chart"), *rest]
    if _line(scene):
        return [_shape("line_chart"), *rest]
    return rest


def _rule_candidates(scene: dict) -> list[dict]:
    """도넛·꺾은선을 뺀 후보 (도넛이 생기기 전 candidates 그대로)."""
    t = scene.get("template")
    bullets = scene.get("bullets") or []
    n = len(bullets)
    sec = _section_number(scene.get("label"))
    if t == "section_title":
        return [_shape("cover")]
    if t == "explain_lines":
        if n == 1:
            return [_shape("columns")]
        if 2 <= n <= 4 and not scene.get("preview"):
            hits = [_metric(b) for b in bullets]
            if all(h is not None for h in hits):
                same = all(h["unit"] == hits[0]["unit"] for h in hits)  # type: ignore[index]
                distinct = len({h["value"] for h in hits}) >= 2  # type: ignore[index]
                if same and distinct:
                    return [_shape("bar_chart")]
                if n <= 3 and not same:
                    return [_shape("big_numbers")]
        if n == 2 or scene.get("preview"):
            return [_shape("list_red"), _shape("columns")] + ([] if scene.get("preview") else [_shape("bento")])
        if n == 3:
            first = "bento" if sec > 0 and sec % 3 == 2 else "list_red" if sec > 0 and sec % 3 == 0 else "columns"
            return [_shape(first)] + [_shape(k) for k in ("columns", "bento", "list_red") if k != first]
        return [_shape("bento"), _shape("list_red"), _shape("columns")]
    if t == "explain_table":
        return [_shape("bar_chart")] if _table_bars(scene) else [_shape("table")]
    if t == "explain_fanout":
        first = "top" if scene.get("label") and (sec % 2 == 0 or n >= 3) else "left"
        return [_shape("fanout", first), _shape("fanout", "left" if first == "top" else "top")]
    if t == "explain_flow":
        first = "vertical" if sec > 0 and sec % 2 == 0 else "horizontal"
        return [_shape("timeline", first), _shape("timeline", "horizontal" if first == "vertical" else "vertical")]
    if t == "explain_contrast":
        return [_shape("compare")]
    if t == "explain_callout":
        return [_shape("callout")]
    if t == "explain_checklist":
        return [_shape("label_rows")]
    return []


def valid(shape: object) -> bool:
    """저장된 값의 모양 (kind 는 KINDS, variant 는 그 kind 의 변형). 틀리면 False (렌더러·서버 모두 무시한다)."""
    if not isinstance(shape, dict) or shape.get("kind") not in KINDS:
        return False
    v = shape.get("variant")
    return v is None or v in VARIANTS.get(shape["kind"], ())


def _key(shape: dict | None) -> tuple | None:
    return (shape["kind"], shape.get("variant")) if shape else None


def group(shape: object) -> str | None:
    """모양의 생김새 그룹 (GROUPS 의 키). 표지·틀린 값·변형이 없는 fanout/timeline 은 None (그룹 규칙 제외)."""
    return SHAPE_GROUP.get(_key(shape)) if valid(shape) else None  # type: ignore[arg-type]


def _adj(a: dict | None, b: dict | None) -> int:
    """이웃 두 모양의 반복 비용: 같은 그룹 GROUP_COST + 같은 모양 ADJACENT_COST (어느 쪽이 v4 모양이 아니면 0)."""
    if not a or not b:
        return 0
    ga = group(a)
    return (GROUP_COST if ga and ga == group(b) else 0) + (ADJACENT_COST if _key(a) == _key(b) else 0)


def _repeat(i: int, a: dict | None, b: dict | None) -> dict | None:
    """장면 i (0부터) 와 앞 장면의 반복 경고 {scene(1부터), code, shape, group?}. 반복이 아니면 None."""
    if not valid(a) or not valid(b):
        return None
    g = group(b)
    same_group = g is not None and g == group(a)
    if _key(a) == _key(b):
        return {"scene": i + 1, "code": "v4_shape_repeat", "shape": dict(b), **({"group": g} if same_group else {})}  # type: ignore[arg-type]
    if same_group:
        return {"scene": i + 1, "code": "v4_group_repeat", "shape": dict(b), "group": g, "prev": dict(a)}  # type: ignore[arg-type]
    return None


def assign_shapes(scenes: list[dict]) -> list[dict]:
    """장면마다 v4_shape 를 넣는다 (제자리). 대상이 아닌 장면은 키를 빼고 이웃 계산에서 끊는다.
    남은(피할 수 없던) 이웃 반복 [{scene, code, shape, group?, prev?}] (shape_repeats 와 같은 모양)."""
    opts: list[list[dict | None]] = []
    for sc in scenes:
        cands = candidates(sc) if applies(sc) else []
        opts.append(cands or [None])
    # 동적 계획법 (뒤에서 앞으로 남은 비용을 구하고 앞에서부터 고른다): 비용 = 후보 순서 + 이웃(둘 다 v4 모양) 반복 비용 _adj
    # (같은 그룹 GROUP_COST > 같은 모양 ADJACENT_COST). 비용이 같으면 앞 장면부터 앞 후보 (= 렌더러 규칙 그대로인 장면이 앞쪽에 많다)

    rest: list[list[int]] = [[0] * len(o) for o in opts]  # rest[i][k] = 장면 i 에서 k 를 골랐을 때 i 부터 끝까지 최소 비용
    for i in range(len(opts) - 1, -1, -1):
        for k, cur in enumerate(opts[i]):
            tail = 0 if i == len(opts) - 1 else min(_adj(cur, nxt) + rest[i + 1][j] for j, nxt in enumerate(opts[i + 1]))
            rest[i][k] = k + tail
    pick: list[int] = []
    for i in range(len(opts)):
        if i == 0:
            pick.append(min(range(len(opts[0])), key=lambda k: (rest[0][k], k)))
        else:
            prev = opts[i - 1][pick[-1]]
            pick.append(min(range(len(opts[i])), key=lambda k: (_adj(prev, opts[i][k]) + rest[i][k], k)))
    for i, sc in enumerate(scenes):
        shape = opts[i][pick[i]]
        if shape is None:
            sc.pop(FIELD, None)
        else:
            sc[FIELD] = dict(shape)
    return shape_repeats(scenes)


def refit_shape(scenes: list[dict], i: int) -> bool:
    """장면 i (0부터) 의 저장된 모양을 더 그릴 수 없으면 그 장면만 다시 고른다 (이웃의 저장된 모양은 고정해 피한다). 바꿨으면 True."""
    sc = scenes[i]
    if not applies(sc):
        changed = FIELD in sc
        sc.pop(FIELD, None)
        return changed
    cands = candidates(sc)
    cur = sc.get(FIELD)
    if valid(cur) and any(_key(c) == _key(cur) for c in cands):
        return False
    near = [scenes[j][FIELD] for j in (i - 1, i + 1) if 0 <= j < len(scenes) and valid(scenes[j].get(FIELD))]
    # 이웃과 다른 그룹 > 다른 모양 > 앞 후보 (assign_shapes 와 같은 비용)
    pick = min(cands, key=lambda c: (sum(_adj(n, c) for n in near) + cands.index(c))) if cands else None
    if pick is None:
        changed = FIELD in sc
        sc.pop(FIELD, None)
        return changed
    sc[FIELD] = dict(pick)
    return True


def shape_repeats(scenes: list[dict]) -> list[dict]:
    """저장된 v4_shape 가 바로 앞 장면과 같은 모양·같은 그룹인 곳 (plan.json 경고용, 바꾸지 않는다).
    [{scene(1부터), code: v4_shape_repeat | v4_group_repeat, shape, group?, prev?}]"""
    out = []
    for i in range(1, len(scenes)):
        r = _repeat(i, scenes[i - 1].get(FIELD), scenes[i].get(FIELD))
        if r:
            out.append(r)
    return out

"""배치 버전 4 (renderer/src/v4) 장면 모양을 서버가 정한다: scenes.json 의 선택 키 "v4_shape" = {"kind", "variant"?}.

- 후보(candidates): 장면 하나에 그릴 수 있는 v4 모양을 선호 순서로. 첫 후보 = renderer/src/v4/adapter.ts 가 v4_shape 없이 고르는 모양
  (규칙을 그대로 옮겼다: 수치 감지 METRIC_RE·연도 YEAR_RE·캡션 정리, 3항목 섹션 변주, fanout·flow 변형).
  두 구현이 같은지는 shared/v4_shape_cases.json 을 tests/test_v4_shape.py 와 renderer/scripts/check-v4-adapter.mjs 가 함께 읽어 확인한다.
- 배정(assign_shapes): 덱 순서로 이웃(앞 장면)과 같은 모양(kind + variant)이 이어지지 않게, 후보 순서 비용 + 이웃 반복 비용이
  가장 작은 조합을 고른다 (동적 계획법, 같으면 앞 후보, 무작위 없음). 피할 수 없으면 v4_shape_repeat 경고.
- 장면 하나 편집(refit_shape): 저장된 모양을 더 그릴 수 없을 때만(항목 수·글이 바뀜) 그 장면만 다시 고른다. 이웃의 저장된 모양은 그대로 피한다.
- 렌더러는 props.v4Shape 가 있고 그 장면에 그릴 수 있으면 그 모양, 아니면 지금 adapter 규칙 (되돌리기·옛 작업 대비: 모르는 값은 무시).
대상: layout_version 4 의 설명형·표지 (pipeline/scene.py 가 props.layoutVersion 을 넣는 장면과 같은 조건).
"""

from __future__ import annotations

import math
import re

from media.templates import TEMPLATES

FIELD = "v4_shape"
KINDS = ("cover", "list_red", "columns", "bento", "big_numbers", "bar_chart", "callout", "timeline", "compare", "label_rows",
         "fanout", "table")  # fmt: skip
VARIANTS = {"fanout": ("left", "top"), "timeline": ("horizontal", "vertical")}
ADJACENT_COST = 100  # 이웃 반복 한 곳 (후보 순서 비용보다 훨씬 커서 반복을 먼저 없앤다)

# adapter.ts METRIC_RE·YEAR_RE (JS 정규식은 \d·\b 가 ASCII 라 re.ASCII 로 맞춘다)
METRIC_RE = re.compile(r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(장면|편|번|회|분|초|시간|일|주|개월|명|개|건|단계|가지|배|%|만원|억원|천원|원|MB|GB|KB|TB|px|점)",
                       re.ASCII)  # fmt: skip
YEAR_RE = re.compile(r"\b(19|20)\d{2}\s*년", re.ASCII)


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


def _table_bars(scene: dict) -> bool:
    """adapter.ts extractTableBars 가 막대 그래프로 바꿀 수 있는지."""
    texts, bullets = scene.get("texts"), scene.get("bullets") or []
    if not isinstance(texts, list) or not 2 <= len(texts) <= 4 or len(bullets) != len(texts):
        return False
    first = texts[0] if isinstance(texts[0], list) else []
    vi = 0 if len(first) == 1 else 1 if len(first) == 2 else -1
    if vi < 0:
        return False
    parsed = []
    for i in range(len(bullets)):
        row = texts[i] if isinstance(texts[i], list) else []
        cell = row[vi] if vi < len(row) and isinstance(row[vi], str) else ""
        ms = list(METRIC_RE.finditer(cell))
        if len(ms) != 1:
            return False
        value = float(ms[0].group(1).replace(",", ""))
        if not math.isfinite(value) or value <= 0:
            return False
        parsed.append((value, ms[0].group(2)))
    return all(u == parsed[0][1] for _, u in parsed) and len({v for v, _ in parsed}) >= 2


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
    """그릴 수 있는 v4 모양 (선호 순서, 첫 후보 = adapter.ts 가 v4_shape 없이 고르는 모양). 모르는 템플릿이면 []."""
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


def assign_shapes(scenes: list[dict]) -> list[dict]:
    """장면마다 v4_shape 를 넣는다 (제자리). 대상이 아닌 장면은 키를 빼고 이웃 계산에서 끊는다. 남은 이웃 반복 [{scene, shape}]."""
    opts: list[list[dict | None]] = []
    for sc in scenes:
        cands = candidates(sc) if applies(sc) else []
        opts.append(cands or [None])
    # 동적 계획법 (뒤에서 앞으로 남은 비용을 구하고 앞에서부터 고른다): 비용 = 후보 순서 + 이웃(둘 다 v4 모양)이 같으면 ADJACENT_COST.
    # 비용이 같으면 앞 장면부터 앞 후보 (= 렌더러 규칙 그대로인 장면이 앞쪽에 많다)
    def adj(a: dict | None, b: dict | None) -> int:
        return ADJACENT_COST if a and b and _key(a) == _key(b) else 0

    rest: list[list[int]] = [[0] * len(o) for o in opts]  # rest[i][k] = 장면 i 에서 k 를 골랐을 때 i 부터 끝까지 최소 비용
    for i in range(len(opts) - 1, -1, -1):
        for k, cur in enumerate(opts[i]):
            tail = 0 if i == len(opts) - 1 else min(adj(cur, nxt) + rest[i + 1][j] for j, nxt in enumerate(opts[i + 1]))
            rest[i][k] = k + tail
    pick: list[int] = []
    for i in range(len(opts)):
        if i == 0:
            pick.append(min(range(len(opts[0])), key=lambda k: (rest[0][k], k)))
        else:
            prev = opts[i - 1][pick[-1]]
            pick.append(min(range(len(opts[i])), key=lambda k: (adj(prev, opts[i][k]) + rest[i][k], k)))
    repeats = []
    for i, sc in enumerate(scenes):
        shape = opts[i][pick[i]]
        if shape is None:
            sc.pop(FIELD, None)
        else:
            sc[FIELD] = dict(shape)
            if i > 0 and _key(opts[i - 1][pick[i - 1]]) == _key(shape):
                repeats.append({"scene": i + 1, "shape": dict(shape)})
    return repeats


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
    near = {_key(scenes[j].get(FIELD)) for j in (i - 1, i + 1) if 0 <= j < len(scenes) and valid(scenes[j].get(FIELD))}
    pick = next((c for c in cands if _key(c) not in near), cands[0] if cands else None)
    if pick is None:
        changed = FIELD in sc
        sc.pop(FIELD, None)
        return changed
    sc[FIELD] = dict(pick)
    return True


def shape_repeats(scenes: list[dict]) -> list[dict]:
    """저장된 v4_shape 가 바로 앞 장면과 같은 곳 [{scene(1부터), shape}] (plan.json 경고용, 바꾸지 않는다)."""
    out = []
    for i in range(1, len(scenes)):
        a, b = scenes[i - 1].get(FIELD), scenes[i].get(FIELD)
        if valid(a) and valid(b) and _key(a) == _key(b):
            out.append({"scene": i + 1, "shape": dict(b)})
    return out

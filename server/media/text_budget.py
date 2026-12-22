"""설명형 템플릿의 화면 글 한도: renderer/src/explainer/textBudget.ts 를 그대로 옮긴 것.

글자 수가 아니라 "줄 수"로 정하고, 줄 수는 글자 폭 추정(em)으로 keep-all 줄바꿈을 흉내 내서 센다.
글자 크기는 단계 중 들어가는 가장 큰 값을 고르고, 계약 한도는 "가장 작은 단계로 들어가는지"(반환값 ok)다.
반환 dict 의 키와 값은 TS 함수의 반환 객체와 같다. 두 구현이 같은 결과를 내는지는
shared/explainer_text_budget_cases.json 을 tests/test_text_budget_shared.py 와 renderer/scripts/check-text-budget.mjs 가
함께 읽어 확인한다. TS 쪽을 고치면 여기도 같이 고친다.
"""

NBSP = " "
NARROW = frozenset(f" .,!:;'\"()[]-/·{NBSP}")
WIDE = frozenset("℃㎞")
HANGUL_EM = 0.88


def _is_hangul(ch: str) -> bool:
    return "가" <= ch <= "힣"


def char_em(ch: str) -> float:
    return HANGUL_EM if _is_hangul(ch) else 0.5 if ch in NARROW else 1.5 if ch in WIDE else 1


def _width_em(s: str) -> float:
    w = 0
    for ch in s:  # TS 의 reduce 와 같은 순서로 더한다 (부동소수 결과가 같게)
        w = w + char_em(ch)
    return w


def _words(text: str, mark: str | None = None) -> list[str]:
    """줄바꿈 단위(띄어쓰기 덩어리). mark(밑줄 핵심어)는 nowrap 이라 그 안의 띄어쓰기는 줄바꿈 없는 공백으로 센다."""
    at = text.find(mark) if mark else -1
    glued = text[:at] + NBSP.join(mark.split(" ")) + text[at + len(mark):] if mark and at >= 0 else text
    return [w for w in glued.split(" ") if len(w) > 0]


def estimate_lines(text: str, capacity_em: float, mark: str | None = None) -> int:
    """word-break: keep-all + overflow-wrap: anywhere 흉내: 띄어쓰기 단위로 넘기고, 한 줄보다 긴 덩어리는 글자 단위로 자른다."""
    lines = 1
    used = 0
    for word in _words(text, mark):
        w = _width_em(word)
        need = w if used == 0 else used + char_em(" ") + w
        if need <= capacity_em:
            used = need
            continue
        if used > 0:
            lines += 1
            used = 0
        if w <= capacity_em:
            used = w
            continue
        for ch in word:
            if used + char_em(ch) > capacity_em:
                lines += 1
                used = 0
            used += char_em(ch)
    return lines


def longest_word_em(text: str, mark: str | None = None) -> float:
    return max([0, *(_width_em(w) for w in _words(text, mark))])


# 글 폭(px). 근거는 textBudget.ts 주석과 Architecture.md 7장.
TEXT_W = {"lines": 1360, "hub": 456, "item": 576, "title": 1600, "tableRow": 560, "callout": 1384, "badge": 720,
          "contrast": 688, "contrastLabel": 604, "checklist": 1360}
TABLE_COL_TEXT_W = {2: 264, 3: 224, 4: 184}
TABLE_TEXT_W = {2: 477, 3: 344, 4: 264}  # 글 칸 표(texts): 행 이름 칸과 열 칸이 같은 폭 floor(1600 / (열 수 + 1)) - 안쪽 여백 28 x 2
FLOW_TEXT_W = {2: 456, 3: 376, 4: 256}


def _s(size: int, line_h: int) -> dict:
    return {"size": size, "lineH": line_h}


STEPS = {
    "lines": [_s(48, 70)],
    "hub": [_s(56, 70), _s(48, 60), _s(42, 53)],
    "item": [_s(48, 70), _s(44, 70), _s(40, 70)],
    "tableRow": [_s(48, 70), _s(44, 70), _s(40, 70)],
    "tableCol": [_s(40, 48), _s(36, 44), _s(32, 40)],
    "tableCell": [_s(40, 48), _s(36, 44), _s(32, 40)],
    "flow": [_s(48, 60), _s(44, 56), _s(40, 52)],
    "badge": [_s(80, 96), _s(72, 86), _s(64, 77)],
    "callout": [_s(56, 80), _s(48, 70)],
    "contrast": [_s(48, 60), _s(44, 56), _s(40, 52)],
    "contrastLabel": [_s(40, 52)],
    "checklist": [_s(48, 66), _s(44, 60)],
}
OVER = {"lines": _s(40, 58), "callout": _s(40, 58), "checklist": _s(40, 56)}

LIMITS = {
    "title": {"size": 60, "maxLines": 1},
    "lines": {"maxLinesEach": 2, "maxLinesTotal": 6, "minItems": 1, "maxItems": 4, "markMaxChars": 12},
    "fanout": {"hubMaxLines": 2, "itemMaxLines": 1, "minItems": 2, "maxItems": 4},
    "table": {"rowMaxLines": 1, "colMaxLines": 1, "cellMaxLines": 2, "minRows": 2, "maxRows": 4, "minCols": 2, "maxCols": 4},
    "flow": {"maxLines": 2, "minItems": 2, "maxItems": 4},
    "callout": {"badgeMaxLines": 1, "maxLinesEach": 2, "maxLinesTotal": 4, "minItems": 1, "maxItems": 2},
    "contrast": {"maxLinesEach": 3, "labelMaxLines": 1, "items": 2},
    "checklist": {"maxLinesEach": 2, "maxLinesTotal": 7, "minItems": 3, "maxItems": 5},
}

CELL_VALUES = ("check", "x", "none")


def _cap(text_w: float, size: float) -> float:
    return text_w / size


def _in_range(n: int, lo: int, hi: int) -> bool:
    return lo <= n <= hi


def valid_mark(text: str, mark: object) -> str | None:
    """밑줄 핵심어: 그 문장 안의 부분 문자열이고 12자 이하일 때만 쓴다. 아니면 None (밑줄 없음)."""
    if isinstance(mark, str) and len(mark) > 0 and len(mark) <= LIMITS["lines"]["markMaxChars"] and mark in text:
        return mark
    return None


SNAP_MIN_TOKEN = 2  # 보정에 쓰는 낱말의 최소 글자 수
SNAP_MAX_GAP = 4  # 낱말 사이에 끼어도 되는 글자 수 (조사·어미 정도)
SNAP_MIN_COVER = 0.5  # 낱말 글자 합 / 보정 결과 길이
SNAP_BREAKS = ".,!?;:"


def snap_mark(text: str, mark: object) -> str | None:
    """LLM 이 문장에서 낱말을 빼고 줄여 쓴 밑줄 핵심어를, 문장 안의 연속 구간으로 바꿔 돌려준다. 못 찾으면 None.

    보수 기준: 이미 valid_mark 를 통과하면 보정하지 않는다(None). 띄어쓰기로 나눈 낱말이 2개 이상이고 각 2자 이상이며,
    모두 문장 안에 글자 그대로 같은 순서(겹침 없이)로 있어야 한다. 낱말 사이는 4자 이하이고 . , ! ? ; : 가 없어야 하며,
    결과는 12자 이하이고 낱말 글자 합이 결과 길이의 50% 이상. 후보가 여럿이면 가장 짧은 구간, 그다음 가장 왼쪽.
    결과는 text 의 부분 문자열이라 valid_mark 계약(문장 안 그대로, 12자 이하)을 항상 만족한다.
    """
    if not isinstance(mark, str) or valid_mark(text, mark) is not None:
        return None
    tokens = mark.split()
    if len(tokens) < 2 or any(len(t) < SNAP_MIN_TOKEN for t in tokens):
        return None
    limit = LIMITS["lines"]["markMaxChars"]
    best: tuple[int, int] | None = None  # (길이, 시작)

    def walk(k: int, pos: int, first: int) -> None:
        nonlocal best
        if k == len(tokens):
            span = (pos - first, first)
            if best is None or span < best:
                best = span
            return
        at = text.find(tokens[k], pos)
        while at >= 0:
            gap = text[pos:at] if k > 0 else ""
            if k > 0 and (len(gap) > SNAP_MAX_GAP or any(c in SNAP_BREAKS for c in gap)):
                break  # 더 뒤 위치는 빈틈이 더 커진다
            walk(k + 1, at + len(tokens[k]), at if k == 0 else first)
            at = text.find(tokens[k], at + 1)

    walk(0, 0, 0)
    if best is None:
        return None
    length, begin = best
    snapped = text[begin : begin + length]
    if length > limit or sum(len(t) for t in tokens) / length < SNAP_MIN_COVER:
        return None
    return snapped if valid_mark(text, snapped) else None


def trim_mark(text: str, mark: object) -> str | None:
    """문장 안에 그대로 있지만 12자를 넘는 밑줄 핵심어를, 시작 위치는 두고 12자 이내 마지막 낱말 경계(공백)까지 잘라 돌려준다.

    못 하면 None: 문자열이 아님·문장에 없음·12자 이하(이미 valid_mark 통과)·낱말 경계 없음.
    결과는 2자 이상, 끝의 . , 제거 후에도 낱말 1개 이상이며 text 의 부분 문자열(valid_mark 통과)이다.
    """
    limit = LIMITS["lines"]["markMaxChars"]
    if not isinstance(mark, str) or len(mark) <= limit or mark not in text:
        return None
    head = mark[: limit + 1]  # 12자 다음 글자가 공백이면 12자 전체가 낱말 경계에서 끝난다
    cut = head.rfind(" ")
    if cut <= 0:
        return None
    trimmed = mark[:cut].rstrip().rstrip(".,").rstrip()
    if len(trimmed) < 2 or not trimmed.split():
        return None
    return trimmed if valid_mark(text, trimmed) else None


def _mark_at(marks: list | None, i: int) -> object:
    return marks[i] if marks is not None and i < len(marks) else None


def lines_step(bullets: list[str], marks: list | None = None) -> dict:
    L = LIMITS["lines"]

    def count(size: int) -> list[int]:
        return [estimate_lines(b, _cap(TEXT_W["lines"], size), valid_mark(b, _mark_at(marks, i))) for i, b in enumerate(bullets)]

    count_ok = L["minItems"] <= len(bullets) <= L["maxItems"]
    for s in STEPS["lines"]:
        each = count(s["size"])
        if count_ok and all(n <= L["maxLinesEach"] for n in each) and sum(each) <= L["maxLinesTotal"]:
            return {**s, "lines": each, "ok": True}
    return {**OVER["lines"], "lines": count(OVER["lines"]["size"]), "ok": False}


def hub_step(hub: str) -> dict:
    for s in STEPS["hub"]:
        c = _cap(TEXT_W["hub"], s["size"])
        lines = estimate_lines(hub, c)
        if lines <= LIMITS["fanout"]["hubMaxLines"] and longest_word_em(hub) <= c:
            return {**s, "lines": lines, "ok": True}
    s = STEPS["hub"][-1]
    return {**s, "lines": estimate_lines(hub, _cap(TEXT_W["hub"], s["size"])), "ok": False}


def item_step(items: list[str]) -> dict:
    L = LIMITS["fanout"]
    count_ok = L["minItems"] <= len(items) <= L["maxItems"]
    for s in STEPS["item"]:
        if all(estimate_lines(t, _cap(TEXT_W["item"], s["size"])) <= L["itemMaxLines"] for t in items):
            return {**s, "ok": count_ok}
    return {**STEPS["item"][-1], "ok": False}


def table_step(rows: list[str], columns: list[str], cells: object = None) -> dict:
    L = LIMITS["table"]
    shape_ok = (
        _in_range(len(rows), L["minRows"], L["maxRows"])
        and _in_range(len(columns), L["minCols"], L["maxCols"])
        and isinstance(cells, list)
        and len(cells) == len(rows)
        and all(isinstance(r, list) and len(r) == len(columns) and all(v in CELL_VALUES for v in r) for r in cells)
    )
    col_w = TABLE_COL_TEXT_W.get(len(columns), TABLE_COL_TEXT_W[L["maxCols"]])
    row = next((s for s in STEPS["tableRow"]
                if all(estimate_lines(t, _cap(TEXT_W["tableRow"], s["size"])) <= L["rowMaxLines"] for t in rows)), None)  # fmt: skip
    col = next((s for s in STEPS["tableCol"]
                if all(estimate_lines(t, _cap(col_w, s["size"])) <= L["colMaxLines"] for t in columns)), None)  # fmt: skip
    return {
        "row": row or STEPS["tableRow"][-1],
        "col": col or STEPS["tableCol"][-1],
        "ok": shape_ok and row is not None and col is not None,
    }


def table_text_step(rows: list[str], columns: list[str], texts: object = None) -> dict:
    """글 칸 표(cells 대신 texts): 행 이름·열 이름·칸 글이 모두 같은 폭(TABLE_TEXT_W)에 들어가는 가장 큰 단계를 각각 고른다.
    행 이름 48 -> 44 -> 40 한 줄, 열 이름 40 -> 36 -> 32 한 줄, 칸 글 40 -> 36 -> 32 두 줄 이내이고 단어 중간에서 끊기지 않음 (장면 전체에 한 크기).
    계약 = 가장 작은 단계에서 그렇게 되는 것, 행 2~4개, 열 2~4개, texts 가 행 x 열 문자열이고 빈칸이 아닌 칸이 하나 이상."""
    L = LIMITS["table"]
    shape_ok = (
        _in_range(len(rows), L["minRows"], L["maxRows"])
        and _in_range(len(columns), L["minCols"], L["maxCols"])
        and isinstance(texts, list)
        and len(texts) == len(rows)
        and all(isinstance(r, list) and len(r) == len(columns) and all(isinstance(v, str) for v in r) for r in texts)
    )
    filled = [v for r in texts for v in r if v.strip()] if shape_ok else []
    w = TABLE_TEXT_W.get(len(columns), TABLE_TEXT_W[L["maxCols"]])
    row = next((s for s in STEPS["tableRow"] if all(estimate_lines(t, _cap(w, s["size"])) <= L["rowMaxLines"] for t in rows)), None)
    col = next((s for s in STEPS["tableCol"] if all(estimate_lines(t, _cap(w, s["size"])) <= L["colMaxLines"] for t in columns)), None)
    cell = next((s for s in STEPS["tableCell"]
                 if all(estimate_lines(t, _cap(w, s["size"])) <= L["cellMaxLines"] and longest_word_em(t) <= _cap(w, s["size"]) for t in filled)),
                None)  # fmt: skip
    return {
        "row": row or STEPS["tableRow"][-1],
        "col": col or STEPS["tableCol"][-1],
        "cell": cell or STEPS["tableCell"][-1],
        "ok": shape_ok and bool(filled) and row is not None and col is not None and cell is not None,
    }


def flow_step(steps: list[str]) -> dict:
    L = LIMITS["flow"]
    count_ok = _in_range(len(steps), L["minItems"], L["maxItems"])
    w = FLOW_TEXT_W.get(len(steps), FLOW_TEXT_W[L["maxItems"]])

    def lines_at(size: int) -> int:
        return max([1, *(estimate_lines(t, _cap(w, size)) for t in steps)])

    for s in STEPS["flow"]:
        c = _cap(w, s["size"])
        if all(estimate_lines(t, c) <= L["maxLines"] and longest_word_em(t) <= c for t in steps):
            return {**s, "lines": lines_at(s["size"]), "ok": count_ok}
    s = STEPS["flow"][-1]
    return {**s, "lines": lines_at(s["size"]), "ok": False}


def callout_badge_step(badge: str) -> dict:
    s = next((st for st in STEPS["badge"]
              if estimate_lines(badge, _cap(TEXT_W["badge"], st["size"])) <= LIMITS["callout"]["badgeMaxLines"]), None)  # fmt: skip
    used = s or STEPS["badge"][-1]
    return {
        **used,
        "lines": estimate_lines(badge, _cap(TEXT_W["badge"], used["size"])),
        "ok": s is not None and len(badge.strip()) > 0,
    }


def callout_step(bullets: list[str], marks: list | None = None) -> dict:
    L = LIMITS["callout"]

    def count(size: int) -> list[int]:
        return [estimate_lines(b, _cap(TEXT_W["callout"], size), valid_mark(b, _mark_at(marks, i))) for i, b in enumerate(bullets)]

    count_ok = _in_range(len(bullets), L["minItems"], L["maxItems"])
    for s in STEPS["callout"]:
        each = count(s["size"])
        if count_ok and all(n <= L["maxLinesEach"] for n in each) and sum(each) <= L["maxLinesTotal"]:
            return {**s, "lines": each, "ok": True}
    return {**OVER["callout"], "lines": count(OVER["callout"]["size"]), "ok": False}


def contrast_step(bullets: list[str]) -> dict:
    """explain_contrast 의 [전, 후] 글: 칸마다 3줄 이내이고 단어 중간에서 끊기지 않는 가장 큰 단계."""
    L = LIMITS["contrast"]
    count_ok = len(bullets) == L["items"]

    def count(size: int) -> list[int]:
        return [estimate_lines(b, _cap(TEXT_W["contrast"], size)) for b in bullets]

    for s in STEPS["contrast"]:
        c = _cap(TEXT_W["contrast"], s["size"])
        if all(estimate_lines(b, c) <= L["maxLinesEach"] and longest_word_em(b) <= c for b in bullets):
            return {**s, "lines": count(s["size"]), "ok": count_ok}
    s = STEPS["contrast"][-1]
    return {**s, "lines": count(s["size"]), "ok": False}


def contrast_label_step(labels: list[str]) -> dict:
    """explain_contrast 의 칸 라벨 2개: 40px 한 줄."""
    L = LIMITS["contrast"]
    s = STEPS["contrastLabel"][-1]
    lines = [estimate_lines(t, _cap(TEXT_W["contrastLabel"], s["size"])) for t in labels]
    ok = len(labels) == L["items"] and all(len(t.strip()) > 0 for t in labels) and all(n <= L["labelMaxLines"] for n in lines)
    return {**s, "lines": lines, "ok": ok}


def checklist_step(bullets: list[str]) -> dict:
    """explain_checklist 의 확인 항목: 항목당 2줄, 합계 7줄 안에 들어가는 가장 큰 단계 (48 -> 44, 글 폭 1360px). 계약 = 44px 에서 그렇게 되는 것, 항목 3~5개.
    넘는 입력은 40px 로 줄여 덜 넘치게만 한다 (explain_lines 와 같은 방식)."""
    L = LIMITS["checklist"]

    def count(size: int) -> list[int]:
        return [estimate_lines(b, _cap(TEXT_W["checklist"], size)) for b in bullets]

    count_ok = _in_range(len(bullets), L["minItems"], L["maxItems"])
    for s in STEPS["checklist"]:
        each = count(s["size"])
        if count_ok and all(n <= L["maxLinesEach"] for n in each) and sum(each) <= L["maxLinesTotal"]:
            return {**s, "lines": each, "ok": True}
    return {**OVER["checklist"], "lines": count(OVER["checklist"]["size"]), "ok": False}


def title_fits(title: str) -> bool:
    return estimate_lines(title, _cap(TEXT_W["title"], LIMITS["title"]["size"])) <= LIMITS["title"]["maxLines"]

# ---------------------------------------------------------------------------------------------------------------
# 배치 버전 4 (renderer/src/v4) 글 한도: textBudget.ts 의 v4*Step 을 그대로 옮긴 것.
# 모양마다 글 칸 폭(px)과 높이(px) 안에 들어가는 가장 큰 글자 단계. 첫 단계 = 지금 컴포넌트의 글자 크기, 넘치면 한 단계씩 줄인다.
# 가장 작은 단계에서도 넘치면 ok False (렌더러는 자르지 않고 그 크기로 그린다). 서버 계약(위의 v3 한도)은 바꾸지 않는다.
def _v(size: int, line_h: int) -> dict:
    return {"size": size, "lineH": line_h}


V4_INNER_W = 1680
V4_GAP = 28
V4_CONTENT_H = 500


def _even_w(n: int, gap: int = V4_GAP) -> int:
    return (V4_INNER_W - (n - 1) * gap) // max(n, 1)


V4_STEPS = {
    "columns": [_v(40, 54), _v(36, 48), _v(32, 44), _v(28, 38)],
    "bentoBig": [_v(44, 62), _v(40, 56), _v(36, 50), _v(32, 46), _v(28, 40)],
    "bentoSmall": [_v(42, 56), _v(38, 52), _v(34, 46), _v(30, 42), _v(28, 38)],
    "listRed": [_v(54, 68), _v(48, 60), _v(42, 54), _v(36, 48), _v(30, 40)],
    "labelRows3": [_v(54, 68), _v(48, 60), _v(42, 54), _v(36, 48)],
    "labelRows4": [_v(44, 56), _v(40, 52), _v(36, 46), _v(32, 42), _v(28, 38)],
    "labelRows5": [_v(36, 46), _v(32, 42), _v(28, 38)],
    "fanoutTop3": [_v(42, 56), _v(38, 50), _v(34, 46), _v(30, 40), _v(28, 38)],
    "fanoutTop4": [_v(36, 48), _v(32, 44), _v(28, 38)],
    "fanoutLeft3": [_v(46, 60), _v(42, 56), _v(38, 50), _v(34, 46), _v(30, 40)],
    "fanoutLeft4": [_v(38, 50), _v(34, 46), _v(30, 40), _v(28, 38)],
    "stepTitle": [_v(40, 54), _v(36, 48), _v(32, 44), _v(28, 38)],
    "stepTitleDesc": [_v(38, 50), _v(34, 46), _v(30, 40), _v(28, 38)],
    "stepRow3": [_v(42, 54), _v(38, 50), _v(34, 46), _v(30, 40), _v(28, 38)],
    "stepRow4": [_v(34, 44), _v(30, 40), _v(28, 38)],
    "compare": [_v(42, 60), _v(38, 54), _v(34, 48), _v(30, 42), _v(28, 40)],
    "callout": [_v(88, 114), _v(76, 98), _v(64, 84), _v(56, 74), _v(48, 64)],
    "cover": [_v(120, 140), _v(104, 122), _v(88, 104), _v(76, 90)],
}
V4_TABLE_CELL = {"wide": [36, 32, 28], "dense": [28]}
FANOUT_SHORT_CHARS = 8


def _v4_fit_each(texts: list[str], text_w: float, steps: list[dict], height: float) -> dict:
    for s in steps:
        if all(estimate_lines(t, _cap(text_w, s["size"])) * s["lineH"] <= height for t in texts):
            return {"size": s["size"], "lineH": s["lineH"], "ok": True}
    s = steps[-1]
    return {"size": s["size"], "lineH": s["lineH"], "ok": False}


def v4_columns_step(bullets: list[str]) -> dict:
    return _v4_fit_each(bullets, _even_w(len(bullets)) - 76, V4_STEPS["columns"], 312)


def v4_bento_step(bullets: list[str]) -> dict:
    big = _v4_fit_each(bullets[:1], 624, V4_STEPS["bentoBig"], 306)
    rest = bullets[1:]
    small = _v4_fit_each(rest, 732, V4_STEPS["bentoSmall"], (V4_CONTENT_H - (len(rest) - 1) * V4_GAP) // max(len(rest), 1))
    return {"big": {"size": big["size"], "lineH": big["lineH"]}, "small": {"size": small["size"], "lineH": small["lineH"]},
            "ok": big["ok"] and small["ok"]}  # fmt: skip


def v4_list_red_step(bullets: list[str]) -> dict:
    return _v4_fit_each(bullets, 1508, V4_STEPS["listRed"], V4_CONTENT_H // max(len(bullets), 1))


def v4_label_rows_step(bullets: list[str]) -> dict:
    n = len(bullets)
    text_w = V4_INNER_W - 112 - (260 if n >= 4 else 300) - (40 if n >= 4 else 56)
    row_h = (V4_CONTENT_H - 2 * (16 if n >= 5 else 24)) // max(n, 1)
    steps = V4_STEPS["labelRows5"] if n >= 5 else V4_STEPS["labelRows4"] if n == 4 else V4_STEPS["labelRows3"]
    return _v4_fit_each(bullets, text_w, steps, row_h)


def v4_fanout_step(items: list[str], variant: str) -> dict:
    n = len(items)
    long = [t for t in items if len(t) > FANOUT_SHORT_CHARS]
    if variant == "top":
        return _v4_fit_each(long, _even_w(n) - 80, V4_STEPS["fanoutTop4"] if n >= 4 else V4_STEPS["fanoutTop3"], 196)
    card_h = min(248, (680 - (n - 1) * (22 if n >= 4 else 30)) // max(n, 1))
    return _v4_fit_each(long, 658, V4_STEPS["fanoutLeft4"] if n >= 4 else V4_STEPS["fanoutLeft3"], card_h - 32)


def v4_timeline_step(titles: list[str], descs: list[str], variant: str) -> dict:
    n = len(titles)
    has_desc = any(d.strip() != "" for d in descs)
    vertical = variant == "vertical"
    text_w = 1210 if vertical else _even_w(n) - 68
    height = (V4_CONTENT_H - (n - 1) * (18 if n >= 4 else 26)) // max(n, 1) - 8 if vertical else 240
    desc_lh = 38 if vertical else 40
    desc_gap = 4 if vertical else 14
    if vertical:
        steps = V4_STEPS["stepRow4"] if n >= 4 else V4_STEPS["stepRow3"]
    else:
        steps = V4_STEPS["stepTitleDesc"] if has_desc else V4_STEPS["stepTitle"]

    def need(s: dict, i: int) -> float:
        d = descs[i] if i < len(descs) else ""
        return estimate_lines(titles[i], _cap(text_w, s["size"])) * s["lineH"] + (
            desc_gap + estimate_lines(d, _cap(text_w, 28)) * desc_lh if d.strip() else 0)  # fmt: skip

    for s in steps:
        if all(need(s, i) <= height for i in range(n)):
            return {"size": s["size"], "lineH": s["lineH"], "ok": True}
    s = steps[-1]
    return {"size": s["size"], "lineH": s["lineH"], "ok": False}


def v4_table_step(rows: list[str], columns: list[str], texts: object = None) -> dict:
    n, k = len(rows), len(columns)
    label_w = 320 if k >= 4 else 380 if k == 3 else 420
    col_w = (1584 - label_w - 28 * k) / max(k, 1)
    row_h = min(168, (430 - (n - 1) * (16 if n >= 4 else 22)) // max(n, 1))
    sizes = V4_TABLE_CELL["dense"] if n >= 4 or k >= 4 else V4_TABLE_CELL["wide"]
    cells = [t for r in texts for t in r if isinstance(t, str) and t.strip() != ""] if isinstance(texts, list) else []

    def fits(c: int) -> bool:
        return all(estimate_lines(r, _cap(label_w - 28, c + 4)) * (c + 16) <= row_h for r in rows) and all(
            estimate_lines(t, _cap(col_w, c)) * (c + 12) <= row_h for t in cells)  # fmt: skip

    for c in sizes:
        if fits(c):
            return {"size": c, "labelSize": c + 4, "ok": True}
    c = sizes[-1]
    return {"size": c, "labelSize": c + 4, "ok": False}


def v4_compare_step(items: list[str]) -> dict:
    return _v4_fit_each(items, 652, V4_STEPS["compare"], 298)


V4_CALLOUT = {"top": 180, "height": 680, "padY": 64, "padX": 80, "line": 8, "chipH": 52, "chipGap": 40, "barGap": 32, "barH": 6,
              "subtitleH": 54}  # fmt: skip


def v4_callout_step(lines: list[str], has_subtitle: bool) -> dict:
    c = V4_CALLOUT
    text_w = V4_INNER_W - 2 * c["padX"]
    height = c["height"] - 2 * c["padY"] - c["chipH"] - c["chipGap"] - c["barGap"] - c["barH"] - (
        c["barGap"] + c["subtitleH"] if has_subtitle else 0)  # fmt: skip
    for s in V4_STEPS["callout"]:
        if sum(estimate_lines(t, _cap(text_w, s["size"])) for t in lines) * s["lineH"] <= height:
            return {"size": s["size"], "lineH": s["lineH"], "ok": True}
    s = V4_STEPS["callout"][-1]
    return {"size": s["size"], "lineH": s["lineH"], "ok": False}


def v4_cover_step(title_lines: list[str]) -> dict:
    for s in V4_STEPS["cover"]:
        if all(estimate_lines(t, _cap(1180, s["size"])) <= 1 for t in title_lines):
            return {"size": s["size"], "lineH": s["lineH"], "ok": True}
    s = V4_STEPS["cover"][-1]
    return {"size": s["size"], "lineH": s["lineH"], "ok": False}


# 머리글 제목 (src/v4/common.tsx V4Header): 폭 1680. 한 줄에 들어가면 92 (줄높이 112),
# 아니면 두 줄 안에 들어가는 가장 큰 단계 80/96 -> 72/88 -> 64/78. 제목 시작 y 152 (머리 92 + 라벨 44 + 간격 16),
# 두 줄이면 152 + 96 x 2 = 344 라 본문 시작 380 까지 36px (최소 24). 가장 작은 단계에서도 두 줄을 넘으면 ok False.
V4_TITLE_ONE = {"size": 92, "lineH": 112}
V4_TITLE_TWO = [{"size": 80, "lineH": 96}, {"size": 72, "lineH": 88}, {"size": 64, "lineH": 78}]


def v4_title_step(title: str) -> dict:
    s = V4_TITLE_ONE
    if estimate_lines(title, _cap(V4_INNER_W, s["size"])) <= 1:
        return {"size": s["size"], "lineH": s["lineH"], "lines": 1, "ok": True}
    for s in V4_TITLE_TWO:
        lines = estimate_lines(title, _cap(V4_INNER_W, s["size"]))
        if lines <= 2:
            return {"size": s["size"], "lineH": s["lineH"], "lines": lines, "ok": True}
    s = V4_TITLE_TWO[-1]
    return {"size": s["size"], "lineH": s["lineH"], "lines": estimate_lines(title, _cap(V4_INNER_W, s["size"])), "ok": False}



# 공용 기대값 파일의 함수 이름(TS 이름) -> 구현
BY_TS_NAME = {
    "estimateLines": estimate_lines,
    "longestWordEm": longest_word_em,
    "validMark": valid_mark,
    "linesStep": lines_step,
    "hubStep": hub_step,
    "itemStep": item_step,
    "tableStep": table_step,
    "tableTextStep": table_text_step,
    "flowStep": flow_step,
    "calloutBadgeStep": callout_badge_step,
    "calloutStep": callout_step,
    "contrastStep": contrast_step,
    "contrastLabelStep": contrast_label_step,
    "checklistStep": checklist_step,
    "titleFits": title_fits,
    "v4ColumnsStep": v4_columns_step,
    "v4BentoStep": v4_bento_step,
    "v4ListRedStep": v4_list_red_step,
    "v4LabelRowsStep": v4_label_rows_step,
    "v4FanoutStep": v4_fanout_step,
    "v4TimelineStep": v4_timeline_step,
    "v4TableStep": v4_table_step,
    "v4CompareStep": v4_compare_step,
    "v4CalloutStep": v4_callout_step,
    "v4CoverStep": v4_cover_step,
    "v4TitleStep": v4_title_step,
}

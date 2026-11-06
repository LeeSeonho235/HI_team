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
          "contrast": 688, "contrastLabel": 604}
TABLE_COL_TEXT_W = {2: 264, 3: 224, 4: 184}
FLOW_TEXT_W = {2: 456, 3: 376, 4: 256}


def _s(size: int, line_h: int) -> dict:
    return {"size": size, "lineH": line_h}


STEPS = {
    "lines": [_s(48, 70)],
    "hub": [_s(56, 70), _s(48, 60), _s(42, 53)],
    "item": [_s(48, 70), _s(44, 70), _s(40, 70)],
    "tableRow": [_s(48, 70), _s(44, 70), _s(40, 70)],
    "tableCol": [_s(40, 48), _s(36, 44), _s(32, 40)],
    "flow": [_s(48, 60), _s(44, 56), _s(40, 52)],
    "badge": [_s(80, 96), _s(72, 86), _s(64, 77)],
    "callout": [_s(56, 80), _s(48, 70)],
    "contrast": [_s(48, 60), _s(44, 56), _s(40, 52)],
    "contrastLabel": [_s(40, 52)],
}
OVER = {"lines": _s(40, 58), "callout": _s(40, 58)}

LIMITS = {
    "title": {"size": 60, "maxLines": 1},
    "lines": {"maxLinesEach": 2, "maxLinesTotal": 6, "minItems": 1, "maxItems": 4, "markMaxChars": 12},
    "fanout": {"hubMaxLines": 2, "itemMaxLines": 1, "minItems": 2, "maxItems": 4},
    "table": {"rowMaxLines": 1, "colMaxLines": 1, "minRows": 2, "maxRows": 4, "minCols": 2, "maxCols": 4},
    "flow": {"maxLines": 2, "minItems": 2, "maxItems": 4},
    "callout": {"badgeMaxLines": 1, "maxLinesEach": 2, "maxLinesTotal": 4, "minItems": 1, "maxItems": 2},
    "contrast": {"maxLinesEach": 3, "labelMaxLines": 1, "items": 2},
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


def title_fits(title: str) -> bool:
    return estimate_lines(title, _cap(TEXT_W["title"], LIMITS["title"]["size"])) <= LIMITS["title"]["maxLines"]


# 공용 기대값 파일의 함수 이름(TS 이름) -> 구현
BY_TS_NAME = {
    "estimateLines": estimate_lines,
    "longestWordEm": longest_word_em,
    "validMark": valid_mark,
    "linesStep": lines_step,
    "hubStep": hub_step,
    "itemStep": item_step,
    "tableStep": table_step,
    "flowStep": flow_step,
    "calloutBadgeStep": callout_badge_step,
    "calloutStep": callout_step,
    "contrastStep": contrast_step,
    "contrastLabelStep": contrast_label_step,
    "titleFits": title_fits,
}

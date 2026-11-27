"""문서 흐름 품질 리포트: 장면이 다루는 핵심 내용의 숫자+단위가 화면 글·대본에 있는지, 대본에 근거 없는 수량 표현이 있는지, 근거에 비해 목표 글자 수가 큰지.
도입 항목 수(intro), 정리 항목이 핵심 내용을 그대로 옮겼는지(recap), 화면 글과 같은 자막 줄(subtitle_overlap)도 기록만 한다.

대본 단계가 끝난 뒤 한 번만 계산해 <작업>/video/quality_report.json (새 파일)에 쓴다. 다시 요청하지 않고 막지도 않는다.
safe_quality_report 가 계산·쓰기 전부를 감싸 예외를 로그로만 남기므로 장면·대본 단계의 성공 여부, 재시도, 호출 수, 비용에 영향이 없다.
기존 결과 파일(scenes_input.json, plan.json, 2_script/scenes.json, result.json, status.json, video_result.json)은 읽기만 한다.

대본(2_script/scenes.json)은 발음 교정 전이다 (아라비아 숫자 그대로, 한글 읽기는 음성 단계 media.speech.to_speech).
숫자 추출은 근거 점검(pipeline.outline._NUMBER, 재요청에 쓰임)과 따로 둔다: 그쪽을 바꾸면 장면 단계 재요청 횟수가 바뀐다.

알려진 놓침 (테스트로 고정):
  - 근거 글의 고유어 수("세 가지")는 세지 않는다 (아라비아 숫자만).
  - 대본의 한자어 수("십이 장면", "오 분")와 한글로 풀어 쓴 단위("메가바이트", "퍼센트")는 정규화하지 않아 in_script 가 false 가 될 수 있다.
    그러면 missing 이 실제보다 많게 나올 수 있다 (리포트·경고에만 영향).
"""

import json
import logging
import os
import re
import time
from pathlib import Path

from core import proc

log = logging.getLogger(__name__)

REPORT_NAME = "quality_report.json"
REPORT_VERSION = 1
LENGTH_FLAG_RATIO = 1.5  # 목표 글자 수 / 근거 글자 수(공백 제외) 가 이보다 크면 표시 (덧붙임 원인 확인용, 실제 분포를 보고 다시 정한다)
THIN_SOURCE_CHARS = 30  # 본문 장면의 핵심 내용 글(공백 제외)이 이보다 짧으면 thin_source (대본이 덧붙일 여지가 큼)
MAX_INPUT_CHARS = 200_000  # 근거 + 화면 + 대본 합계가 이보다 크면 계산하지 않는다 (시간 상한)

# 숫자 뒤 단위 (가장 긴 것부터 맞춘다). 라틴 단위는 대소문자 구분 없음.
UNITS = ("개월", "시간", "장면", "가지", "페이지", "퍼센트포인트", "MB", "GB", "KB", "TB", "명", "장", "편", "번", "개", "일", "주", "년", "월",
         "분", "초", "회", "차", "쪽", "줄", "자", "배", "원", "층", "권", "대", "곳", "건", "살", "점", "%")  # fmt: skip
_UNITS_SORTED = sorted(UNITS, key=len, reverse=True)
# 단위 뒤에 와도 되는 조사·어미 (그 밖의 한글이 붙으면 단위가 아니다: "10 개발" 의 "개" 는 단위가 아님)
TAILS = ("까지", "부터", "이상", "이하", "초과", "미만", "이내", "마다", "동안", "짜리", "정도", "만큼", "처럼", "으로", "에서", "에게", "보다",
         "이에요", "예요", "입니다", "이며", "이고", "이나", "이라", "인", "당", "씩", "을", "를", "이", "가", "은", "는", "의", "에", "와", "과",
         "로", "도", "만", "쯤", "뿐", "나", "랑", "고", "며", "내", "중", "전", "후")  # fmt: skip
_TAILS_SORTED = sorted(TAILS, key=len, reverse=True)

_MARKER = re.compile(r"\{\{[^{}]*\}\}")
_NUMBER = re.compile(r"(?<![0-9A-Za-z.,])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?![0-9])")
_HANGUL = re.compile(r"[가-힣]")

# 고유어 수 (1~99). 대본의 "열두 장면" -> 12장면 처럼 뒤에 알려진 단위가 붙을 때만 바꾼다.
_ONES = {"한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9}
_TENS = {"열": 10, "스물": 20, "서른": 30, "마흔": 40, "쉰": 50, "예순": 60, "일흔": 70, "여든": 80, "아흔": 90}
NATIVE_NUMBERS: dict[str, int] = {"스무": 20, **_ONES, **_TENS}
NATIVE_NUMBERS.update({t + o: tv + ov for t, tv in _TENS.items() for o, ov in _ONES.items()})
_NATIVE = re.compile(r"(?<![가-힣])(" + "|".join(sorted(NATIVE_NUMBERS, key=len, reverse=True)) + r")( ?)")

# script_check(b) 에서 잡지 않는 굳은 표현 (뜻이 수량이 아니거나 너무 흔하다)
COUNT_PHRASE_IGNORE = ("한 가지", "한가지", "한 번", "한번", "한편", "한 마디", "한마디", "한 쪽", "한쪽", "한 번에", "한번에", "한꺼번에", "한 걸음")
# 목록을 세는 말: 숫자(고유어 포함) 뒤에 붙으면 script_check 에서 뺀다 ("세 가지", "두 곳", "두 갈래", "3단계")
LIST_COUNT_WORDS = ("가지", "곳", "갈래", "단계", "부분", "종류", "가닥", "측면")
# "네" 는 대답("네 맞아요"), "열" 은 열다·열(column)과 섞여 잡음이 커서 뺀다 ("열" 은 알려진 단위가 붙을 때만 수: native_spans)
_COUNT_PHRASE_WORDS = tuple(w for w in NATIVE_NUMBERS if w not in ("네", "열"))


# ---------------------------------------------------------------- 추출


def _unit_at(text: str, pos: int) -> tuple[str, int] | None:
    """pos 에서 시작하는 단위와 그 끝. 단위 뒤가 글 끝·한글이 아닌 글자·조사면 단위로 본다."""
    for u in _UNITS_SORTED:
        if text[pos:pos + len(u)].lower() == u.lower():
            end = pos + len(u)
            rest = text[end:]
            if not rest or not _HANGUL.match(rest[0]) or any(rest.startswith(t) for t in _TAILS_SORTED):
                return u, end
    return None


def normalize(token: str) -> str:
    """쉼표·공백 제거, 라틴 단위는 대문자 ("1,000원" = "1000원", "30 mb" = "30MB")."""
    t = token.replace(",", "").replace(" ", "")
    m = re.match(r"(\d+(?:\.\d+)?)(.*)", t)
    if not m:
        return t
    unit = m.group(2)
    return m.group(1) + (unit.upper() if unit.isascii() else unit)


def number_of(norm: str) -> str:
    m = re.match(r"\d+(?:\.\d+)?", norm)
    return m.group(0) if m else norm


_LATIN_BEFORE = re.compile(r"[A-Za-z] ?$")  # "Windows 10", "Dense 64", "el2"
_JE_BEFORE = re.compile(r"(?<![가-힣])제 ?$")  # "제1편", "제 3권" (번호). "문제3개" 의 "제" 는 낱말 끝이라 번호가 아니다


_DOTTED_DATE = re.compile(r"\d{4}[.\-/]\d{1,2}[.\-/]\d{1,2}")
_MONTH_BEFORE = re.compile(r"(?<![0-9])(?:1[0-2]|0?[1-9])월 ?$")


def check_excluded(text: str, start: int, bare: bool, unit: str | None = None, end: int | None = None) -> str | None:
    """script_check(a) 에서 빼는 숫자인지와 그 이유.
    단위 없는 숫자, 라틴 글자 바로 뒤(띄어쓰기 한 칸 허용)의 숫자, "제N" 번호, 목록 세는 말(가지·곳·…),
    날짜(4자리 연도 N년, 월 N월, 월과 함께 쓴 N일, 점·하이픈 날짜, 시각 HH:MM). 기간(N개월, 혼자 쓴 N일·N년·N주)은 계속 확인한다."""
    num = text[start:end] if end is not None else ""
    around = text[max(0, start - 11):start + 11]
    if any(m.start() <= start - max(0, start - 11) < m.end() for m in _DOTTED_DATE.finditer(around)):
        return "date_dotted"
    if text[max(0, start - 1):start] == ":" or re.match(r"\d{1,2}:\d{2}", text[start:start + 5]):
        return "time"
    if bare:
        return "bare"
    if unit in LIST_COUNT_WORDS:
        return "list_count"
    digits = re.match(r"\d+", num.replace(",", "")) if num else None
    if unit == "년" and digits and len(digits.group(0)) == 4:
        return "date_year"
    if unit == "월":
        return "date_month"
    if unit == "일" and _MONTH_BEFORE.search(text[max(0, start - 4):start]):
        return "date_month_day"
    before = text[max(0, start - 3):start]
    if _LATIN_BEFORE.search(before):
        return "after_latin"
    if _JE_BEFORE.search(text[max(0, start - 3):start]):
        return "je_number"
    return None


def extract_numbers(text: str, keep=None) -> list[dict]:  # noqa: ANN001
    """아라비아 숫자 + (있으면) 단위. [{"token", "norm", "bare"}], 같은 norm 은 한 번만.
    keep(text, start, bare, unit, end) 가 False 인 자리는 건너뛴다 (같은 숫자의 다른 자리는 그대로 본다)."""
    out: dict[str, dict] = {}
    for m in _NUMBER.finditer(text):
        end = m.end()
        unit = None
        for skip in (0, 1):  # 숫자 바로 뒤 또는 띄어쓰기 한 칸 뒤의 단위
            if skip and text[end:end + 1] != " ":
                break
            found = _unit_at(text, end + skip)
            if found:
                unit, end = found[0], found[1]
                break
        if keep is not None and not keep(text, m.start(), unit is None, unit, end):
            continue
        token = text[m.start():end]
        norm = normalize(token)
        out.setdefault(norm, {"token": token, "norm": norm, "bare": unit is None})
    return list(out.values())


def native_spans(text: str) -> list[dict]:
    """고유어 수 + 알려진 단위 ("열두 장면" -> 12장면). 서수("두 번째")와 붙여 쓴 "한편"·"한번" 같은 굳은 표현은 뺀다."""
    out = []
    for m in _NATIVE.finditer(text):
        word, space = m.group(1), m.group(2)
        if word == "한" and not space:  # "한편", "한번", "한쪽" 같이 붙여 쓴 말은 수가 아니다
            continue
        found = _unit_at(text, m.end())
        if not found:
            continue
        unit, end = found
        if text.startswith("째", end):  # 서수
            continue
        value = NATIVE_NUMBERS[word]
        out.append({"token": text[m.start():end], "norm": f"{value}{unit.upper() if unit.isascii() else unit}", "value": value, "unit": unit, "bare": False})
    return out


def strip_markers(script: str) -> str:
    return _MARKER.sub("", script or "")


def script_numbers(script: str, for_check: bool = False) -> list[dict]:
    """대본(마커 뺌)의 숫자: 아라비아 숫자 + 고유어 수(알려진 단위가 붙은 것만).
    for_check: script_check(a) 용. check_excluded 에 걸리는 자리는 빼고, 고유어 수도 목록 세는 말("세 가지")이면 뺀다."""
    clean = strip_markers(script)
    nums = extract_numbers(clean, keep=(lambda t, s, b, u, e: check_excluded(t, s, b, u, e) is None) if for_check else None)
    seen = {n["norm"] for n in nums}
    for n in native_spans(clean):
        if for_check and n["unit"] in LIST_COUNT_WORDS:
            continue
        if n["norm"] not in seen:
            seen.add(n["norm"])
            nums.append(n)
    return nums


def count_phrases(script: str, hay: str) -> list[dict]:
    """script_check(b): 고유어 수 + 단위가 아닌 낱말 ("한 영상에"). 무시 목록, 서수, 근거 글에 이미 있는 표현은 뺀다."""
    clean = strip_markers(script)
    masked = clean
    for ph in sorted(COUNT_PHRASE_IGNORE, key=len, reverse=True):
        masked = masked.replace(ph, " " * len(ph))
    pat = re.compile(r"(?<![가-힣])(" + "|".join(sorted(_COUNT_PHRASE_WORDS, key=len, reverse=True)) + r") ([가-힣]+)")
    out, seen = [], set()
    squashed_hay = hay.replace(" ", "")
    for m in pat.finditer(masked):
        word, nxt = m.group(1), m.group(2)
        if _unit_at(masked, m.start(2)) or re.match(r"[가-힣]{0,2}째", nxt):  # 단위가 붙으면 수량(a 에서 본다), 서수("두 번째")는 잡지 않는다
            continue
        if nxt.startswith(LIST_COUNT_WORDS):  # 목록 세는 말 ("두 갈래로", "세 단계")
            continue
        phrase = f"{word} {nxt}"
        stems = [nxt[:k] for k in range(len(nxt), min(2, len(nxt)) - 1, -1)]  # "계정당" -> 계정당, 계정 (근거 "한 계정" 이면 있는 표현)
        if any(f"{word}{s}" in squashed_hay for s in stems):
            continue
        if phrase not in seen:
            seen.add(phrase)
            out.append({"text": phrase, "kind": "count_phrase", "status": "확인 필요"})
    return out


# ---------------------------------------------------------------- 장면 하나


def screen_text(scene: dict) -> str:
    parts: list[str] = [scene.get("title") or "", *(scene.get("bullets") or [])]
    for k in ("hub", "badge"):
        if isinstance(scene.get(k), str):
            parts.append(scene[k])
    for k in ("columns", "labels"):
        parts += [v for v in scene.get(k) or [] if isinstance(v, str)]
    for k in ("cells", "texts"):
        parts += [v for row in scene.get(k) or [] if isinstance(row, list) for v in row if isinstance(v, str)]
    return "\n".join(p for p in parts if isinstance(p, str))


def scene_entry(n: int, scene: dict, row: dict, script: str, point_text: str, chunk_text: str, source_text: str) -> dict:
    """n 은 1부터. point_text: 그 장면 핵심 내용 글 (세는 숫자는 여기서만), chunk_text: 인용 조각 전체 (조각에만 있는 숫자는 기록만, 대본 확인의 근거)."""
    role = scene.get("role") or row.get("role") or "body"
    target = scene.get("target_chars")
    src_chars = len(re.sub(r"\s", "", source_text or point_text or ""))
    ratio = round(target / src_chars, 2) if isinstance(target, int) and src_chars else None
    # 도입은 근거가 목차 제목뿐이라 거의 항상 기준을 넘는다: ratio 는 기록하고 flag 에서만 뺀다
    length = {"target_chars": target, "source_chars": src_chars, "ratio": ratio,
              "flag": role != "intro" and ratio is not None and ratio > LENGTH_FLAG_RATIO}  # fmt: skip
    if role == "body":
        length["point_chars"] = len(re.sub(r"\s", "", point_text or ""))
        length["thin_source"] = length["point_chars"] < THIN_SOURCE_CHARS
    entry: dict = {"scene": n, "role": role, "template": scene.get("template"), "points": list(row.get("points") or []),
                   "sources": list(row.get("sources") or []), "length": length}  # fmt: skip
    if role in ("intro", "outro"):
        entry.update(numbers=None, missing=[], screen_missing=[], source_only=[], script_check=[], skipped="intro_outro")
        return entry
    screen = screen_text(scene)
    screen_nums = extract_numbers(screen) + native_spans(screen)
    s_nums = script_numbers(script)
    screen_norms, script_norms = {x["norm"] for x in screen_nums}, {x["norm"] for x in s_nums}
    screen_vals, script_vals = {number_of(x) for x in screen_norms}, {number_of(x) for x in script_norms}

    def where(tok: dict) -> dict:
        if tok["bare"]:
            on_s, in_s = number_of(tok["norm"]) in screen_vals, number_of(tok["norm"]) in script_vals
        else:
            on_s, in_s = tok["norm"] in screen_norms, tok["norm"] in script_norms
        only = [w for w, vals, ok in (("screen", screen_vals, on_s), ("script", script_vals, in_s)) if not ok and number_of(tok["norm"]) in vals]
        status = "ok" if on_s else ("screen_missing" if in_s else "missing")
        return {"token": tok["token"], "norm": tok["norm"], "bare": tok["bare"], "on_screen": on_s, "in_script": in_s, "status": status,
                "match": "exact" if (on_s or in_s) else ("number_only" if only else "none"), **({"number_only": only} if only else {})}  # fmt: skip

    counted = [{**where(t), "from": "point"} for t in extract_numbers(point_text)]
    counted_norms = {c["norm"] for c in counted}
    source_only = [{**where(t), "from": "source"} for t in extract_numbers(chunk_text) if t["norm"] not in counted_norms]
    hay = "\n".join([point_text, chunk_text, screen])
    hay_norms = {x["norm"] for x in extract_numbers(hay)}
    check = []
    for t in script_numbers(script, for_check=True):  # script_check(a): 근거에 없는 숫자 (고유어 1 은 "한 명" 같은 말이라 잡지 않는다)
        if t.get("value") == 1:
            continue
        if t["norm"] not in hay_norms:
            check.append({"text": t["token"], "norm": t["norm"], "kind": "number", "status": "확인 필요"})
    check += count_phrases(script, hay)
    entry.update(numbers=counted, missing=[c["token"] for c in counted if c["status"] == "missing" and not c["bare"]],
                 screen_missing=[c["token"] for c in counted if c["status"] == "screen_missing" and not c["bare"]],
                 source_only=source_only, script_check=check)  # fmt: skip
    return entry


# ---------------------------------------------------------------- 도입·정리·자막 (기록만)

RECAP_OVERLAP_FLAG = 0.6  # 정리 항목 3-gram 중 목차 핵심 내용 글에 있는 비율이 이 이상이면 "거의 그대로" (PR 3 계획의 측정 정의)
SUBTITLE_OVERLAP_FLAG = 0.7  # 자막 한 줄의 3-gram 중 같은 장면 화면 글에 있는 비율이 이 이상이면 "화면 글과 같은 자막"
SUBTITLE_MIN_CHARS = 6  # 이보다 짧은 자막 줄(공백·문장부호 제외)은 세지 않는다
_GRAM_STRIP = re.compile(r"\{\{e\d+\}\}|[\s\W_]+")


def _grams(text: str, n: int = 3) -> set[str]:
    t = _GRAM_STRIP.sub("", text or "")
    return {t[i : i + n] for i in range(len(t) - n + 1)} if len(t) >= n else ({t} if t else set())


def contain(text: str, hay: set[str], n: int = 3) -> float:
    """text 의 n-gram 중 hay 에 있는 비율 (공백·문장부호·마커 제외). text 가 비면 0."""
    g = _grams(text, n)
    return len(g & hay) / len(g) if g else 0.0


def intro_entry(outline: dict, scenes_input: list[dict]) -> dict | None:
    """도입 항목 수: 섹션 2~4개면 섹션 수, 섹션 1개면 핵심 내용 2~4개 주제어(그 수), 그 밖에는 기대값 없음 (match null)."""
    if not scenes_input or scenes_input[0].get("role") != "intro":
        return None
    secs = outline.get("sections") or []
    n_points = sum(len(sec.get("points") or []) for sec in secs)
    expected = len(secs) if 2 <= len(secs) <= 4 else (n_points if len(secs) == 1 and 2 <= n_points <= 4 else None)
    items = len(scenes_input[0].get("bullets") or [])
    return {"sections": len(secs), "points": n_points, "items": items, "expected": expected,
            "match": None if expected is None else items == expected, "template": scenes_input[0].get("template")}  # fmt: skip


def recap_entry(outline: dict, scenes_input: list[dict]) -> dict | None:
    """정리 항목이 목차 핵심 내용 글을 거의 그대로 옮겼는지 (항목마다 3-gram 포함률, 핵심 내용 전체 대비)."""
    if not scenes_input or scenes_input[-1].get("role") != "outro":
        return None
    hay: set[str] = set()
    for sec in outline.get("sections") or []:
        for pt in sec.get("points") or []:
            hay |= _grams(pt.get("text") or "")
    items = [b for b in scenes_input[-1].get("bullets") or [] if isinstance(b, str)]
    overlap = [round(contain(b, hay), 2) for b in items]
    over = sum(v >= RECAP_OVERLAP_FLAG for v in overlap)
    return {"items": len(items), "overlap": overlap, "over": over, "ratio": round(over / len(items), 2) if items else None,
            "items_with_number": sum(bool(re.search(r"\d", b)) for b in items), "flag": over > 0,
            "template": scenes_input[-1].get("template")}  # fmt: skip


def subtitle_overlap(scenes_input: list[dict], script_scenes: list[dict]) -> dict:
    """대본에서 자막 줄(media.subtitles.scene_subtitles 와 같은 나누기, 기본 크기)을 만들어 같은 장면 화면 글과 겹치는 줄을 센다.
    음성 전이라 시각이 없어 초 대신 글자 비율이다 (줄 나누기는 시각과 무관)."""
    from media.cues import parse_markers
    from media.subtitles import scene_subtitles

    rows, total, over, chars, over_chars = [], 0, 0, 0, 0
    for i, sc in enumerate(scenes_input):
        script = script_scenes[i].get("script", "") if i < len(script_scenes) else ""
        if not script:
            continue
        parsed = parse_markers(script)
        cues = scene_subtitles(parsed.clean_text, [m.char_index for m in parsed.markers], None, 1.0).cues
        hay = _grams(screen_text(sc))
        n = k = 0
        for c in cues:
            text = " ".join(c["lines"])
            size = len(_GRAM_STRIP.sub("", text))
            if size < SUBTITLE_MIN_CHARS:
                continue
            n += 1
            chars += size
            if contain(text, hay) >= SUBTITLE_OVERLAP_FLAG:
                k += 1
                over_chars += size
        total += n
        over += k
        rows.append({"scene": i + 1, "role": sc.get("role"), "cues": n, "over": k})
    return {"basis": "script_cues", "threshold": SUBTITLE_OVERLAP_FLAG, "cues": total, "over": over,
            "ratio": round(over / total, 2) if total else None, "chars_ratio": round(over_chars / chars, 2) if chars else None,
            "scenes": rows}  # fmt: skip


# ---------------------------------------------------------------- 리포트


def build_report(outline: dict, chunk_text, scenes_input: list[dict], plan: dict, script_scenes: list[dict],  # noqa: ANN001
                 script_result: dict | None = None) -> dict:
    """chunk_text(cid) -> 조각 글. 장면 하나가 실패하면 그 장면만 errors 에 남긴다.

    script_result: 2_script/result.json (있으면). 빠진 마커를 넣어 통과한 장면 경고(warnings 의 "marker_autofixed: scene N, e3")를 옮겨 싣는다."""
    points = {p["id"]: p["text"] for sec in outline.get("sections", []) for p in sec.get("points", [])}
    rows = plan.get("scenes") or []
    size = sum(len(json.dumps(x, ensure_ascii=False)) for x in (scenes_input, script_scenes))
    report: dict = {"version": REPORT_VERSION, "kind": "quality_report",
                    "outline_sha256": (outline.get("review") or {}).get("content_sha256"),
                    "constants": {"length_flag_ratio": LENGTH_FLAG_RATIO, "length_flag_skips": ["intro"], "thin_source_chars": THIN_SOURCE_CHARS},
                    "scenes": [], "errors": []}  # fmt: skip
    if size > MAX_INPUT_CHARS:
        report["skipped"] = "too_large"
    else:
        for i, sc in enumerate(scenes_input):
            try:
                row = rows[i] if i < len(rows) else {}
                script = script_scenes[i].get("script", "") if i < len(script_scenes) else ""
                pt = "\n".join(points.get(pid, "") for pid in row.get("points") or [])
                ct = "\n".join(chunk_text(cid) for cid in row.get("sources") or [])
                report["scenes"].append(scene_entry(i + 1, sc, row, script, pt, ct, sc.get("source_text") or ""))
            except Exception as e:  # noqa: BLE001  (장면 하나만 건너뛴다)
                report["errors"].append({"scene": i + 1, "error": type(e).__name__})
    for key, fn in (("intro", lambda: intro_entry(outline, scenes_input)), ("recap", lambda: recap_entry(outline, scenes_input)),
                    ("subtitle_overlap", lambda: subtitle_overlap(scenes_input, script_scenes))):  # fmt: skip
        if report.get("skipped"):
            break
        try:
            report[key] = fn()
        except Exception as e:  # noqa: BLE001  (기록만: 하나가 실패해도 나머지는 쓴다)
            report["errors"].append({"part": key, "error": type(e).__name__})
    sc_list = report["scenes"]
    report["summary"] = {
        "scenes": len(scenes_input),
        "numbers": sum(len(s["numbers"] or []) for s in sc_list),
        "bare_numbers": sum(1 for s in sc_list for n in s["numbers"] or [] if n["bare"]),  # 기록만 (missing·screen_missing 에 세지 않는다)
        "missing": sum(len(s["missing"]) for s in sc_list),
        "screen_missing": sum(len(s["screen_missing"]) for s in sc_list),
        "scenes_with_missing": [s["scene"] for s in sc_list if s["missing"]],
        "scenes_with_screen_missing": [s["scene"] for s in sc_list if s["screen_missing"]],
        "script_check": sum(len(s["script_check"]) for s in sc_list),
        "length_flag": [s["scene"] for s in sc_list if s["length"]["flag"]],
        "thin_source": [s["scene"] for s in sc_list if s["length"].get("thin_source")],
        "errors": len(report["errors"]),
        "marker_autofixed": [w for w in (script_result or {}).get("warnings") or [] if isinstance(w, str) and w.startswith("marker_autofixed")],
    }
    return report


def write_report(out_dir: Path, report: dict) -> Path:
    path = Path(out_dir) / REPORT_NAME
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)  # 반쯤 쓴 임시 파일을 남기지 않는다
        raise
    return path


def _read(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def safe_quality_report(out_dir: Path, ctx, scenes_dir: Path, script_dir: Path) -> dict | None:  # noqa: ANN001
    """계산·쓰기 전부를 감싼다. 어떤 예외도 밖으로 내보내지 않고 로그만 남긴다 (KeyboardInterrupt 같은 BaseException 은 그대로)."""
    job = (proc.bound_token() or "-")[:8]
    t0 = time.monotonic()
    try:
        scenes_input = _read(Path(scenes_dir) / "scenes_input.json")["scenes"]
        plan = _read(Path(scenes_dir) / "plan.json")
        script_scenes = _read(Path(script_dir) / "scenes.json")["scenes"]
        result_path = Path(script_dir) / "result.json"
        script_result = _read(result_path) if result_path.is_file() else None
        report = build_report(ctx.outline, ctx.chunk_text, scenes_input, plan, script_scenes, script_result)
        write_report(Path(out_dir), report)
    except Exception as e:  # noqa: BLE001
        log.warning("job %s quality report skipped: %s", job, type(e).__name__)
        return None
    s = report["summary"]
    for w in s["marker_autofixed"]:  # 장면 번호와 마커 번호만 (본문 없음)
        log.warning("job %s quality: %s", job, w)
    for e in report["scenes"]:
        if e["missing"] or e["screen_missing"] or e["script_check"]:
            log.warning("job %s quality: scene %d missing %d, screen_missing %d, script_check %d", job, e["scene"],
                        len(e["missing"]), len(e["screen_missing"]), len(e["script_check"]))  # fmt: skip
    log.info("job %s quality report: scenes %d, missing %d, screen_missing %d, script_check %d, length_flag %d, %.0fms", job, s["scenes"],
             s["missing"], s["screen_missing"], s["script_check"], len(s["length_flag"]), (time.monotonic() - t0) * 1000)  # fmt: skip
    intro, recap, subs = report.get("intro") or {}, report.get("recap") or {}, report.get("subtitle_overlap") or {}
    log.info("job %s quality report: intro items %s/%s, recap over %s/%s, subtitle over %s/%s", job, intro.get("items"), intro.get("expected"),
             recap.get("over"), recap.get("items"), subs.get("over"), subs.get("cues"))  # fmt: skip
    return report

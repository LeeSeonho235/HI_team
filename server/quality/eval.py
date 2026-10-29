"""대본 평가: 코드 검사 + 독립 에이전트 채점 → eval.md (사람이 읽는 보고서), eval.json, scripts.txt (슬라이드별 대본).

  .venv/bin/python -m quality.eval <생성 폴더> [--input scenes_input.json] [--judge-model haiku] [--no-judge]

<생성 폴더> 는 script_gen 출력(scenes.json, result.json). quality.generate 출력이면 generate_meta.json 의 시간 기록과
입력 경로를 쓰고, 아니면(mock·API 실행) --input 으로 script_gen 입력을 준다.

채점은 규칙으로 한다:
- 코드 검사: 파이프라인과 같은 hard 검사, soft 검사, 품질 검사 C1~C7 (설계안 v0.2 4-1). 숫자로 센다.
- 독립 에이전트: 대본을 쓴 호출과 따로, 원문과 대본만 받아 J1~J8 을 pass/fail 로 판정한다 (prompts/judge.md).
  fail 의 인용이 대본(J3·J7 은 원문·키워드)에 실제로 있는지 코드가 다시 확인한다.
- 강의 전체: 목표 분량(D1), 변환에서 빠진 슬라이드(D2, deck dry-run 의 plan.json), 에이전트 1회로 G1~G4.
- 씬 등급: 치명(hard 위반, 근거 없는 값 C3, J1, J2) 하나라도 있으면 C, 그 밖의 문제만 있으면 B, 없으면 A.
"""

import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from media.cues import CueMarkerError, parse_markers
from media.explainer import is_explainer
from media.speech import to_speech
from pipeline.outline import has_word, key_words, squash
from pipeline.script_gen import (
    MAX_COMMA_ITEMS,
    MAX_RUN_CHARS,
    MAX_SENTENCE_CHARS,
    MIN_SENTENCE_CHARS,
    _fill,
    length_range,
    pace_violations,
    scene_markers,
    WARNABLE_KINDS,
    soft_violations,
    split_sentences,
    validate_script,
)
from providers.base import LLMProvider
from providers.llm.claude import LLMError, LLMResponseError
from quality.claude_code import DEFAULT_EFFORT, DEFAULT_MODEL, EFFORTS, ClaudeCodeLLM
from quality.generate import META_NAME, SECONDS_PER_CHAR

JUDGE_PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "judge.md"
LENGTH_GOAL_TOLERANCE = 0.10  # D1: 전체 예상 음성 길이가 목표 분량 ±10% 안
KEYWORD_HIT_RATIO = 0.5  # C8: 화면 키워드 한 줄의 낱말 중 이 비율 이상이 대본에 나오면 반영으로 본다
MARKER_WORD_WINDOW = 20  # C2: 마커 뒤 이 글자 수 안에 키워드 낱말이 있어야 한다
SOURCE_EXCERPT_CHARS = 300  # eval.md 에 보여 줄 원문 길이

_MARKER = re.compile(r"\{\{(e\d+)\}\}")
_SPACE_OK_BEFORE = "\"'“‘(「『"
_LIST_END = re.compile(r"(?:함|됨|임|음)$")  # 개조식 종결 (~함. ~됨.)
_BRACKET = re.compile(r"[()\[\]{}（）]")
_SYMBOL = re.compile(r"[/~→]|->")
_URL = re.compile(r"https?://|www\.", re.IGNORECASE)
_SENTENCE_END = re.compile(r"(?<=[.?!])\s+")  # scripts.txt 줄 나눔: 뒤에 공백이 오는 끝맺음만 ("0.002" 는 나누지 않는다)
# C9: 발표 자료의 흔적 (슬라이드·페이지 번호를 말하는 대본)
# C10: 말투 (문장 끝으로 센다). 해요체 "~요", 합니다체 "~니다/~니까", 맞장구·감탄 말투는 따로 센다.
# 물음표로 끝나는 문장은 "질문"으로 따로 센다 (합니다체 장면의 "있으신가요?"도 "요"로 끝나 해요체로 잘못 세지 않게)
# C13: 역할별 말투 (script.md role:* 문구와 같다). 도입·마무리는 합니다체, 본론은 해요체. 질문·기타 문장은 보지 않는다
ROLE_TONE = {"intro": "hapnida", "body": "haeyo", "outro": "hapnida"}
TONE_TEXT = {"haeyo": "해요체", "hapnida": "합니다체"}
_CASUAL_END = re.compile(r"(?:거든요|잖아요|죠|네요|답니다)$")
_HAPNIDA_END = re.compile(r"(?:니다|니까)$")
# C11: 번호로 세는 순서 표현 (첫째, 두 번째, 1번). "한 번" 같은 횟수는 숫자가 아니라 세지 않는다
_ORDINAL = re.compile(r"(?<![가-힣])(?:첫째|둘째|셋째|넷째|다섯째)|(?:(?<![가-힣])(?:첫|두|세|네|다섯)|\d+)\s*번째|(?<![\d.])\d+\s*번(?![가-힣])")
# C12: 문장 끝 부호 뒤에 띄어쓰기 없이 한글이 붙음 ("있어요.다음으로"). 숫자·영어("0.5", "Node.js")는 보지 않는다
_NO_SPACE_AFTER_END = re.compile(r"[가-힣][.?!](?=[가-힣])")
_PAGE_REF = re.compile(r"슬라이드|페이지|장표|PPT|피피티|파워포인트|\d+\s*(?:쪽|장째|번째\s*장)|\bp\.?\s*\d+", re.IGNORECASE)

JUDGE_ITEMS = {
    "J1": "근거 없는 내용",
    "J2": "뜻 바뀜",
    "J3": "핵심 누락",
    "J4": "처음 듣는 사람의 이해",
    "J5": "역할(도입·본론·마무리)",
    "J6": "말하기 자연스러움",
    "J7": "키워드 추출",
    "J8": "제목·소제목 구분",
}
SOURCE_QUOTE_ITEMS = ("J3", "J7")  # 인용을 대본이 아니라 원문·키워드에서 찾는 항목
DECK_ITEMS = {
    "G1": "제목·소제목 구조",
    "G2": "씬 사이 흐름",
    "G3": "같은 말 반복",
    "G4": "발표 자료 흔적",
}
CRITICAL_JUDGE = ("J1", "J2")
# eval.md 의 에이전트 항목 풀이 (prompts/judge.md 기준을 줄인 것)
JUDGE_HELP = {
    "J1": "원문에 없는 사실·숫자·이름·사례·주장을 대본이 덧붙였는가. 쉬운 말로 바꾼 것과 연결하는 말은 괜찮다",
    "J2": "원문의 뜻을 뒤집거나 부풀리거나, 원문에 없는 인과·비교로 이었는가",
    "J3": "원문과 화면 키워드의 핵심을 대본이 빠뜨렸는가. 분량 때문에 세부를 줄인 것은 괜찮다",
    "J4": "처음 듣는 사람이 한 번 듣고 따라갈 수 있는가 (풀이 없는 용어·약어, 한 문장에 여러 생각, 갑작스러운 건너뜀)",
    "J5": "씬의 역할을 하는가. 도입(intro)은 관심 끌기와 내용 소개, 본론(body)은 설명, 마무리(outro)는 정리",
    "J6": "소리 내어 읽기에 자연스러운가 (글말투·개조식, 화면 글 그대로 읽기, 같은 말 반복이 없어야 함)",
    "J7": "화면 키워드가 원문의 중심 내용을 잘 뽑았는가 (핵심이 키워드에서 빠졌거나, 곁가지·쪽번호·이름 목록이 키워드가 됐으면 fail)",
    "J8": "섹션(큰 제목)과 씬 제목(소제목)을 헷갈리지 않는가 (소제목을 강의·섹션 전체 주제처럼 소개, 위계를 뒤집음)",
}
DECK_HELP = {
    "G1": "강의 전체에서 섹션(큰 제목) 아래 소제목들이 이어지는 구조를 지키는가. 소제목을 새 단원처럼 소개하거나 섹션을 거듭 처음처럼 소개하면 fail",
    "G2": "씬과 씬이 자연스럽게 이어지고, 도입에서 예고한 내용과 마무리 정리가 맞는가",
    "G3": "여러 씬이 같은 도입 문장이나 같은 설명을 되풀이하지 않는가",
    "G4": "\"이 슬라이드\", \"3페이지\", \"화면 왼쪽 표\"처럼 발표 자료를 넘기며 말하는 흔적이 없는가",
}
# plan.json 의 건너뜀 사유 → (풀이, 내용이 없어 빠져도 괜찮은지)
SKIP_TEXT = {
    "greeting_only": ("인사만 있는 슬라이드", True),
    "cover_only": ("표지만 있음", True),
    "trailing_divider_skipped": ("뒤에 본문이 없는 구분 슬라이드", True),
    "no_text": ("글자가 없음", True),
    "table_slide": ("표 슬라이드 (표는 아직 씬으로 바꾸지 않음)", False),
    "complex_shapes": ("도형이 많은 그림 슬라이드", False),
    "no_title": ("제목을 찾지 못함", False),
    "code_slide": ("코드 슬라이드", False),
    "keyword_not_in_source": ("키워드가 원문에 없어 변환 실패", False),
    "validation_failed": ("변환 검증 실패", False),
}

# eval.md 의 코드 검사 설명 표. (id, 이름, 무엇을 보나, 예, 치명 여부)
CODE_RULES = [
    ("H", "기본 형식", "파이프라인이 대본을 받아들이는 최소 조건. 마커 형식·개수·순서, 빈 대본, 문장 50자 이내, "
     "글자 수가 목표 ±10% 안. 어기면 대본을 다시 요청한다 (script_gen.validate_script 와 같음)", "목표 100자인데 130자", True),
    ("C1", "마커 앞 띄어쓰기", "마커 바로 앞이 띄어쓰기·문장 시작·여는 따옴표가 아니면 위반. 붙어 있으면 화면 강조가 낱말 중간에서 바뀐다",
     "통하려면{{e3}}프로토콜", False),
    ("C2", "마커 뒤 키워드", f"마커 뒤 {MARKER_WORD_WINDOW}자 안에 그 마커가 가리키는 화면 키워드의 낱말(설명형은 밑줄 핵심어)이 "
     "나와야 한다. 화면에 강조된 줄과 말하는 내용이 어긋나는지 본다. 그림 마커는 제외", "{{e2}} 뒤에 키워드 '수작업'이 안 나옴", False),
    ("C3", "근거 없는 구체 값", "대본의 숫자·영어 낱말·따옴표 낱말이 원문·제목·키워드 어디에도 없으면 위반. 모델이 지어낸 수치·이름을 잡는다",
     "원문에 없는 '30% 단축'", True),
    ("C4", "원문 구체 값 반영률", "원문·키워드의 숫자·영어·따옴표 낱말 중 대본에 나온 비율. 참고용이며, 짧은 씬은 일부만 다뤄도 정상",
     "원문 값 4개 중 2개 → 0.5", False),
    ("C5", "듣기 어려운 표현", "귀로 들으면 어색한 글말. 개조식 끝맺음(~함. ~됨.), 괄호, / ~ → 같은 기호, URL", "'시간 소요됨.'", False),
    ("C6", "끊어 읽기", f"쉼표·마침표 없이 {MAX_RUN_CHARS}자 넘게 이어지는 구간, 또는 쉼표로만 짧은 낱말 {MAX_COMMA_ITEMS + 1}개 이상 나열. "
     "음성(TTS)이 숨 쉴 곳 없이 읽게 된다", "쉼표 없이 37자가 이어진 문장", False),
    ("C8", "화면 키워드 반영", f"화면 키워드 한 줄마다 그 낱말의 {KEYWORD_HIT_RATIO:.0%} 이상이 대본에 나오면 반영. 반영 안 된 줄이 있으면 위반",
     "키워드 '수작업 수정'이 대본에 없음", False),
    ("C9", "슬라이드·페이지 언급", "대본이 '슬라이드', '페이지', 'PPT', '3쪽' 같은 발표 자료 말을 쓰면 위반 (원문에 원래 있는 낱말은 제외)",
     "'다음 슬라이드에서 볼게요'", False),
    ("C10", "말투", "문장 끝으로 해요체(~요)·합니다체(~니다)를 센다 (물음표 문장은 질문으로 따로). 한 씬 안에서 두 말투가 섞이거나 맞장구 말투(~거든요, ~잖아요, ~죠, ~네요, ~답니다)가 있으면 위반",
     "'~거든요.', 해요체와 합니다체가 한 씬에 섞임", False),
    ("C13", "역할별 말투", "도입·마무리 씬은 합니다체, 본론 씬은 해요체여야 한다. 그 역할에 맞지 않는 말투로 끝나는 문장 수 (질문·기타 문장 제외)",
     "본론 씬의 '살펴보겠습니다.'", False),
    ("C11", "번호 순서 표현", "'첫째', '두 번째', '1번'처럼 번호로 세는 순서 말 (원문에 원래 있는 말은 제외). 순서는 '먼저·이어서·마지막으로'로 통일한다",
     "'둘째로 볼 것은'", False),
    ("C12", "문장 사이 띄어쓰기", "마침표·물음표 뒤에 띄어쓰기 없이 한글이 붙은 곳", "'있어요.다음으로'", False),
    ("C7", "예상 음성 길이", f"발음 사전을 적용한 뒤 글자 수 × 글자당 {SECONDS_PER_CHAR}초. 참고용", "104자 → 약 14초", False),
    ("S", "참고 기록", "문장 수가 계획과 다름, 15자 미만 문장, 마커 바로 뒤 조사. 등급에 반영하지 않는다", "", False),
]
CODE_NAMES = {cid: name for cid, name, *_ in CODE_RULES}

# 파이프라인 위반 코드(Violation.kind) → eval.md 에 쓰는 풀이
KIND_TEXT = {
    "empty_script": "대본이 비어 있음",
    "invalid_json": "응답이 JSON 이 아님",
    "marker_format": "마커 형식 오류",
    "marker_duplicate": "같은 마커가 두 번 이상",
    "marker_set": "마커 개수가 맞지 않음",
    "marker_order": "마커 순서가 뒤바뀜",
    "sentence_too_long": "50자 넘는 문장",
    "length_out_of_range": "분량이 목표 ±10% 밖",
    "sentence_count": "문장 수가 계획과 다름",
    "sentence_too_short": f"{MIN_SENTENCE_CHARS}자 미만 문장",
    "marker_followed_by_particle": "마커 바로 뒤에 조사",
    "marker_word_missing": "마커 뒤 낱말 빠짐 (재요청 뒤 경고 통과)",
    "run_too_long": f"쉼표·마침표 없이 {MAX_RUN_CHARS}자 넘게 이어짐",
    "comma_list": f"쉼표로 짧은 낱말 {MAX_COMMA_ITEMS + 1}개 이상 나열",
}



class JudgeItem(BaseModel):
    id: str
    verdict: Literal["pass", "fail"]
    quote: str = ""
    reason: str = ""


class JudgeOut(BaseModel):
    items: list[JudgeItem]


class EvalInputError(ValueError):
    pass


# --- 입력 -------------------------------------------------------------------
def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise EvalInputError(f"{path} 을 읽을 수 없습니다: {type(e).__name__}") from None


def load_run(gen_dir: Path, input_path: Path | None = None) -> dict:
    meta = _read_json(gen_dir / META_NAME) if (gen_dir / META_NAME).exists() else None
    if input_path is None:
        if meta is None:
            raise EvalInputError(f"{gen_dir / META_NAME} 이 없으면 --input (script_gen 입력)이 필요합니다")
        input_path = Path(meta["input"])
    scenes_in = _read_json(input_path)["scenes"]
    scenes_out = _read_json(gen_dir / "scenes.json")["scenes"] if (gen_dir / "scenes.json").exists() else []
    result = _read_json(gen_dir / "result.json") if (gen_dir / "result.json").exists() else None
    errors = _read_json(gen_dir / "errors.json")["errors"] if (gen_dir / "errors.json").exists() else []
    # deck dry-run 출력이면 2_scenes/plan.json(슬라이드 → 씬), 1_import/slides.json(빠진 슬라이드 글)이 옆에 있다
    scenes_dir = Path((meta or {}).get("source_input") or input_path).parent
    plan = _read_json(scenes_dir / "plan.json") if (scenes_dir / "plan.json").exists() else None
    slides_path = scenes_dir.parent / "1_import" / "slides.json"
    slides = _read_json(slides_path)["slides"] if plan and slides_path.exists() else []
    return {"input": str(input_path), "meta": meta, "scenes_in": scenes_in, "scenes_out": scenes_out, "result": result, "errors": errors,
            "plan": plan, "slides": slides}  # fmt: skip


def scene_slides(plan: dict | None) -> dict[int, int]:
    """씬 번호 → 슬라이드 번호 (plan.json 이 없으면 빈 dict)"""
    return {si: sl["index"] for sl in (plan or {}).get("slides", []) for si in sl.get("scene_indexes", [])}


def slide_text(slide: dict) -> str:
    parts = []
    for el in slide.get("elements", []):
        if el.get("type") == "text":
            parts.append(el.get("text", ""))
        elif el.get("type") == "table":
            parts += [" · ".join(row) for row in el.get("rows", [])]
    return " / ".join(p.strip().replace("\n", " ") for p in parts if p.strip())


def skipped_slides(run: dict) -> list[dict]:
    """D2: 씬이 되지 못한 슬라이드. ok=True 면 내용이 없어 빠져도 괜찮은 것"""
    texts = {sl["index"]: slide_text(sl) for sl in run.get("slides", [])}
    out = []
    for sl in (run.get("plan") or {}).get("slides", []):
        if sl["action"] == "skipped":
            why, ok = SKIP_TEXT.get(sl.get("reason"), (sl.get("reason") or "", False))
            out.append({"slide": sl["index"], "reason": sl.get("reason"), "why": why, "ok": ok, "text": texts.get(sl["index"], "")[:200]})
    return out


def _bullets(scene: dict) -> list[str]:
    b = scene.get("bullets") or []
    return [b] if isinstance(b, str) else [str(x) for x in b]


def _source_hay(scene: dict) -> str:
    return " ".join([scene.get("section", ""), scene.get("title", ""), *_bullets(scene), scene.get("source_text", "")])


# --- 코드 검사 ----------------------------------------------------------------
def marker_space(script: str) -> list[dict]:
    """C1"""
    out = []
    for m in _MARKER.finditer(script):
        prev = script[m.start() - 1] if m.start() else ""
        if prev and not prev.isspace() and prev not in _SPACE_OK_BEFORE:
            out.append({"marker": m.group(1), "context": script[max(0, m.start() - 8) : m.end() + 8]})
    return out


def _marker_keywords(scene: dict) -> dict[str, list[str]]:
    """마커 id -> 마커 뒤에 나와야 할 낱말 후보. 그림(e1)은 빼고, 설명형은 밑줄 핵심어가 있으면 그것만."""
    bullets, marks = _bullets(scene), scene.get("marks") or []
    offset = 1 if scene.get("image") else 0
    out: dict[str, list[str]] = {}
    for i, b in enumerate(bullets):
        if is_explainer(scene.get("template", "")) and i < len(marks) and marks[i]:
            words = [marks[i]]
        else:
            strong, weak = key_words(b)
            words = strong + weak
        if words:
            out[f"e{i + 1 + offset}"] = words
    return out


def marker_word(script: str, scene: dict) -> list[dict]:
    """C2"""
    try:
        parsed = parse_markers(script)
    except CueMarkerError:
        return []
    want = _marker_keywords(scene)
    out = []
    for m in parsed.markers:
        if m.id not in want:
            continue
        window = squash(parsed.clean_text[m.char_index : m.char_index + MARKER_WORD_WINDOW])
        if not any(has_word(w, window) for w in want[m.id]):
            out.append({"marker": m.id, "expected_any": want[m.id][:5], "after": parsed.clean_text[m.char_index : m.char_index + MARKER_WORD_WINDOW]})
    return out


def ungrounded(clean: str, scene: dict) -> list[str]:
    """C3"""
    hay = squash(_source_hay(scene))
    return [w for w in key_words(clean)[0] if not has_word(w, hay)]


def source_coverage(clean: str, scene: dict) -> dict:
    """C4"""
    wanted = key_words(" ".join([*_bullets(scene), scene.get("source_text", "")]))[0]
    hay = squash(clean)
    found = [w for w in wanted if has_word(w, hay)]
    return {"found": len(found), "total": len(wanted), "ratio": round(len(found) / len(wanted), 2) if wanted else None,
            "missing": [w for w in wanted if w not in found]}  # fmt: skip


def listen_unfriendly(clean: str) -> list[dict]:
    """C5"""
    out = []
    for n, s in enumerate(split_sentences(clean), start=1):
        body = s.rstrip(".?!。 ")
        if _LIST_END.search(body):
            out.append({"sentence": n, "kind": "개조식 종결", "text": s[-12:]})
        for kind, pat in (("괄호", _BRACKET), ("기호", _SYMBOL), ("URL", _URL)):
            for m in pat.finditer(s):
                out.append({"sentence": n, "kind": kind, "text": s[max(0, m.start() - 8) : m.end() + 8]})
    return out


def keyword_reflection(clean: str, scene: dict) -> dict:
    """C8: 화면 키워드 줄마다 낱말의 KEYWORD_HIT_RATIO 이상이 대본에 나오는지"""
    hay = squash(clean)
    missing = []
    bullets = [b for b in _bullets(scene) if b.strip()]
    for b in bullets:
        strong, weak = key_words(b)
        words = strong + weak
        if words and sum(1 for w in words if has_word(w, hay)) < KEYWORD_HIT_RATIO * len(words):
            missing.append(b)
    return {"total": len(bullets), "found": len(bullets) - len(missing), "missing": missing}


def page_refs(clean: str, scene: dict) -> list[str]:
    """C9: 원문에 없는 발표 자료 말 (슬라이드, 페이지, 3쪽 ...)"""
    hay = squash(_source_hay(scene))
    found = [m.group() for m in _PAGE_REF.finditer(clean) if squash(m.group()).lower() not in hay.lower()]
    return list(dict.fromkeys(found))


def speech_style(clean: str) -> dict:
    """C10"""
    counts = {"haeyo": 0, "hapnida": 0, "question": 0, "other": 0}
    casual = []
    for n, s in enumerate(split_sentences(clean), start=1):
        body = s.rstrip(".?!。 ")
        if _CASUAL_END.search(body):
            casual.append({"sentence": n, "text": s[-12:]})
        if s.rstrip().endswith("?"):
            counts["question"] += 1
        else:
            counts["haeyo" if body.endswith("요") else "hapnida" if _HAPNIDA_END.search(body) else "other"] += 1
    return {**counts, "casual": casual, "mixed": bool(counts["haeyo"] and counts["hapnida"])}


def role_tone(tone: dict, role: str) -> dict:
    """C13: 역할에 맞지 않는 말투 문장 수 (C10 결과로 센다)"""
    want = ROLE_TONE.get(role)
    if want is None:
        return {"expected": None, "wrong": 0}
    other = "hapnida" if want == "haeyo" else "haeyo"
    return {"expected": want, "wrong": tone[other]}


def ordinal_words(clean: str, scene: dict) -> list[str]:
    """C11: 원문에 없는 번호 순서 표현"""
    hay = squash(_source_hay(scene))
    found = [m.group() for m in _ORDINAL.finditer(clean) if squash(m.group()) not in hay]
    return list(dict.fromkeys(found))


def no_space_after_end(clean: str) -> list[str]:
    """C12"""
    return [clean[max(0, m.start() - 6) : m.end() + 6] for m in _NO_SPACE_AFTER_END.finditer(clean)]


def scene_code_checks(scene_in: dict, script: str) -> dict:
    target = scene_in["target_chars"]
    n_markers = len(scene_markers(scene_in))
    hard = validate_script(script, target, n_markers)
    try:
        parsed = parse_markers(script)
    except CueMarkerError:
        return {"hard": [v.as_dict() for v in hard], "parse_error": True}
    clean = parsed.clean_text
    lo, hi = length_range(target)
    sentences = split_sentences(clean)
    speech_chars = len(to_speech(parsed).text)
    return {
        "hard": [v.as_dict() for v in hard],
        "soft": [v.as_dict() for v in soft_violations(script, scene_in["role"], target, n_markers, bool(scene_in.get("image")))],
        "length": {"chars": len(clean), "target": target, "min": round(lo, 1), "max": round(hi, 1), "ok": lo <= len(clean) <= hi},
        "sentences": {"count": len(sentences), "max_chars": max((len(s) for s in sentences), default=0),
                      "over_50": sum(1 for s in sentences if len(s) > MAX_SENTENCE_CHARS)},  # fmt: skip
        "C1": marker_space(script),
        "C2": marker_word(script, scene_in),
        "C3": ungrounded(clean, scene_in),
        "C4": source_coverage(clean, scene_in),
        "C5": listen_unfriendly(clean),
        "C6": [v.as_dict() for v in pace_violations(script)],
        "C8": keyword_reflection(clean, scene_in),
        "C9": page_refs(clean, scene_in),
        "C10": (tone := speech_style(clean)),
        "C13": role_tone(tone, scene_in.get("role", "body")),
        "C11": ordinal_words(clean, scene_in),
        "C12": no_space_after_end(clean),
        "C7": {"script_chars": len(clean), "speech_chars": speech_chars, "est_seconds": round(speech_chars * SECONDS_PER_CHAR, 1)},
    }


# --- 독립 에이전트 ------------------------------------------------------------
def _judge_sections() -> dict[str, str]:
    sections: dict[str, list[str]] = {}
    current = None
    for line in JUDGE_PROMPT_PATH.read_text(encoding="utf-8").splitlines():
        m = re.fullmatch(r"<!-- (\S+) -->", line.strip())
        if m:
            current = m.group(1)
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    return {k: "\n".join(v).strip() for k, v in sections.items()}


def judge_prompts(scene_in: dict, clean: str, problem: str | None = None) -> tuple[str, str]:
    sec = _judge_sections()
    user = _fill(sec["user"], {
        "ROLE": scene_in["role"],
        "SECTION": scene_in.get("section", ""),
        "TITLE": scene_in.get("title", ""),
        "IMAGE": "있음 (화면에 그림이 나오지만 그림 내용은 원문에 없음)" if scene_in.get("image") else "없음",
        "BULLETS": "\n".join(f"- {b}" for b in _bullets(scene_in)) or "(없음)",
        "SOURCE": scene_in.get("source_text", "").strip() or "(없음)",
        "SCRIPT": clean,
    })  # fmt: skip
    if problem:
        user += "\n\n" + _fill(sec["retry"], {"PROBLEM": problem})
    return sec["system"], user


def _judge_problem(out: JudgeOut) -> str | None:
    ids = [it.id for it in out.items]
    if sorted(ids) != sorted(JUDGE_ITEMS):
        return f"항목 id 가 {ids} 입니다 (J1~J8 각 1개 필요)"
    return None


def _quote_found(quote: str, hay: str) -> bool:
    q = squash(quote).strip("\"'“”‘’.…")
    return bool(q) and q in squash(hay)


def judge_scene(judge: LLMProvider, scene_in: dict, clean: str) -> dict:
    """에이전트 1회(형식 위반이면 1회 재요청). fail 의 인용을 대본·원문에서 다시 찾는다."""
    problem = None
    t0 = time.monotonic()
    for attempt in (1, 2):
        system, user = judge_prompts(scene_in, clean, problem)
        try:
            out = judge.generate_json(system, user, JudgeOut)
        except LLMResponseError as e:
            problem = str(e)
            continue
        except LLMError as e:
            return {"error": f"{type(e).__name__}: {e}", "attempts": attempt, "seconds": round(time.monotonic() - t0, 2)}
        problem = _judge_problem(out)
        if problem is None:
            items = {}
            for it in out.items:
                hay = scene_in.get("source_text", "") + " " + " ".join(_bullets(scene_in)) if it.id in SOURCE_QUOTE_ITEMS else clean
                items[it.id] = {**it.model_dump(), "quote_verified": None if it.verdict == "pass" else _quote_found(it.quote, hay)}
            return {"items": items, "attempts": attempt, "seconds": round(time.monotonic() - t0, 2)}
    return {"error": f"형식 오류: {problem}", "attempts": 2, "seconds": round(time.monotonic() - t0, 2)}


def judge_deck(judge: LLMProvider, scenes: list[dict]) -> dict:
    """강의 전체를 에이전트 1회로 본다 (G1~G4). scenes: build_report 의 씬 목록. 형식 위반이면 1회 재요청."""
    sec = _judge_sections()
    listing = "\n\n".join(f"[{_where(sc)}] 역할 {sc['role']} · 섹션: {sc['section']} · 제목: {sc['title']}\n{_clean(sc['script'])}" for sc in scenes)
    problem, t0, hay = None, time.monotonic(), " ".join(_clean(sc["script"]) for sc in scenes)
    for attempt in (1, 2):
        user = _fill(sec["deck_user"], {"SCENES": listing})
        if problem:
            user += "\n\n" + _fill(sec["deck_retry"], {"PROBLEM": problem})
        try:
            out = judge.generate_json(sec["deck_system"], user, JudgeOut)
        except LLMResponseError as e:
            problem = str(e)
            continue
        except LLMError as e:
            return {"error": f"{type(e).__name__}: {e}", "attempts": attempt, "seconds": round(time.monotonic() - t0, 2)}
        ids = [it.id for it in out.items]
        if sorted(ids) != sorted(DECK_ITEMS):
            problem = f"항목 id 가 {ids} 입니다 (G1~G4 각 1개 필요)"
            continue
        items = {it.id: {**it.model_dump(), "quote_verified": None if it.verdict == "pass" else _quote_found(it.quote, hay)} for it in out.items}
        return {"items": dict(sorted(items.items())), "attempts": attempt, "seconds": round(time.monotonic() - t0, 2)}
    return {"error": f"형식 오류: {problem}", "attempts": 2, "seconds": round(time.monotonic() - t0, 2)}


def _where(sc: dict) -> str:
    return f"씬 {sc['scene_index']}" + ("" if sc.get("slide") is None else f" · 슬라이드 {sc['slide']}")


def _clean(script: str) -> str:
    try:
        return parse_markers(script).clean_text
    except CueMarkerError:
        return _MARKER.sub("", script)


# --- 등급과 요약 ---------------------------------------------------------------
def grade(code: dict, judged: dict | None) -> tuple[str, list[str]]:
    """규칙: 치명 하나라도 있으면 C, 그 밖의 문제만 있으면 B, 없으면 A. (등급, 사유 목록)"""
    critical, minor = [], []
    hard = {v["kind"] for v in code["hard"]}
    if code.get("parse_error") or hard - WARNABLE_KINDS:
        critical.append("H 기본 형식 위반")
    elif hard:  # 분량 ±10%·문장 50자만 어긋남: 파이프라인도 --allow-length-warning 으로 넘기는 경고
        minor.append("H 분량·문장 길이 경고")
    if code.get("C3"):
        critical.append(f"C3 근거 없는 값 {len(code['C3'])}개")
    for cid in ("C1", "C2", "C5", "C6", "C9"):
        if code.get(cid):
            minor.append(f"{cid} {CODE_NAMES[cid]} {len(code[cid])}건")
    for cid in ("C11", "C12"):
        if code.get(cid):
            minor.append(f"{cid} {CODE_NAMES[cid]} {len(code[cid])}건")
    tone = code.get("C10")
    if tone and (tone["casual"] or tone["mixed"]):
        minor.append(f"C10 {CODE_NAMES['C10']}" + (f" 맞장구 {len(tone['casual'])}건" if tone["casual"] else "") + (" 해요체·합니다체 섞임" if tone["mixed"] else ""))
    if code.get("C13", {}).get("wrong"):
        minor.append(f"C13 {CODE_NAMES['C13']} {TONE_TEXT[code['C13']['expected']]}가 아닌 문장 {code['C13']['wrong']}개")
    if code.get("C8") and code["C8"]["missing"]:
        minor.append(f"C8 {CODE_NAMES['C8']} {len(code['C8']['missing'])}줄 빠짐")
    if judged and "items" in judged:
        for jid, it in judged["items"].items():
            if it["verdict"] == "fail":
                (critical if jid in CRITICAL_JUDGE else minor).append(f"{jid} {JUDGE_ITEMS[jid]}")
    elif judged:
        minor.append("에이전트 채점 실패")
    return ("C" if critical else "B" if minor else "A"), critical + minor


def _scene_timing(meta: dict | None, i: int) -> dict | None:
    if not meta:
        return None
    calls = [c for c in meta["calls"] if c["scene_index"] == i]
    return {"calls": len(calls), "seconds": round(sum(c["seconds"] for c in calls), 2), "per_call": [c["seconds"] for c in calls]}


def build_report(run: dict, judge: LLMProvider | None, judge_label: str | None, say=print) -> dict:
    slide_of = scene_slides(run.get("plan"))
    scenes = []
    for i, scene_out in enumerate(run["scenes_out"]):
        scene_in = run["scenes_in"][i]
        script = scene_out["script"]
        code = scene_code_checks(scene_in, script)
        judged = None
        if judge is not None and not code.get("parse_error") and script.strip():
            say(f"채점 씬 {i} ...")
            judged = judge_scene(judge, scene_in, parse_markers(script).clean_text)
        g, reasons = grade(code, judged)
        stats = run["result"]["scenes"][i] if run["result"] else {}
        scenes.append({
            "scene_index": i, "slide": slide_of.get(i), "section": scene_in.get("section", ""), "title": scene_in.get("title", ""),
            "template": scene_in.get("template"), "role": scene_in["role"], "llm_calls": stats.get("llm_calls"),
            "length_warned": bool(stats.get("length_warnings")), "failed": bool(scene_out.get("failed")), "timing": _scene_timing(run["meta"], i),
            "code": code, "judge": judged, "grade": g, "reasons": reasons, "script": script,
            "source_excerpt": scene_in.get("source_text", "")[:SOURCE_EXCERPT_CHARS], "bullets": _bullets(scene_in),
        })  # fmt: skip
    deck = None
    if judge is not None and scenes:
        say("채점 강의 전체 ...")
        deck = judge_deck(judge, scenes)
    return {
        "evaluated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "input": run["input"],
        "meta": run["meta"],
        "model": run["result"]["model"] if run["result"] else (run["meta"] or {}).get("model_id"),
        "scene_count_input": len(run["scenes_in"]),
        "errors": run["errors"],
        "judge_model": judge_label,
        "minutes": (run["meta"] or {}).get("minutes"),
        "has_plan": run.get("plan") is not None,
        "skipped_slides": skipped_slides(run),
        "deck_judge": deck,
        "scenes": scenes,
        "summary": summarize(scenes, run),
    }


def summarize(scenes: list[dict], run: dict) -> dict:
    n = len(scenes)
    s: dict = {"scenes_done": n, "scenes_total": len(run["scenes_in"])}
    meta = run["meta"]
    if meta:
        s["wall_seconds"] = meta["wall_seconds"]
        s["llm_calls"] = len(meta["calls"])
        s["seconds_per_scene"] = round(meta["wall_seconds"] / max(n, 1), 2)
        s["cost_usd_equiv"] = round(sum(c["cost_usd_equiv"] or 0 for c in meta["calls"]), 4)
        s["thinking_tokens"] = sum(c.get("thinking_tokens", 0) for c in meta["calls"])
    if n:
        called = any(sc["llm_calls"] for sc in scenes)  # mock 은 호출 0회라 1차 통과를 셀 수 없다
        s["first_try"] = sum(1 for sc in scenes if sc["llm_calls"] == 1) if called else None
        s["retried"] = sum(1 for sc in scenes if (sc["llm_calls"] or 0) > 1)
        s["length_warned"] = sum(1 for sc in scenes if sc["length_warned"])
        codes = [sc["code"] for sc in scenes if not sc["code"].get("parse_error")]
        s["length_ok"] = sum(1 for c in codes if c["length"]["ok"])
        s["over_50"] = sum(c["sentences"]["over_50"] for c in codes)
        for cid in ("C1", "C2", "C3", "C5", "C6", "C9", "C11", "C12"):
            s[cid] = sum(len(c.get(cid, [])) for c in codes)
        tones = [c["C10"] for c in codes if "C10" in c]
        s["C10"] = {k: sum(t.get(k, 0) for t in tones) for k in ("haeyo", "hapnida", "question", "other")}
        s["C10"]["casual"] = sum(len(t["casual"]) for t in tones)
        s["C10"]["mixed_scenes"] = sum(1 for t in tones if t["mixed"])
        roles = [c["C13"] for c in codes if "C13" in c]
        s["C13"] = sum(x["wrong"] for x in roles)
        s["C13_scenes"] = sum(1 for x in roles if x["wrong"])
        kw = [c["C8"] for c in codes if "C8" in c]
        s["C8_found"], s["C8_total"] = sum(x["found"] for x in kw), sum(x["total"] for x in kw)
        cov = [c["C4"] for c in codes if c["C4"]["total"]]
        s["C4_ratio"] = round(sum(x["found"] for x in cov) / sum(x["total"] for x in cov), 2) if cov else None
        s["speech_seconds_est"] = round(sum(c["C7"]["est_seconds"] for c in codes), 1)
        s["speech_chars"] = sum(c["C7"]["speech_chars"] for c in codes)
        s["script_chars"] = sum(c["C7"]["script_chars"] for c in codes)
        judged = [sc["judge"] for sc in scenes if sc["judge"] and "items" in sc["judge"]]
        if judged:
            s["judge"] = {jid: sum(1 for j in judged if j["items"][jid]["verdict"] == "pass") for jid in JUDGE_ITEMS}
            s["judge_scenes"] = len(judged)
            s["judge_unverified"] = sum(1 for j in judged for it in j["items"].values() if it["quote_verified"] is False)
            s["judge_seconds"] = round(sum(sc["judge"]["seconds"] for sc in scenes if sc["judge"]), 2)
        s["judge_errors"] = sum(1 for sc in scenes if sc["judge"] and "error" in sc["judge"])
        s["grades"] = {g: sum(1 for sc in scenes if sc["grade"] == g) for g in "ABC"}
    return s


# --- eval.md ------------------------------------------------------------------
# 처음 보는 사람이 읽는 보고서다. 맨 위에 무엇을 하는 보고서인지와 용어, 그다음 결론부터 둔다.
ROLE_TEXT = {"intro": "도입", "body": "본론", "outro": "마무리"}
GLOSSARY = [
    ("슬라이드 / 씬", "슬라이드는 PPT 한 장, 씬은 영상의 한 장면(화면 한 장과 읽을 대본). 보통 슬라이드 한 장이 씬 하나지만, "
     "내용이 많으면 씬 여러 개로 나뉘고 표·인사 슬라이드처럼 씬이 되지 못하는 장도 있다"),
    ("섹션 / 제목", "섹션은 여러 씬을 묶는 큰 제목, 제목은 씬 하나의 소제목"),
    ("원문", "씬의 근거가 되는 슬라이드 본문. 대본은 여기 있는 내용만 말해야 한다"),
    ("화면 키워드", "화면에 줄 단위로 띄우는 핵심 문구"),
    ("마커 `{{e1}}`", "대본 속 표시. 음성이 이 위치에 오면 화면의 n번째 키워드(또는 그림)를 강조한다. 소리 내어 읽지 않는다"),
    ("템플릿", "화면 배치 종류 (예: section_title 제목 화면, explain_lines 설명 줄, image_focus 그림 중심, steps 단계)"),
    ("역할", "씬이 강의에서 맡는 자리. intro 도입, body 본론, outro 마무리"),
    ("목표 분량", "강의 전체 대본 길이. 기본은 따로 정하지 않고 파이프라인 씬별 목표를 쓴다. `quality.generate --minutes N` 을 주면 글자당 0.135초로 글자 수로 바꿔 씬마다 나눠 준다 (시험용)"),
    ("씬 분량 목표", "씬마다 정한 대본 글자 수 (마커 제외). 목표 ±10% 안이면 통과"),
    ("1차 통과 / 재요청", "대본 모델의 첫 응답이 기본 형식(H)을 지켰으면 1차 통과. 못 지키면 위반 내용을 붙여 한 번 더 요청한다"),
    ("코드 검사 (H, C1~C13, S)", "프로그램이 글자 수·마커·숫자처럼 셀 수 있는 것을 센다. 늘 같은 결과가 나온다"),
    ("에이전트 채점 (J1~J8)", "대본을 쓰지 않은 별도의 Claude 가 원문과 대본만 보고 내용을 항목마다 pass/fail 로 판정한다"),
    ("강의 전체 검사 (D1, D2, G1~G4)", "씬 하나가 아니라 강의 전체를 본다. D1 전체 길이, D2 빠진 슬라이드는 코드가, G1~G4 는 에이전트가 대본 전체를 한 번에 읽고 판정한다"),
    ("치명", "하나라도 있으면 그 씬은 C 등급. H 기본 형식, C3 근거 없는 값, J1 근거 없는 내용, J2 뜻 바뀜"),
]


def _pct(a: int, b: int) -> str:
    return f"{a}/{b} ({round(100 * a / b)}%)" if b else "-"


def _cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _ok(ok: bool | None) -> str:
    return "참고" if ok is None else "✓" if ok else "✗ 확인 필요"


def _issue_name(reason: str) -> str:
    """등급 사유 "C6 끊어 읽기 3건" → "C6 끊어 읽기" (개수를 떼어 씬끼리 묶는다)"""
    rid = reason.split()[0]
    return f"{rid} {JUDGE_ITEMS[rid]}" if rid in JUDGE_ITEMS else f"{rid} {CODE_NAMES[rid]}" if rid in CODE_NAMES else reason


def _mmss(sec: float) -> str:
    return f"{int(sec // 60)}분 {round(sec % 60)}초"


def length_goal(r: dict) -> dict | None:
    """D1: 전체 예상 음성 길이와 목표 분량 비교. 목표가 없거나(--minutes 0) 대본이 없으면 None"""
    est, minutes = r["summary"].get("speech_seconds_est"), r.get("minutes")
    if not minutes or est is None:
        return None
    ratio = est / (minutes * 60)
    return {"goal_s": minutes * 60, "est_s": est, "ratio": round(ratio, 2), "ok": abs(ratio - 1) <= LENGTH_GOAL_TOLERANCE}


def overview(r: dict) -> list[tuple[str, list[tuple[str, bool | None]]]]:
    """사람이 보려는 평가 항목 → [(검사 결과 글, 통과 여부)]. 통과 여부 None 은 참고값 또는 채점 안 함"""
    s, n = r["summary"], r["summary"]["scenes_done"]
    m = s.get("judge_scenes", 0)
    deck = (r.get("deck_judge") or {}).get("items", {})

    def j(jid: str) -> tuple[str, bool | None]:
        if jid not in s.get("judge", {}):
            return f"{jid} 채점 안 함", None
        return f"{jid} {JUDGE_ITEMS[jid]} {s['judge'][jid]}/{m} 통과", s["judge"][jid] == m

    def g(gid: str) -> tuple[str, bool | None]:
        if gid not in deck:
            return f"{gid} 채점 안 함", None
        return f"{gid} {DECK_ITEMS[gid]} {deck[gid]['verdict']}", deck[gid]["verdict"] == "pass"

    def c(cid: str, unit: str = "건") -> tuple[str, bool | None]:
        return f"{cid} {CODE_NAMES[cid]} {s.get(cid, 0)}{unit}", not s.get(cid, 0)

    lg = length_goal(r)
    bad_skips = [x for x in r.get("skipped_slides", []) if not x["ok"]]
    minutes = f"목표 {r['minutes']:g}분" if r.get("minutes") else "목표 없음"
    return [
        ("중심 키워드 추출·반영", [j("J7"), (f"C8 화면 키워드 {s.get('C8_found', 0)}/{s.get('C8_total', 0)}줄 반영", s.get("C8_found") == s.get("C8_total")), c("C2")]),
        ("제목·소제목 구분", [j("J8"), g("G1")]),
        (f"분량 ({minutes})", [(f"D1 예상 {_mmss(lg['est_s'])} / 목표 {_mmss(lg['goal_s'])}", lg["ok"]) if lg else ("D1 목표 없음", None),
                               (f"씬 분량 ±10% 안 {s['length_ok']}/{n}", s["length_ok"] == n)]),
        ("내용 누락", [j("J3"), (f"D2 내용 있는 슬라이드 {len(bad_skips)}장 빠짐", not bad_skips) if r.get("has_plan") else ("D2 plan.json 없음", None),
                       (f"C4 원문 구체 값 반영률 {s['C4_ratio'] if s['C4_ratio'] is not None else '-'}", None)]),
        ("PPT 페이지·슬라이드 언급", [c("C9"), g("G4")]),
        ("지어낸 내용·뜻 바뀜 (치명)", [j("J1"), j("J2"), c("C3", "개")]),
        ("듣기 좋은 말하기", [j("J4"), j("J6"), c("C5"), c("C6"), c("C12"), g("G2"), g("G3")]),
        ("말투·순서 표현 통일", [_tone(s), (f"C13 역할별 말투: 맞지 않는 문장 {s.get('C13', 0)}개 (씬 {s.get('C13_scenes', 0)}개)", not s.get("C13")), c("C11")]),
        ("씬 역할 (도입·본론·마무리)", [j("J5")]),
    ]  # fmt: skip


def _tone(s: dict) -> tuple[str, bool | None]:
    t = s.get("C10")
    if not t:
        return "C10 말투 검사 없음", None
    return (f"C10 말투: 해요체 {t['haeyo']}·합니다체 {t['hapnida']}·질문 {t.get('question', 0)}·기타 {t['other']}문장, 맞장구 {t['casual']}건, 섞인 씬 {t['mixed_scenes']}개",
            not t["casual"] and not t["mixed_scenes"])  # fmt: skip


def _all_ok(results: list[tuple[str, bool | None]]) -> bool | None:
    oks = [ok for _, ok in results if ok is not None]
    return None if not oks else all(oks)


def verdict(r: dict) -> tuple[str, str]:
    """종합 판정 (판정, 이유)"""
    s, n = r["summary"], r["summary"]["scenes_done"]
    if r["errors"] or not n:
        return "다시 생성 필요", "대본 생성이 끝나지 않았습니다"
    lg = length_goal(r)
    if s["grades"]["C"] >= 0.3 * n:
        return "다시 생성 권장", f"치명 문제(C 등급) 씬이 {s['grades']['C']}/{n}개입니다"
    if lg and abs(lg["ratio"] - 1) > 0.25:
        return "다시 생성 권장", f"전체 길이가 목표의 {lg['ratio']:.0%} 입니다"
    bad = [name for name, res in overview(r) if _all_ok(res) is False]
    if bad or s["grades"]["C"]:
        return "보완 필요", "확인할 항목: " + ", ".join(bad)
    return "사용 가능", "모든 평가 항목을 통과했습니다"


def _role(role: str) -> str:
    return f"{role}({ROLE_TEXT[role]})" if role in ROLE_TEXT else role


def render_md(r: dict) -> str:
    s, meta = r["summary"], r["meta"]
    n = s["scenes_done"]
    L: list[str] = ["# 대본 평가 보고서", ""]
    L += ["> 발표 자료로 만든 **강의 영상 대본**이 쓸 만한지 자동으로 채점한 결과입니다. 세 가지로 검사합니다.",
          ">",
          "> 1. **코드 검사**: 프로그램이 글자 수·마커·숫자처럼 셀 수 있는 것을 셉니다 (H, C1~C13, S).",
          "> 2. **에이전트 채점**: 대본을 쓰지 않은 별도의 Claude 가 원문과 대본만 보고 내용을 pass/fail 로 판정합니다 (J1~J8).",
          "> 3. **강의 전체 검사**: 전체 길이, 변환에서 빠진 슬라이드, 씬 사이 흐름과 제목 구조를 봅니다 (D1, D2, G1~G4).",
          ">",
          "> 결과로 씬마다 등급을 매깁니다. **A** 문제 없음 · **B** 고치면 좋은 문제가 있음 · **C** 꼭 고쳐야 할 문제(치명)가 있음.",
          "> 처음이라면 **1. 결론**부터 읽고, 모르는 말은 **용어**에서, 궁금한 씬은 **5. 씬별 상세**에서 찾아보세요. "
          "대본 전문은 같은 폴더의 `scripts.txt`(슬라이드별)에 있습니다.", ""]  # fmt: skip
    L += [
        f"- 평가한 때: {r['evaluated_at']} (UTC)",
        f"- 입력(씬 목록): `{r['input']}`",
        f"- 대본을 쓴 모델: `{r['model']}`" + ((f", effort {meta['effort']}" if meta.get('effort') else "") + f" (실제로 응답한 모델: {', '.join(meta['resolved_models']) or '기록 없음'}"
                                              f"{'; CLI 보조 호출: ' + ', '.join(meta.get('aux_models', [])) if meta.get('aux_models') else ''})" if meta else ""),
        f"- 대본을 만든 방법: {meta['llm'] + ', ' + (meta['cli_version'] or '버전 미확인') if meta else 'generate_meta.json 없음 (mock 또는 API 실행)'}",
        f"- 채점 에이전트 모델: `{r['judge_model']}`" if r["judge_model"] else "- 채점 에이전트: 끔 (--no-judge, 코드 검사만)",
        f"- 목표 분량: {r['minutes']:g}분 (바꾸려면 `quality.generate --minutes N`, 기본값은 server/quality/generate.py 의 DEFAULT_MINUTES)"
        if r.get("minutes") else "- 목표 분량: 따로 정하지 않음 (파이프라인 씬별 목표 그대로)",
        f"- 생성 결과: **{meta['status'] if meta else ('failed' if r['errors'] else 'ok')}**, 씬 {n}/{s['scenes_total']}개 완료",
        "",
    ]  # fmt: skip

    L += ["## 용어", "", "| 용어 | 뜻 |", "|---|---|"]
    L += [f"| {term} | {_cell(desc)} |" for term, desc in GLOSSARY]
    L.append("")

    L += ["## 1. 결론", ""]
    if r["errors"] and n:
        L += ["> 생성 검사를 끝내 통과하지 못한 씬: " + "; ".join(
            f"씬 {e['scene_index']} ({e['error'] or ', '.join(KIND_TEXT.get(v['kind'], v['kind']) for v in e['violations'] if not v.get('soft'))})"
            for e in r["errors"]) + ". 이 씬들은 모델의 마지막 응답으로 평가했습니다.", ""]  # fmt: skip
    elif r["errors"]:
        e = r["errors"][0]
        L += [f"> 생성이 씬 {e['scene_index']}에서 멈췄습니다: {e['error'] or ', '.join(KIND_TEXT.get(v['kind'], v['kind']) for v in e['violations'])} "
              f"(시도 {e['attempts']}회). script_gen 은 실패하면 scenes.json 을 쓰지 않으므로 대본 평가는 하지 못했고, "
              "진행 과정과 시간만 적습니다. 분량·문장 50자 위반으로 멈췄다면 `--allow-length-warning` 으로 다시 돌리면 "
              "경고와 함께 통과합니다 (진짜 실행과 같은 설정).", ""]  # fmt: skip
    if n:
        v, why = verdict(r)
        g = s["grades"]
        L += [f"**종합 판정: {v}** — {why}", ""]
        L += ["| 평가 항목 | 검사 결과 | 판단 |", "|---|---|---|"]
        L += [f"| {name} | {_cell(' · '.join(text for text, _ in res))} | {_ok(_all_ok(res))} |" for name, res in overview(r)]
        L.append("")
        L.append(f"- 씬 {n}개 중 **A {g['A']} · B {g['B']} · C {g['C']}**.")
        bad = [sc for sc in r["scenes"] if sc["grade"] == "C"]
        if bad:
            L.append("- 꼭 고쳐야 할 씬(C): " + "; ".join(
                f"씬 {sc['scene_index']} ({', '.join(x for x in sc['reasons'] if x.split()[0] in ('H', 'C3', *CRITICAL_JUDGE))})" for sc in bad))  # fmt: skip
        counts: dict[str, int] = {}
        for sc in r["scenes"]:
            for name in dict.fromkeys(map(_issue_name, sc["reasons"])):
                counts[name] = counts.get(name, 0) + 1
        if counts:
            top = sorted(counts.items(), key=lambda kv: -kv[1])[:4]
            L.append("- 자주 나온 문제: " + ", ".join(f"{name} (씬 {k}개)" for name, k in top))
        if not r["judge_model"]:
            L.append("- 에이전트 채점을 끄고 돌려서 내용(J1~J6)은 보지 않았습니다. 등급은 코드 검사만 반영합니다.")
        L.append("")

    L += ["## 2. 한눈에 보기", "", "**판단** 칸: ✓ 목표 달성, ✗ 확인 필요, 참고 = 목표 없이 기록만 하는 값. 항목 뜻은 4. 채점 규칙에 있습니다.", "",
          "| 지표 | 결과 | 목표 | 판단 |", "|---|---|---|---|"]  # fmt: skip
    rows: list[tuple[str, str, str, bool | None]] = []
    if meta:
        rows += [
            ("총 생성 시간", f"{s['wall_seconds']}초 (씬당 {s['seconds_per_scene']}초)", "-", None),
            ("대본 요청 수", f"{s['llm_calls']}회 (씬 {n}개)", "씬 수와 같음 (재요청 없음)", s["llm_calls"] == n if n else None),
            ("정가 환산 비용", f"${s['cost_usd_equiv']}", "구독 사용이라 실제 청구액 아님. 모델 비교용", None),
        ]
        if "thinking_tokens" in s:
            rows.append(("thinking 토큰", str(s["thinking_tokens"]), "0 (파이프라인 API 와 같은 조건)", s["thinking_tokens"] == 0))
    if n:
        first = s["first_try"]
        rows += [
            ("1차 통과", _pct(first, n) if first is not None else "- (모델 호출 없음)", "전부", first == n if first is not None else None),
            ("길이 경고로 통과", f"{s['length_warned']}씬", "0", s["length_warned"] == 0),
            ("분량 목표 ±10% 안", _pct(s["length_ok"], n), "전부", s["length_ok"] == n),
            ("50자 넘는 문장", f"{s['over_50']}개", "0", s["over_50"] == 0),
            ("C1 마커 앞 띄어쓰기 위반", f"{s['C1']}건", "0", s["C1"] == 0),
            ("C2 마커 뒤 키워드 없음", f"{s['C2']}건", "0", s["C2"] == 0),
            ("C3 근거 없는 구체 값 (치명)", f"{s['C3']}개", "**0 (치명)**", s["C3"] == 0),
            ("C4 원문 구체 값 반영률", str(s["C4_ratio"]) if s["C4_ratio"] is not None else "-", "없음 (짧은 씬은 1.0 아니어도 정상)", None),
            ("C5 듣기 어려운 표현", f"{s['C5']}건", "0", s["C5"] == 0),
            ("C6 끊어 읽기", f"{s['C6']}건", "0", s["C6"] == 0),
            ("C8 화면 키워드 반영", f"{s.get('C8_found', 0)}/{s.get('C8_total', 0)}줄", "전부", s.get("C8_found") == s.get("C8_total")),
            ("C9 슬라이드·페이지 언급", f"{s.get('C9', 0)}건", "0", not s.get("C9")),
            (_tone(s)[0], "-", "맞장구 0, 섞인 씬 0", _tone(s)[1]),
            ("C13 역할별 말투 (도입·마무리 합니다체, 본론 해요체)", f"맞지 않는 문장 {s.get('C13', 0)}개 (씬 {s.get('C13_scenes', 0)}개)", "0", not s.get("C13")),
            ("C11 번호 순서 표현", f"{s.get('C11', 0)}건", "0", not s.get("C11")),
            ("C12 문장 사이 띄어쓰기", f"{s.get('C12', 0)}건", "0", not s.get("C12")),
            ("C7 예상 음성 길이", f"{s['speech_seconds_est']}초 ({_mmss(s['speech_seconds_est'])})", f"대본 {s['script_chars']}자 → 발음 사전 적용 {s['speech_chars']}자 × {SECONDS_PER_CHAR}초", None),
        ]
        lg = length_goal(r)
        if lg:
            rows.append(("D1 전체 길이", f"{_mmss(lg['est_s'])} (목표의 {lg['ratio']:.0%})", f"{_mmss(lg['goal_s'])} ±{LENGTH_GOAL_TOLERANCE:.0%}", lg["ok"]))
        if r.get("has_plan"):
            bad = [x for x in r.get("skipped_slides", []) if not x["ok"]]
            rows.append(("D2 빠진 슬라이드", f"내용 있는 {len(bad)}장 (전체 건너뜀 {len(r.get('skipped_slides', []))}장)", "0", not bad))
        if "judge" in s:
            m = s["judge_scenes"]
            rows += [(f"{jid} {JUDGE_ITEMS[jid]}" + (" (치명)" if jid in CRITICAL_JUDGE else ""), f"{_pct(s['judge'][jid], m)} 통과",
                      "전부 통과", s["judge"][jid] == m) for jid in s["judge"]]  # fmt: skip
            rows += [("인용 확인 안 된 fail", f"{s['judge_unverified']}건", "0 (있으면 그 판정은 사람이 다시 확인)", s["judge_unverified"] == 0),
                     ("채점 시간", f"{s['judge_seconds']}초", "-", None)]  # fmt: skip
        if s["judge_errors"]:
            rows.append(("채점 실패 씬", f"{s['judge_errors']}개", "0 (에이전트 오류, 5. 씬별 상세 참고)", False))
        deck = r.get("deck_judge") or {}
        rows += [(f"{gid} {DECK_ITEMS[gid]}", it["verdict"], "pass", it["verdict"] == "pass") for gid, it in deck.get("items", {}).items()]
        if "error" in deck:
            rows.append(("강의 전체 채점", "실패", "에이전트 오류, 6. 강의 전체 검사 참고", False))
        g = s["grades"]
        rows.append(("씬 등급", f"A {g['A']} · B {g['B']} · C {g['C']}", "C 0", g["C"] == 0))
    L += [f"| {name} | {_cell(val)} | {_cell(goal)} | {_ok(ok)} |" for name, val, goal, ok in rows]
    L.append("")

    L += ["## 3. 진행 과정", ""]
    if meta:
        L += [f"대본 생성은 {meta['started_at']} (UTC)에 시작해 {meta['wall_seconds']}초 걸렸습니다. "
              "씬마다 대본 모델을 한 번 부르고, 기본 형식(H)을 어기면 무엇을 어겼는지 알려 주며 한 번 더 부릅니다 (실제 파이프라인 script_gen 과 같은 규칙).", "",
              "| 씬 | 제목 | 템플릿 | 역할 | 요청 수 | 요청별 시간(초) | 결과 |", "|---|---|---|---|---|---|---|"]  # fmt: skip
        for sc in r["scenes"]:
            t = sc["timing"] or {"calls": "-", "per_call": []}
            res = "실패 (마지막 응답으로 평가)" if sc.get("failed") else "재요청 후 통과" if (sc["llm_calls"] or 0) > 1 else "1차 통과"
            if sc["length_warned"]:
                res += " (길이 경고)"
            L.append(f"| {sc['scene_index']} | {_cell(sc['title'])} | {sc['template']} | {_role(sc['role'])} | {t['calls']} | {', '.join(map(str, t['per_call']))} | {res} |")
        listed = {sc["scene_index"] for sc in r["scenes"]}
        for e in [e for e in r["errors"] if e["scene_index"] not in listed]:  # 대본이 없는 실패만 (script_gen 을 한 번에 돌린 옛 출력)
            calls = [c["seconds"] for c in meta["calls"] if c["scene_index"] == e["scene_index"]]
            stop = e["error"] or ", ".join(KIND_TEXT.get(v["kind"], v["kind"]) for v in e["violations"])
            L.append(f"| {e['scene_index']} | (실패) | | | {len(calls)} | {', '.join(map(str, calls))} | 중단: {_cell(stop)} |")
        L.append("")
    else:
        L += ["generate_meta.json 이 없어 시간 기록이 없습니다 (mock 이나 API 로 만든 대본).", ""]

    L += ["## 4. 채점 규칙", "", "### 4-1. 코드 검사", "",
          "프로그램이 대본 글자를 직접 셉니다. 같은 대본이면 늘 같은 결과가 나옵니다.", "",
          "| ID | 항목 | 무엇을 보나 | 예 | 치명 |", "|---|---|---|---|---|"]  # fmt: skip
    L += [f"| {cid} | {name} | {_cell(how)} | {_cell(ex)} | {'예' if crit else ''} |" for cid, name, how, ex, crit in CODE_RULES]
    L += ["", "### 4-2. 에이전트 채점", "",
          "대본을 만든 호출과 따로, 새 Claude 프로세스가 원문과 대본(마커를 뺀 글)만 받아 판정합니다. 대본을 만들 때 쓴 지시문이나 재요청 기록은 보지 않습니다. "
          "항목마다 pass/fail 만 내고, 애매하면 fail 입니다. fail 이면 문제 부분을 그대로 옮긴 **근거 인용**이 필수이고, "
          "그 인용이 실제로 대본(J3·J7 은 원문·키워드)에 있는지 프로그램이 다시 확인합니다. 없으면 ⚠ 표시가 붙고 사람이 확인해야 합니다. 판정 지시문: `server/prompts/judge.md`.", "",
          "| ID | 항목 | 무엇을 보나 | 치명 |", "|---|---|---|---|"]  # fmt: skip
    L += [f"| {jid} | {name} | {_cell(JUDGE_HELP[jid])} | {'예' if jid in CRITICAL_JUDGE else ''} |" for jid, name in JUDGE_ITEMS.items()]
    L += ["", "### 4-3. 강의 전체 검사", "",
          "| ID | 항목 | 무엇을 보나 | 누가 |", "|---|---|---|---|",
          f"| D1 | 전체 길이 | 모든 씬의 예상 음성 길이 합이 목표 분량 ±{LENGTH_GOAL_TOLERANCE:.0%} 안인가 | 코드 |",
          "| D2 | 빠진 슬라이드 | PPT 에서 씬이 되지 못한 슬라이드. 인사·표지처럼 내용이 없는 장은 괜찮고, 표·코드처럼 내용이 있는 장이 빠지면 누락 | 코드 |"]  # fmt: skip
    L += [f"| {gid} | {name} | {_cell(DECK_HELP[gid])} | 에이전트 (대본 전체를 한 번에) |" for gid, name in DECK_ITEMS.items()]
    L += ["", "### 4-4. 씬 등급", "",
          "- **C (꼭 고쳐야 함)**: 치명 항목(H 기본 형식, C3 근거 없는 값, J1 근거 없는 내용, J2 뜻 바뀜) 중 하나라도 있음",
          "- **B (고치면 좋음)**: 치명은 없고 C1·C2·C5·C6·C8~C13 위반 또는 J3~J8 fail 이 있음",
          "- **A (문제 없음)**: 위 어느 것도 없음", "",
          "C4·C7·S 는 기록만 하고 등급에 넣지 않습니다. 강의 전체 검사(D, G)는 씬 등급이 아니라 종합 판정에 들어갑니다.", ""]  # fmt: skip

    L += ["## 5. 씬별 상세", "",
          "씬마다 대본, 원문, 코드 검사 결과, 에이전트 판정 순서입니다. 대본 속 `{{e1}}` 같은 표시는 화면 강조 위치(마커)입니다.", ""]
    for sc in r["scenes"]:
        c = sc["code"]
        L += [f"### {_where(sc)} · {sc['title']} — 등급 {sc['grade']}", ""]
        L.append(f"- 섹션(큰 제목): {sc['section'] or '(없음)'} / 제목(소제목): {sc['title'] or '(없음)'}")
        L += [f"- 템플릿 `{sc['template']}`, 역할 {_role(sc['role'])}, 대본 요청 {sc['llm_calls']}회"
              + (f", 생성 {sc['timing']['seconds']}초" if sc["timing"] else "")]  # fmt: skip
        L.append(f"- 등급 사유: {', '.join(sc['reasons'])}" if sc["reasons"] else "- 등급 사유: 없음")
        L += ["", "**대본**", "", f"> {sc['script']}", ""]
        L += ["<details><summary>원문과 화면 키워드 (펼치기)</summary>", "",
              "화면 키워드: " + (" / ".join(sc["bullets"]) or "(없음)"), "",
              f"원문(앞 {SOURCE_EXCERPT_CHARS}자): {sc['source_excerpt'] or '(없음)'}", "", "</details>", ""]  # fmt: skip
        if c.get("parse_error"):
            L += ["마커 형식 오류로 코드 검사를 하지 못했습니다.", ""]
            continue
        ln, se = c["length"], c["sentences"]
        L += ["**코드 검사** (✓ 문제 없음, ✗ 위반)", "", "| 검사 | 결과 |", "|---|---|",
              f"| 분량 | {'✓' if ln['ok'] else '✗'} {ln['chars']}자 (목표 {ln['target']}자, 허용 {ln['min']}~{ln['max']}자) |",
              f"| 문장 | {'✓' if not se['over_50'] else '✗'} {se['count']}개, 가장 긴 문장 {se['max_chars']}자, 50자 넘는 문장 {se['over_50']}개 |",
              _row("H 기본 형식", ", ".join(map(_kind, c["hard"]))),
              _row("C1 마커 앞 띄어쓰기", "; ".join(map(_c1, c["C1"]))),
              _row("C2 마커 뒤 키워드", "; ".join(map(_c2, c["C2"]))),
              _row("C3 근거 없는 구체 값", ", ".join(c["C3"])),
              (f"| C4 원문 구체 값 반영 | 참고: 원문 값 {c['C4']['total']}개 중 {c['C4']['found']}개" if c["C4"]["total"] else "| C4 원문 구체 값 반영 | 참고: 원문에 숫자·영어·따옴표 값 없음") + (f" (빠짐: {_cell(', '.join(c['C4']['missing'][:8]))})" if c['C4']['missing'] else "") + " |",
              _row("C5 듣기 어려운 표현", "; ".join(map(_c5, c["C5"]))),
              _row("C6 끊어 읽기", "; ".join(map(_kind, c["C6"]))),
              _row("C8 화면 키워드 반영", "빠진 줄: " + " / ".join(c["C8"]["missing"]) if c.get("C8", {}).get("missing") else ""),
              _row("C9 슬라이드·페이지 언급", ", ".join(c.get("C9", []))),
              (f"| C10 말투 | {'✗' if c['C10']['casual'] or c['C10']['mixed'] else '✓'} 해요체 {c['C10']['haeyo']}·합니다체 {c['C10']['hapnida']}·질문 {c['C10'].get('question', 0)}·기타 {c['C10']['other']}문장"
               + (f", 맞장구: {_cell(' / '.join(x['text'] for x in c['C10']['casual']))}" if c["C10"]["casual"] else "") + " |") if "C10" in c else "| C10 말투 | - |",
              (f"| C13 역할별 말투 | {'✗' if c['C13']['wrong'] else '✓'} {TONE_TEXT[c['C13']['expected']]} 기준, 맞지 않는 문장 {c['C13']['wrong']}개 |"
               if c.get("C13", {}).get("expected") else "| C13 역할별 말투 | - |"),
              _row("C11 번호 순서 표현", ", ".join(c.get("C11", []))),
              _row("C12 문장 사이 띄어쓰기", "; ".join(c.get("C12", []))),
              f"| C7 예상 음성 길이 | 참고: 대본 {c['C7']['script_chars']}자 → 음성 {c['C7']['speech_chars']}자, 약 {c['C7']['est_seconds']}초 |",
              f"| S 참고 기록 | {_cell(', '.join(map(_kind, c['soft']))) or '없음'} |", ""]  # fmt: skip
        j = sc["judge"]
        if j and "items" in j:
            L += [f"**에이전트 채점** ({j['seconds']}초, 시도 {j['attempts']}회). 근거 인용은 fail 일 때 문제 부분을 그대로 옮긴 것", "",
                  "| 항목 | 판정 | 근거 인용 | 이유 |", "|---|---|---|---|"]  # fmt: skip
            for jid, it in j["items"].items():
                mark = "✓ pass" if it["verdict"] == "pass" else "✗ **fail**"
                quote = it["quote"] + ("" if it["quote_verified"] is not False else " ⚠ 대본에서 이 인용을 찾지 못함 (사람이 확인)")
                L.append(f"| {jid} {JUDGE_ITEMS[jid]} | {mark} | {_cell(quote)} | {_cell(it['reason'])} |")
            L.append("")
        elif j:
            L += [f"에이전트 채점 실패: {j['error']}", ""]

    L += ["## 6. 강의 전체 검사", ""]
    lg = length_goal(r)
    L.append(f"- D1 전체 길이: 예상 {_mmss(lg['est_s'])}, 목표 {_mmss(lg['goal_s'])} (목표의 {lg['ratio']:.0%}) {'✓' if lg['ok'] else '✗'}"
             if lg else "- D1 전체 길이: 목표 분량이 없어 비교하지 않았습니다")
    skips = r.get("skipped_slides", [])
    if skips:
        L += ["- D2 씬이 되지 못한 슬라이드:", "", "| 슬라이드 | 사유 | 판단 | 슬라이드 글 (앞 200자) |", "|---|---|---|---|"]
        L += [f"| {x['slide']} | {_cell(x['why'])} | {'✓ 괜찮음' if x['ok'] else '✗ 내용 누락'} | {_cell(x['text']) or '-'} |" for x in skips]
        L.append("")
    else:
        L.append("- D2 빠진 슬라이드: 없음" if r.get("has_plan") else "- D2 빠진 슬라이드: plan.json 이 없어 보지 못했습니다")
    deck = r.get("deck_judge")
    if deck and "items" in deck:
        L += ["", f"**에이전트 채점 (강의 전체)** ({deck['seconds']}초, 시도 {deck['attempts']}회)", "",
              "| 항목 | 판정 | 근거 인용 | 이유 |", "|---|---|---|---|"]  # fmt: skip
        for gid, it in deck["items"].items():
            quote = it["quote"] + ("" if it["quote_verified"] is not False else " ⚠ 대본에서 이 인용을 찾지 못함 (사람이 확인)")
            L.append(f"| {gid} {DECK_ITEMS[gid]} | {'✓ pass' if it['verdict'] == 'pass' else '✗ **fail**'} | {_cell(quote)} | {_cell(it['reason'])} |")
    elif deck:
        L.append(f"- 강의 전체 에이전트 채점 실패: {deck['error']}")
    L.append("")

    L += ["## 7. 이 평가의 한계", "",
          "- 대본은 API 가 아니라 Claude Code CLI 로 만들었습니다(generate_meta.json 이 있을 때). 지시문·검사·재요청은 파이프라인과 같지만, "
          "max_tokens 를 정할 수 없고 CLI 의 요청 형식이 API 와 조금 다릅니다. API 결과와의 비교는 따로 합니다.",
          "- 코드 검사는 글자만 봅니다. 뜻을 뒤집은 문장은 에이전트(J2)와 사람 확인에 맡깁니다.",
          "- C3 는 숫자·영어·따옴표 낱말만 봅니다. 한글로만 된 지어낸 내용은 J1 이 봅니다.",
          "- C8 은 낱말이 그대로 나오는지만 봅니다. 같은 뜻을 다른 말로 풀면 빠진 것으로 셀 수 있어 J3·J7 과 함께 봅니다.",
          "- C10·C13 은 문장 끝 글자만 봅니다 (\"~요\"로 끝나면 해요체, 물음표 문장은 질문). 말투의 느낌(가벼움, 과장)은 J6 과 함께 봅니다.",
          "- C9 는 '페이지' 같은 낱말을 찾으므로 웹 페이지처럼 내용상 쓴 말도 걸릴 수 있습니다 (원문에 있는 말은 제외).",
          "- 목표 분량을 늘리면 슬라이드 내용보다 대본이 길어져 지어낸 내용(J1)이 늘 수 있습니다. 분량과 J1 을 같이 봅니다.",
          "- C5 의 개조식 끝맺음은 문장 끝 `함·됨·임·음`으로 찾아 \"처음.\" 같은 낱말도 걸릴 수 있습니다.",
          f"- C7 예상 초는 실측 평균(글자당 {SECONDS_PER_CHAR}초)으로 셈한 근사입니다.",
          "- 에이전트도 모델이라 판정이 흔들릴 수 있습니다. 같은 입력으로 여러 번 돌려 일치율을 보거나 사람 채점과 비교해 보정합니다.", ""]  # fmt: skip

    out = r.get("gen_dir", "<결과 폴더>")
    model = (meta or {}).get("model", "haiku")
    effort = (meta or {}).get("effort", "low")
    minutes = f" --minutes {r['minutes']:g}" if r.get("minutes") else " --minutes 0"
    L += ["## 8. 다시 돌리는 방법", "", "`server/` 폴더에서 실행합니다.", "", "```bash",
          "# 대본을 새로 만들고 채점까지 (이 보고서와 같은 입력·모델·분량. PPTX 를 바로 줘도 된다)",
          f".venv/bin/python -m quality.generate \"{(meta or {}).get('source_input', r['input'])}\" --out {out} --model {model} --effort {effort}{minutes}",
          "# 대본은 그대로 두고 채점만 다시",
          f".venv/bin/python -m quality.eval {out}" + ("" if meta else f" --input {r['input']}"),
          "# 코드 검사만 (에이전트 호출 없음, 비용 0)",
          f".venv/bin/python -m quality.eval {out} --no-judge" + ("" if meta else f" --input {r['input']}"),
          "```", ""]  # fmt: skip
    return "\n".join(L)


def _row(name: str, problems: str) -> str:
    return f"| {name} | {'✗ ' + _cell(problems) if problems else '✓ 없음'} |"


def _kind(v: dict) -> str:
    """파이프라인 위반 하나 → "문장2: 쉼표·마침표 없이 30자 넘게 이어짐 (37자)" """
    text = KIND_TEXT.get(v["kind"], v["kind"])
    if "chars" in v:
        text += f" ({v['chars']}자)"
    return f"문장{v['sentence']}: {text}" if "sentence" in v else text


def _c1(v: dict) -> str:
    return f"{v['marker']}: “{v['context']}”"


def _c2(v: dict) -> str:
    return f"{v['marker']} 뒤 “{v['after']}” (나와야 할 낱말 중 하나: {', '.join(v['expected_any'])})"


def _c5(v: dict) -> str:
    return f"문장{v['sentence']} {v['kind']} “{v['text']}”"


def render_scripts(r: dict) -> str:
    """scripts.txt: 슬라이드별 대본 (마커 뺀 글, 한 줄에 한 문장). 씬이 되지 못한 슬라이드도 순서대로 적는다."""
    lg = length_goal(r)
    est = r["summary"].get("speech_seconds_est")
    head = f"# 대본 전문 — 대본 모델 {r['model']}" + (f", 목표 {r['minutes']:g}분" if r.get("minutes") else "")
    head += f", 예상 {_mmss(est)}" if est is not None else ""
    head += f" (목표의 {lg['ratio']:.0%})" if lg else ""
    blocks: list[tuple[float, list[str]]] = []
    per_slide: dict[int, int] = {}
    for sc in r["scenes"]:
        if sc.get("slide") is not None:
            per_slide[sc["slide"]] = per_slide.get(sc["slide"], 0) + 1
    seen: dict[int, int] = {}
    for sc in r["scenes"]:
        sl = sc.get("slide")
        if sl is None:
            label, key = f"[씬 {sc['scene_index']}]", float(sc["scene_index"])
        else:
            seen[sl] = seen.get(sl, 0) + 1
            part = f" ({seen[sl]}/{per_slide[sl]})" if per_slide[sl] > 1 else ""
            label, key = f"[슬라이드 {sl}{part}]", sl + seen[sl] / 100
        blocks.append((key, [f"{label} {sc['title']} — 등급 {sc['grade']}", *_SENTENCE_END.split(_clean(sc["script"]).strip())]))
    for x in r.get("skipped_slides", []):
        blocks.append((x["slide"], [f"[슬라이드 {x['slide']}] (대본 없음: {x['why']})"]))
    L = [head, ""]
    for _, lines in sorted(blocks, key=lambda b: b[0]):
        L += [*lines, ""]
    return "\n".join(L)


def run_eval(gen_dir: Path, judge: ClaudeCodeLLM | LLMProvider | None, input_path: Path | None = None,
             judge_label: str | None = None, say=print) -> dict:  # fmt: skip
    run = load_run(gen_dir, input_path)
    if judge_label is None and judge is not None:
        judge_label = f"{judge.model_id} (effort {judge.effort})" if isinstance(judge, ClaudeCodeLLM) else type(judge).__name__
    report = build_report(run, judge, judge_label, say=say)
    report["gen_dir"] = str(gen_dir)
    (gen_dir / "eval.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (gen_dir / "eval.md").write_text(render_md(report), encoding="utf-8")
    scripts = render_scripts(report)
    (gen_dir / "scripts.txt").write_text(scripts, encoding="utf-8")
    say("")
    say(scripts)
    if report["summary"].get("grades"):
        say("종합 판정: " + " — ".join(verdict(report)))
    g = report["summary"].get("grades")
    say(f"평가 완료: {gen_dir / 'eval.md'}" + (f" (A {g['A']} · B {g['B']} · C {g['C']})" if g else "") + f", 대본: {gen_dir / 'scripts.txt'}")
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="대본 평가: 코드 검사 + 독립 에이전트 → eval.md")
    ap.add_argument("gen_dir", type=Path, help="script_gen 또는 quality.generate 출력 폴더")
    ap.add_argument("--input", type=Path, help="script_gen 입력 (generate_meta.json 이 없을 때 필요)")
    ap.add_argument("--judge-model", default=DEFAULT_MODEL, help=f"채점 에이전트 모델 haiku / sonnet / opus (기본 {DEFAULT_MODEL})")
    ap.add_argument("--judge-effort", choices=EFFORTS, default=DEFAULT_EFFORT, help=f"채점 에이전트 --effort (기본 {DEFAULT_EFFORT})")
    ap.add_argument("--no-judge", action="store_true", help="코드 검사만 (에이전트 호출 0회)")
    args = ap.parse_args(argv)
    try:
        run_eval(args.gen_dir, None if args.no_judge else ClaudeCodeLLM(args.judge_model, args.judge_effort), args.input)
    except EvalInputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""읽는 법 확인이 필요한 낱말 찾기: 대본을 음성 글자로 바꾼 뒤에도 남는 영어 낱말을 모은다.

발음 사전·용어집에 읽는 법이 있는 낱말은 이미 한글로 바뀌어 빠진다. 남은 낱말은 음성 엔진이 알아서 읽으므로
(예: ElevenLabs -> "십일랩스") 사람이 한 번 확인할 후보다. 추천 읽기(hint)는 참고용이고 자동으로 적용하지 않는다.
추천은 용어 추천 목록(term_suggestions_ko.json, 대소문자 무시)의 읽기와, 대문자 약어·영어+숫자 낱말의 한 글자씩 읽기다.
숫자·기호 표기(v2.0, 3.5x, 1:1, 24/7, 10~20)도 찾고 한자어 읽기를 추천한다.
"""

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from media.cues import parse_markers
from media.speech import Lexicon, to_speech

_TOKEN = re.compile(r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9]*(?![A-Za-z0-9])")  # 사전 words 와 같은 경계

LETTERS = {
    "A": "에이", "B": "비", "C": "씨", "D": "디", "E": "이", "F": "에프", "G": "지", "H": "에이치", "I": "아이",
    "J": "제이", "K": "케이", "L": "엘", "M": "엠", "N": "엔", "O": "오", "P": "피", "Q": "큐", "R": "알",
    "S": "에스", "T": "티", "U": "유", "V": "브이", "W": "더블유", "X": "엑스", "Y": "와이", "Z": "지",
}  # fmt: skip
DIGITS = {"0": "제로", "1": "원", "2": "투", "3": "쓰리", "4": "포", "5": "파이브", "6": "식스", "7": "세븐", "8": "에잇", "9": "나인"}

KINDS = ("acronym", "alnum", "mixed", "word", "number")  # 대문자 약어 | 영어+숫자 | 대소문자 섞인 이름 | 일반 영어 낱말 | 숫자·기호 표기
KIND_TEXT = {"acronym": "대문자 약어", "alnum": "영어+숫자", "mixed": "대소문자 섞인 이름", "word": "영어 낱말", "number": "숫자·기호"}

# 엔진이 엉뚱하게 읽기 쉬운 숫자·기호 표기: 버전(v2.0), 배수(3.5x), 비율(1:1), 슬래시(24/7), 범위(10~20). 그냥 숫자·10% 는 대부분 잘 읽혀 빼다
_NUMBER = re.compile(r"(?<![A-Za-z0-9.])(?:[vV][0-9]+(?:\.[0-9]+)+|[0-9]+(?:\.[0-9]+)?[xX×]|[0-9]+(?:[:/~][0-9]+)+)(?![A-Za-z0-9])(?![.:/~-][0-9])")
_SINO = "영일이삼사오육칠팔구"


@dataclass
class UnsureWord:
    word: str
    kind: str
    hint: str | None  # 첫 추천 읽기 (참고용). 없으면 None
    count: int = 0
    scenes: list[int] = field(default_factory=list)  # 1부터, 나온 순서
    hints: list[str] = field(default_factory=list)  # 추천 읽기 전부 (용어 추천 목록 → 한 글자씩). 화면이 골라 쓰게 버튼으로 보인다

    def as_dict(self) -> dict:
        return {"word": self.word, "kind": self.kind, "hint": self.hint, "hints": self.hints, "count": self.count, "scenes": self.scenes}


def kind_of(word: str) -> str:
    if any(c.isdigit() for c in word):
        return "alnum"
    if word.isupper():
        return "acronym"
    if word.islower():
        return "word"
    return "mixed"


def spell_hint(word: str) -> str | None:
    """대문자 약어·영어+숫자 낱말의 한 글자씩 읽기 (KPI -> 케이피아이, B2B -> 비투비). 그 밖은 None."""
    if kind_of(word) not in ("acronym", "alnum"):
        return None
    return "".join(LETTERS.get(c.upper()) or DIGITS[c] for c in word)


def read_int(n: int) -> str:
    """정수의 한자어 읽기 (0~9999): 24 -> 이십사, 1000 -> 천. 범위 밖은 숫자를 한 자씩."""
    if n == 0:
        return "영"
    if n > 9999:
        return " ".join(_SINO[int(c)] for c in str(n))
    out = ""
    for unit, name in ((1000, "천"), (100, "백"), (10, "십")):
        d = n // unit % 10
        if d:
            out += ("" if d == 1 else _SINO[d]) + name
    return out + (_SINO[n % 10] if n % 10 else "")


def read_number(text: str) -> str:
    """정수 또는 소수: 3.5 -> 삼 점 오 (소수점 아래는 한 자씩)."""
    whole, _, frac = text.partition(".")
    head = read_int(int(whole))
    return f"{head} 점 {' '.join(_SINO[int(c)] for c in frac)}" if frac else head


def number_hints(token: str) -> list[str]:
    """숫자·기호 표기의 추천 읽기 (참고용): v2.0 -> 버전 이 점 영, 3.5x -> 삼 점 오 배, 1:1 -> 일 대 일 / 일대일, 10~20 -> 십에서 이십."""
    if token[:1] in "vV":
        return ["버전 " + " 점 ".join(read_int(int(p)) for p in token[1:].split("."))]
    if token[-1] in "xX×":
        return [read_number(token[:-1]) + " 배"]
    for sep, joins in ((":", (" 대 ", "대")), ("~", ("에서 ",)), ("/", (" 슬래시 ", " "))):
        if sep in token:
            parts = [read_number(p) for p in token.split(sep)]
            return list(dict.fromkeys(j.join(parts) for j in joins))
    return []


SUGGESTIONS_PATH = Path(__file__).with_name("term_suggestions_ko.json")


@lru_cache(maxsize=1)
def load_suggestions(path: Path = SUGGESTIONS_PATH) -> dict[str, list[str]]:
    """용어 추천 목록: 소문자 낱말 -> 읽기 목록 (대소문자를 가리지 않고 찾는다)."""
    terms = json.loads(Path(path).read_text(encoding="utf-8"))["terms"]
    return {k.lower(): list(v) for k, v in terms.items()}


def hints_for(word: str) -> list[str]:
    """추천 읽기 전부: 용어 추천 목록의 읽기(많이 쓰는 것부터) 다음에 한 글자씩 읽기. 겹치면 한 번만."""
    out = list(load_suggestions().get(word.lower(), []))
    spelled = spell_hint(word)
    if spelled and spelled not in out:
        out.append(spelled)
    return out


def find_unsure_words(scripts: list[str], lexicon: Lexicon | None = None) -> list[UnsureWord]:
    """대본 목록(마커 포함 가능) -> 확인 필요 낱말. 많이 나온 순, 같으면 처음 나온 순.

    lexicon 은 영상을 만들 때와 같은 표(media.speech.build_lexicon / job_lexicon). None 이면 공통 사전만.
    """
    found: dict[str, UnsureWord] = {}
    order: dict[str, int] = {}
    for n, script in enumerate(scripts, 1):
        speech = to_speech(parse_markers(script), lexicon=lexicon).text  # 사전·용어집으로 바뀐 낱말은 한글이 되어 빠진다
        numbers = [(m.start(), m.end(), m.group(0)) for m in _NUMBER.finditer(speech)]
        words = [(m.start(), m.end(), m.group(0)) for m in _TOKEN.finditer(speech)
                 if not any(a <= m.start() < b for a, b, _ in numbers)]  # v2.0 의 v2 는 따로 세지 않는다
        for _, _, w in sorted(numbers + words):
            if w not in found:
                is_num = any(w == t for _, _, t in numbers)
                hints = number_hints(w) if is_num else hints_for(w)
                found[w] = UnsureWord(w, "number" if is_num else kind_of(w), hints[0] if hints else None, hints=hints)
                order[w] = len(order)
            u = found[w]
            u.count += 1
            if n not in u.scenes:
                u.scenes.append(n)
    return sorted(found.values(), key=lambda u: (-u.count, order[u.word]))

"""읽는 법 확인이 필요한 낱말 찾기: 대본을 음성 글자로 바꾼 뒤에도 남는 영어 낱말을 모은다.

발음 사전·용어집에 읽는 법이 있는 낱말은 이미 한글로 바뀌어 빠진다. 남은 낱말은 음성 엔진이 알아서 읽으므로
(예: ElevenLabs -> "십일랩스") 사람이 한 번 확인할 후보다. 추천 읽기(hint)는 참고용이고 자동으로 적용하지 않는다.
대문자 약어와 영어·숫자 섞인 낱말만 추천을 붙이고(한 글자씩), 대소문자가 섞인 이름과 일반 영어 낱말은 추천하지 않는다.
"""

import re
from dataclasses import dataclass, field

from media.cues import parse_markers
from media.speech import Lexicon, to_speech

_TOKEN = re.compile(r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9]*(?![A-Za-z0-9])")  # 사전 words 와 같은 경계

LETTERS = {
    "A": "에이", "B": "비", "C": "씨", "D": "디", "E": "이", "F": "에프", "G": "지", "H": "에이치", "I": "아이",
    "J": "제이", "K": "케이", "L": "엘", "M": "엠", "N": "엔", "O": "오", "P": "피", "Q": "큐", "R": "알",
    "S": "에스", "T": "티", "U": "유", "V": "브이", "W": "더블유", "X": "엑스", "Y": "와이", "Z": "지",
}  # fmt: skip
DIGITS = {"0": "제로", "1": "원", "2": "투", "3": "쓰리", "4": "포", "5": "파이브", "6": "식스", "7": "세븐", "8": "에잇", "9": "나인"}

KINDS = ("acronym", "alnum", "mixed", "word")  # 대문자 약어 | 영어+숫자 | 대소문자 섞인 이름 | 일반 영어 낱말
KIND_TEXT = {"acronym": "대문자 약어", "alnum": "영어+숫자", "mixed": "대소문자 섞인 이름", "word": "영어 낱말"}


@dataclass
class UnsureWord:
    word: str
    kind: str
    hint: str | None  # 추천 읽기 (참고용). 없으면 None
    count: int = 0
    scenes: list[int] = field(default_factory=list)  # 1부터, 나온 순서

    def as_dict(self) -> dict:
        return {"word": self.word, "kind": self.kind, "hint": self.hint, "count": self.count, "scenes": self.scenes}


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


def find_unsure_words(scripts: list[str], lexicon: Lexicon | None = None) -> list[UnsureWord]:
    """대본 목록(마커 포함 가능) -> 확인 필요 낱말. 많이 나온 순, 같으면 처음 나온 순.

    lexicon 은 영상을 만들 때와 같은 표(media.speech.build_lexicon / job_lexicon). None 이면 공통 사전만.
    """
    found: dict[str, UnsureWord] = {}
    order: dict[str, int] = {}
    for n, script in enumerate(scripts, 1):
        speech = to_speech(parse_markers(script), lexicon=lexicon).text  # 사전·용어집으로 바뀐 낱말은 한글이 되어 빠진다
        for m in _TOKEN.finditer(speech):
            w = m.group(0)
            if w not in found:
                found[w] = UnsureWord(w, kind_of(w), spell_hint(w))
                order[w] = len(order)
            u = found[w]
            u.count += 1
            if n not in u.scenes:
                u.scenes.append(n)
    return sorted(found.values(), key=lambda u: (-u.count, order[u.word]))

"""음성으로 보낼 글자(speech text) 만들기: 발음 사전(`pronunciation_ko.json`)으로 영어 단어와 한국어 구절을 바꾼다.

대본·clean_text 는 그대로 두고 TTS 에 보낼 때만 바꾼다. 바꾼 구간을 남겨 두어
(1) 마커 위치를 음성 글자 위치로 옮겨 큐를 계산하고 (2) 원래 글자별 시각(timing.json)을 만든다.
사전에 걸리는 단어가 없으면 입력 ParsedScript 를 그대로 돌려준다 (큐·음성 요청이 바이트까지 같음).
고유어로 세는 단위 앞 숫자(12장면, 3편)도 여기서 고유어로 바꾼다 (NATIVE_UNITS, 사람이 등록한 읽는 법이 우선).
"""

import hashlib
import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from media.cues import Marker, ParsedScript
from providers.base import CharTimestamp

DICTIONARY_PATH = Path(__file__).with_name("pronunciation_ko.json")
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*")
_HANGUL = re.compile(r"[가-힣ㄱ-ㅎㅏ-ㅣ]")
_DIGITS = re.compile(r"[0-9]+")
# 숫자가 든 기호 표기: 버전(v2.0), 배수(3.5x), 비율·슬래시·범위(1:1, 24/7, 10~20)만 (media.pron_check 가 찾는 표기와 같다. 7.7, 77a 는 안 된다)
_NUMTOKEN = re.compile(r"[vV][0-9]+(?:\.[0-9]+)+|[0-9]+(?:\.[0-9]+)?[xX×]|[0-9]+(?:[:/~][0-9]+)+")
_PHRASE = re.compile(r"\S+(?: \S+)*")  # 앞뒤 공백 없고 사이는 띄어쓰기 한 칸
TIMING_VERSION = 1


class PronunciationError(ValueError):
    """발음 사전 파일 형식 오류."""


@dataclass(frozen=True)
class Replacement:
    word: str
    say: str
    clean: tuple[int, int]  # clean_text[a:b] == word
    speech: tuple[int, int]  # speech_text[c:d] == say
    # 숫자를 자동으로 읽은 것 (고유어 숫자 12장면 -> 열두 장면, 숫자+단위 30MB -> 삼십 메가바이트):
    # 사람이 등록한 낱말이 아니라 발음 교정 화면에 "바꾼 낱말"로 보이지 않고, 용어집 낱말을 찾았는지 셀 때도 빠진다
    native: bool = False


@dataclass(frozen=True)
class Speech:
    text: str  # TTS 에 보내는 글자
    parsed: ParsedScript  # clean_text = text, 마커는 음성 글자 위치 (compute_cues 입력)
    replacements: tuple[Replacement, ...]


def check_dictionary(data: object) -> dict[str, str]:
    if not isinstance(data, dict) or not isinstance(data.get("words"), dict):
        raise PronunciationError('사전은 {"words": {"단어": "발음", ...}} 형식이어야 합니다')
    words = data["words"]
    for k, v in words.items():
        if not _WORD.fullmatch(k):
            raise PronunciationError(f"단어 {k!r}: 영어로 시작하는 영어·숫자만 됩니다")
        if not isinstance(v, str) or not v.strip() or "{" in v or "}" in v:
            raise PronunciationError(f"단어 {k!r}: 발음은 비어 있지 않은 문자열이고 {{ }} 를 넣을 수 없습니다")
    return dict(words)


def check_phrases(data: object) -> dict[str, str]:
    """선택 키 "phrases": 한국어가 든 구절 또는 숫자만으로 된 낱말 -> 발음. 없으면 {}."""
    phrases = data.get("phrases", {}) if isinstance(data, dict) else None
    if not isinstance(phrases, dict):
        raise PronunciationError('"phrases" 는 {"구절": "발음", ...} 형식이어야 합니다')
    for k, v in phrases.items():
        if not (_HANGUL.search(k) or _DIGITS.fullmatch(k) or _NUMTOKEN.fullmatch(k)) or not _PHRASE.fullmatch(k) or "{" in k or "}" in k:
            raise PronunciationError(f"구절 {k!r}: 한글이 들어가거나, 숫자만이거나, 숫자가 든 기호 표기(v2.0, 1:1)여야 하고, 앞뒤 공백 없이 띄어쓰기는 한 칸만 됩니다")
        if not isinstance(v, str) or not v.strip() or "{" in v or "}" in v:
            raise PronunciationError(f"구절 {k!r}: 발음은 비어 있지 않은 문자열이고 {{ }} 를 넣을 수 없습니다")
    return dict(phrases)


@lru_cache(maxsize=1)
def load_dictionary(path: Path = DICTIONARY_PATH) -> dict[str, str]:
    return check_dictionary(json.loads(Path(path).read_text(encoding="utf-8")))


@lru_cache(maxsize=1)
def load_phrases(path: Path = DICTIONARY_PATH) -> dict[str, str]:
    return check_phrases(json.loads(Path(path).read_text(encoding="utf-8")))


def check_units(data: object) -> dict[str, str]:
    """선택 키 "units": 숫자 뒤에서만 바꾸는 단위(영어·숫자, 대소문자 구분) -> 발음. 없으면 {}."""
    units = data.get("units", {}) if isinstance(data, dict) else None
    if not isinstance(units, dict):
        raise PronunciationError('"units" 는 {"단위": "발음", ...} 형식이어야 합니다')
    for k, v in units.items():
        if not _WORD.fullmatch(k):
            raise PronunciationError(f"단위 {k!r}: 영어로 시작하는 영어·숫자만 됩니다")
        if not isinstance(v, str) or not v.strip() or "{" in v or "}" in v:
            raise PronunciationError(f"단위 {k!r}: 발음은 비어 있지 않은 문자열이고 {{ }} 를 넣을 수 없습니다")
    return dict(units)


@lru_cache(maxsize=1)
def load_units(path: Path = DICTIONARY_PATH) -> dict[str, str]:
    return check_units(json.loads(Path(path).read_text(encoding="utf-8")))


# ---------------------------------------------------------------- 용어집 (사람이 등록한 읽는 법)
# 공통 사전 위에 용어집을 겹쳐 쓴다. 뒤에 겹친 것이 우선한다: 공통 사전 < 계정 용어집 < 이 영상 용어집.
# 형식은 공통 사전과 같다: {"words": {"ElevenLabs": "일레븐랩스"}, "phrases": {"넣으면": "너으면"}} (둘 다 선택).
GLOSSARY_FILE = "glossary.json"  # 결과 폴더에 두는 이 영상 용어집 (장면 수정 때도 같은 읽는 법을 쓴다)
_GLOSSARY_KEYS = frozenset({"words", "phrases", "display"})
MAX_DISPLAY_CHARS = 60  # 표시 글자 최대 길이 (api.pronunciation.MAX_SAY_CHARS 와 같다)


@dataclass(frozen=True)
class Lexicon:
    """음성 글자로 바꿀 때 쓰는 단어·구절 표 (공통 사전에 용어집을 겹친 결과)."""

    words: dict[str, str]
    phrases: dict[str, str]
    display: dict[str, str] = field(default_factory=dict)  # 낱말 -> 표시 글자 (대본·자막 글자를 바꾼다. 음성 표에는 쓰지 않는다. 비어 있으면 예전과 같다)
    # 사람이 등록한 영어 낱말(대소문자 변형·표시 글자 포함). 두 글자 이상이면 숫자 바로 뒤(10MB)에서도 바꾼다. 비어 있으면 예전과 같다
    user_words: frozenset[str] = frozenset()

    def digest(self) -> str:
        """내용 지문 (단계 재사용 키). 같은 표면 같은 값."""
        blob = json.dumps({"words": self.words, "phrases": self.phrases}, ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def term_kind(w: object) -> str | None:
    """용어집 낱말이 들어갈 칸: 영어·숫자만이고 영어로 시작하면 "words", 한글이 들어가거나 숫자만이거나 숫자 기호 표기면 "phrases", 아니면 None."""
    if not isinstance(w, str):
        return None
    if _WORD.fullmatch(w):
        return "words"
    if (_HANGUL.search(w) or _DIGITS.fullmatch(w) or _NUMTOKEN.fullmatch(w)) and _PHRASE.fullmatch(w) and "{" not in w and "}" not in w:
        return "phrases"
    return None


def check_display(data: object, words: dict[str, str], phrases: dict[str, str]) -> dict[str, str]:
    """선택 키 "display": 낱말 -> 표시 글자. 없으면 {}. 읽는 법도 있는 낱말은 표시 글자가 낱말 규칙을 따라야 한다
    (대본에는 표시 글자가 쓰이므로, 목소리가 그 글자에서도 읽는 법을 찾아야 하기 때문)."""
    display = data.get("display", {}) if isinstance(data, dict) else None
    if not isinstance(display, dict):
        raise PronunciationError('"display" 는 {"낱말": "표시 글자", ...} 형식이어야 합니다')
    for k, v in display.items():
        if term_kind(k) is None:
            raise PronunciationError(f"표시 글자의 낱말 {k!r}: 낱말 규칙(영어로 시작하는 영어·숫자, 또는 한글이 든 구절·숫자·숫자 기호 표기)에 맞지 않습니다")
        if (not isinstance(v, str) or not v.strip() or v != v.strip() or len(v) > MAX_DISPLAY_CHARS
                or any(c in v for c in "{}\n\r\t")):  # fmt: skip
            raise PronunciationError(f"표시 글자 {k!r}: 비어 있지 않고 {MAX_DISPLAY_CHARS}자 이하이며 {{ }} 와 줄바꿈이 없어야 합니다")
        if (k in words or k in phrases) and term_kind(v) is None:
            raise PronunciationError(f"{k!r}: 읽는 법과 표시 글자를 함께 쓰려면 표시 글자도 낱말 규칙(영어로 시작하는 영어·숫자, 또는 한글이 든 낱말)을 따라야 합니다")
    return dict(display)


def check_glossary(data: object) -> Lexicon:
    """용어집 형식 검사. words, phrases, display 외의 키는 받지 않는다 (오타로 등록이 조용히 빠지지 않게)."""
    if not isinstance(data, dict):
        raise PronunciationError('용어집은 {"words": {...}, "phrases": {...}} 형식이어야 합니다')
    extra = sorted(set(data) - _GLOSSARY_KEYS)
    if extra:
        raise PronunciationError(f"용어집에 모르는 키가 있습니다: {', '.join(extra)} (words, phrases, display 만 됩니다)")
    words = check_dictionary({"words": data.get("words", {})})
    phrases = check_phrases({"phrases": data.get("phrases", {})})
    return Lexicon(words, phrases, check_display(data, words, phrases))


def glossary_json(lex: Lexicon) -> dict:
    """파일에 쓸 모양. 표시 글자가 없으면 예전과 같은 {"words", "phrases"} 뿐이라 파일이 바이트까지 같다."""
    return {"words": lex.words, "phrases": lex.phrases, **({"display": lex.display} if lex.display else {})}


def load_glossary(path: Path) -> Lexicon:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise PronunciationError(f"용어집 {Path(path).name} 을 읽을 수 없습니다 ({type(e).__name__})") from None
    return check_glossary(data)


def build_lexicon(*glossaries: Lexicon | None) -> Lexicon | None:
    """공통 사전 위에 용어집을 순서대로 겹친다 (뒤가 우선). 용어집이 하나도 없으면 None (= 예전과 같이 공통 사전만)."""
    layers = [g for g in glossaries if g is not None]
    if not layers:
        return None
    common = load_dictionary()
    words, phrases = dict(common), dict(load_phrases())
    explicit: set[str] = set()
    for g in layers:
        words.update(g.words)
        phrases.update(g.phrases)
        explicit.update(g.words)
    # 표시 글자가 있는 낱말은 대본에 표시 글자로 적히므로, 읽는 법도 그 글자에 붙인다. 직접 등록한 낱말이 우선 (표시 글자 -> 읽는 법은 덮어쓰지 않는다)
    for g in layers:
        for w, shown in g.display.items():
            say = g.words.get(w) or g.phrases.get(w)
            if say is not None and shown not in g.words and shown not in g.phrases:
                (words if term_kind(shown) == "words" else phrases)[shown] = say
                if term_kind(shown) == "words":
                    explicit.add(shown)
    # 대소문자 묶기: 사람이 등록한 낱말은 ELEVENLABS·elevenlabs·Elevenlabs 에도 적용한다 (공통 사전은 지금처럼 구분: GET 겟, get 그대로).
    # 직접 등록한 표기와 공통 사전의 표기는 덮어쓰지 않는다. 뒤 용어집이 우선.
    user = set(explicit)
    for g in layers:
        for k, v in g.words.items():
            for var in (k.upper(), k.lower(), k.capitalize()):
                if var != k and var not in explicit and var not in common:
                    words[var] = v
                    user.add(var)
    return Lexicon(words, phrases, user_words=frozenset(user))


def job_lexicon(folder: Path) -> Lexicon | None:
    """결과 폴더의 glossary.json 이 있으면 공통 사전에 겹친 표, 없으면 None."""
    path = Path(folder) / GLOSSARY_FILE
    return build_lexicon(load_glossary(path)) if path.is_file() else None


def job_display(folder: Path) -> dict[str, str]:
    """결과 폴더의 glossary.json 의 표시 글자 (낱말 -> 표시 글자). 없거나 비어 있으면 {} (치환 단계를 건너뛴다)."""
    path = Path(folder) / GLOSSARY_FILE
    return dict(load_glossary(path).display) if path.is_file() else {}


def _alt(w: str) -> str:
    """영어 단어는 앞뒤가 영어·숫자가 아닐 때만. 한국어 구절은 어절 첫머리에서만 (뒤에 조사·어미가 붙어도 됨),
    구절이 영어·숫자로 끝나면 뒤에 영어·숫자가 이어지지 않을 때만 (파쇄함 B -> 파쇄함 BC 는 그대로).
    숫자만으로 된 낱말(7700)은 다른 숫자의 일부가 아닐 때만: 앞에 숫자(또는 `숫자.`)가 없고 뒤에 숫자(또는 `.숫자`)가 없어야 한다 (17700, 77001, 7700.5 는 그대로)."""
    if _DIGITS.fullmatch(w):
        return rf"(?<![0-9])(?<![0-9]\.){re.escape(w)}(?![0-9])(?!\.[0-9])"
    if _NUMTOKEN.fullmatch(w) and not _WORD.fullmatch(w):  # 기호 표기(1:1)는 더 긴 표기의 일부가 아닐 때만 (1:10, 11:1, 1:1:2 는 그대로)
        return rf"(?<![A-Za-z0-9])(?<![0-9][.:/~-]){re.escape(w)}(?![A-Za-z0-9])(?![.:/~-][0-9])"
    if not _HANGUL.search(w):
        return re.escape(w)
    tail = "(?![A-Za-z0-9])" if re.match(r"[A-Za-z0-9]", w[-1]) else ""
    return rf"(?<![가-힣ㄱ-ㅎㅏ-ㅣA-Za-z0-9]){re.escape(w)}{tail}"


def _pattern(words: dict[str, str], phrases: dict[str, str] | None = None,
             glued: frozenset[str] = frozenset()) -> re.Pattern | None:  # fmt: skip
    """glued: 숫자 바로 뒤에서도 바꿀 영어 낱말 (사람이 등록한 두 글자 이상 낱말). 비어 있으면 예전과 같은 패턴."""
    if not phrases and not glued:
        if not words:
            return None
        alts = "|".join(re.escape(w) for w in sorted(words, key=lambda w: (-len(w), w)))  # 긴 단어 먼저
        return re.compile(rf"(?<![A-Za-z0-9])(?:{alts})(?![A-Za-z0-9])")  # 대소문자 구분, 영어 단어 경계만
    # 한국어 구절이 있으면 단어마다 경계를 붙여 한 패턴으로 (긴 항목 먼저, 영어 단어 경계는 위와 같음)
    # glued 낱말은 앞이 영어 글자가 아닐 때만 (숫자는 된다: 10MB). 뒤 경계는 같다 (MBps 는 그대로)
    eng = "(?<![A-Za-z0-9])(?:{})(?![A-Za-z0-9])"
    eng_glued = "(?<![A-Za-z])(?:{})(?![A-Za-z0-9])"
    alts = [(eng_glued if w in glued else eng).format(_alt(w)) if w in words else _alt(w)
            for w in sorted({**words, **(phrases or {})}, key=lambda w: (-len(w), w))]  # fmt: skip
    return re.compile("|".join(alts))


def glued_to_word(text: str, start: int, end: int) -> bool:
    """text[start:end] 낱말이 숫자 바로 뒤에 붙었는데 숫자에서 바꾸면 안 되는 경우:
    숫자 덩어리 앞이 영어 글자이거나 (B2B, A4MB, v1.5MB), 숫자와 합쳐 기호 표기(3x, 3.5X)가 되는 경우 (기호 표기 규칙이 우선)."""
    if start == 0 or not text[start - 1].isdigit():
        return False
    i = start
    while i > 0 and (text[i - 1].isdigit() or text[i - 1] == "."):
        i -= 1
    return (i > 0 and re.match(r"[A-Za-z]", text[i - 1]) is not None) or _NUMTOKEN.fullmatch(text[i:end]) is not None


def to_speech_index(k: int, replacements: tuple[Replacement, ...]) -> int:
    """clean_text 위치 k -> speech text 위치. 바꾼 단어 안쪽이면 그 단어의 음성 시작 위치."""
    shift = 0
    for r in replacements:
        a, b = r.clean
        if k < a:
            break
        if k < b:
            return r.speech[0]
        shift = r.speech[1] - b
    return k + shift


# 고유어로 세는 단위: "12장면" -> "열두 장면" (음성 글자만, 대본·자막은 그대로). 99까지만, 2026-11-26 윤서가 고른 단위.
# 일부러 뺀 것: 번(5번 수정 / 5번 문제), 장(예순 장 / 육십 장), 시, 그리고 한자어로 읽는 단위(분·초·년·월·일·주·개월·층·원·쪽·단계·%)
NATIVE_UNITS = ("장면", "편", "개", "명", "가지", "시간", "번째", "줄", "군데", "곳", "권", "마리", "살")
_NATIVE_ONES = {1: "한", 2: "두", 3: "세", 4: "네", 5: "다섯", 6: "여섯", 7: "일곱", 8: "여덟", 9: "아홉"}
_NATIVE_TENS = {1: "열", 2: "스물", 3: "서른", 4: "마흔", 5: "쉰", 6: "예순", 7: "일흔", 8: "여든", 9: "아흔"}
# 단위 바로 뒤에 붙어도 되는 조사·말 (12장면을, 3개씩, 2시간 동안). 이것도 아니고 한글이 이어지면 단위가 아니라 다른 낱말의 첫 글자로 본다:
# "Windows 10 개발", "1 개요", "3 명령어", "2 권한" 은 숫자를 그대로 둔다 (2026-11-26). "요"·"인"은 "개요"·"개인"과 겹쳐서 넣지 않는다
_UNIT_TAILS = (
    "으로", "에서", "에게", "보다", "부터", "까지", "마다", "밖에", "동안", "짜리", "정도", "만큼", "처럼", "이상", "이하", "미만", "남짓", "가량", "예요", "입니다",
    "을", "를", "이", "가", "은", "는", "의", "에", "와", "과", "로", "도", "만", "씩", "째", "쯤", "뿐", "나", "랑", "고", "며", "내", "중", "전", "후",
)  # fmt: skip
_UNITS_RE = "(?:" + "|".join(sorted(NATIVE_UNITS, key=len, reverse=True)) + ")"
_TAILS_RE = "(?:" + "|".join(sorted(_UNIT_TAILS, key=len, reverse=True)) + ")"
# 숫자 덩어리 전체(앞뒤에 숫자·소수점·쉼표·영어가 붙지 않고, 범위·비율(10~20명, 1:1)의 뒤 숫자도 아님) + 띄어쓰기 0~1칸 + 단위(+ 조사 또는 한글이 아닌 글자·글 끝).
# 서수 "제1편"·"제 3권"은 한자어(제일 편)라 뺀다. "문제3개"처럼 "제"가 낱말 끝 글자면 서수가 아니다. 개월·개국·개년은 한자어라 native_number_spans 에서 뺀다
_NATIVE_NUMBER = re.compile(
    r"(?<![0-9A-Za-z.,~:/-])(?<!(?<![가-힣])제)(?<!(?<![가-힣])제 )([1-9][0-9]?)(?![0-9]|[.,][0-9])( ?)"
    r"(?=" + _UNITS_RE + "(?:" + _TAILS_RE + r"|(?![가-힣])))"
)


def native_number(n: int, unit: str = "") -> str:
    """1~99 를 단위 앞에서 읽는 고유어로: 1 한, 20 스무, 21 스물한. "번째" 앞의 1 은 첫."""
    if unit == "번째" and n == 1:
        return "첫"
    tens, ones = divmod(n, 10)
    if tens == 2 and ones == 0:
        return "스무"
    return _NATIVE_TENS.get(tens, "") + _NATIVE_ONES.get(ones, "")


def native_number_spans(clean: str) -> list[tuple[int, int, str]]:
    """clean_text 에서 고유어로 바꿀 숫자 구간: (시작, 끝, 읽는 글자). 숫자 뒤 띄어쓰기가 없으면 읽는 글자 끝에 한 칸을 넣는다 (12장면 -> 열두 장면)."""
    out = []
    for m in _NATIVE_NUMBER.finditer(clean):
        unit = next(u for u in sorted(NATIVE_UNITS, key=len, reverse=True) if clean.startswith(u, m.end()))
        if unit == "개" and clean.startswith(("개월", "개국", "개년"), m.end()):
            continue
        say = native_number(int(m.group(1)), unit)
        out.append((m.start(1), m.end(1), say if m.group(2) else say + " "))
    return out


# 숫자 + 단위: "30MB" -> "삼십 메가바이트" (음성 글자만, 대본·자막은 그대로). 단위와 발음은 사전의 "units" (2026-12-02, 진짜 음성으로 들어 보고
# 숫자+단위만 어색하게 읽어서 넣음: 30MB 의 메가, 3ms 의 3 을 영어로). 숫자는 한자어 한글(1,024 -> 천이십사, 1.5 -> 일 점 오).
_SINO = "영일이삼사오육칠팔구"
_SINO_GROUPS = ("", "만", "억", "조", "경")
_UNIT_NUM = r"[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]+(?:\.[0-9]+)?"  # 1,024 · 1.5 · 30 (쉼표는 세 자리씩일 때만)
# 숫자 앞: 영어·숫자·소수점·쉼표·밑줄·범위·비율 기호가 붙지 않음 (A4MB, v1.5MB, 1~3GB, 10-20ms, 1:2GB 는 그대로), "~ 3GB"·"- 3GB" 도 그대로.
# 단위 뒤: 영어·숫자·밑줄이 이어지지 않음 (MBps, MBTI 는 그대로, 한글 조사는 된다), 범위의 앞쪽(3GB~5GB, 3GB - 5GB)도 그대로.
_UNIT_BEFORE = r"(?<![0-9A-Za-z_.,~:/\-–])(?<![~\-–] )"
_UNIT_AFTER = r"(?![A-Za-z0-9_])(?! ?[~\-–] ?[0-9])"


def _sino_four(n: int) -> str:
    out = ""
    for unit, name in ((1000, "천"), (100, "백"), (10, "십")):
        d = n // unit % 10
        if d:
            out += ("" if d == 1 else _SINO[d]) + name
    return out + (_SINO[n % 10] if n % 10 else "")


def sino_number(text: str) -> str:
    """숫자 글자(쉼표·소수점 가능)의 한자어 읽기: 30 삼십, 1,024 천이십사, 10000 만, 1.5 일 점 오, 0.25 영 점 이 오. 너무 크면(경 넘음) 한 자씩."""
    whole, _, frac = text.replace(",", "").partition(".")
    n = int(whole)
    if n == 0:
        head = "영"
    elif n >= 10**20:
        head = " ".join(_SINO[int(c)] for c in whole)
    else:
        parts, i = [], 0
        while n:
            g = n % 10000
            if g:
                parts.append(("" if i == 1 and g == 1 else _sino_four(g)) + _SINO_GROUPS[i])  # 10000 은 일만이 아니라 만
            n //= 10000
            i += 1
        head = "".join(reversed(parts))
    return f"{head} 점 {' '.join(_SINO[int(c)] for c in frac)}" if frac else head


@lru_cache(maxsize=8)
def _unit_pattern(units: tuple[str, ...]) -> re.Pattern:
    alts = "|".join(re.escape(u) for u in sorted(units, key=lambda u: (-len(u), u)))  # 긴 단위 먼저 (Mbps > MB 는 겹치지 않지만 안전하게)
    return re.compile(rf"{_UNIT_BEFORE}({_UNIT_NUM})( ?)({alts}){_UNIT_AFTER}")


def unit_number_spans(clean: str, units: dict[str, str]) -> list[tuple[int, int, str]]:
    """clean_text 에서 숫자+단위로 바꿀 구간: (시작, 끝, 읽는 글자). 30MB / 30 MB -> "삼십 메가바이트" (숫자와 단위 사이에 한 칸)."""
    if not units:
        return []
    out = []
    for m in _unit_pattern(tuple(units)).finditer(clean):
        if not m.group(2) and glued_to_word(clean, m.start(3), m.end(3)):  # #215 예외 (B2B, A4MB, v1.5MB, 3x) 를 그대로 따른다
            continue
        out.append((m.start(), m.end(), f"{sino_number(m.group(1))} {units[m.group(3)]}"))
    return out


def to_speech(parsed: ParsedScript, words: dict[str, str] | None = None,
              phrases: dict[str, str] | None = None, lexicon: Lexicon | None = None) -> Speech:  # fmt: skip
    """lexicon 을 주면 그 표(공통 사전 + 용어집)를 쓴다. 없으면 words/phrases, 그것도 없으면 공통 사전."""
    glued: frozenset[str] = frozenset()
    if lexicon is not None:
        words, phrases = lexicon.words, lexicon.phrases
        glued = frozenset(w for w in lexicon.user_words if len(w) >= 2 and w in words)  # 한 글자(x, B)는 예전처럼 숫자 뒤에서 안 바꾼다
    words = load_dictionary() if words is None else words
    phrases = load_phrases() if phrases is None else phrases
    table = {**words, **phrases}  # 구절에는 한글이 있어 영어 단어와 겹치지 않는다
    pat = _pattern(words, phrases, glued)
    clean = parsed.clean_text
    matches = [m for m in pat.finditer(clean)
               if not (m.group(0) in glued and glued_to_word(clean, m.start(), m.end()))] if pat else []  # fmt: skip
    spans = [(m.start(), m.end(), table[m.group(0)], False) for m in matches]
    # 숫자+단위 (30MB -> 삼십 메가바이트): 같은 단위를 사람이 등록했으면(대소문자 변형 포함) 그 읽는 법이 우선이라 공통 단위를 쓰지 않고,
    # 사전·용어집에 걸린 구간과 겹쳐도 그쪽이 우선
    units = {u: say for u, say in load_units().items() if u not in words}
    spans += [(a, b, say, True) for a, b, say in unit_number_spans(clean, units) if not any(x < b and a < y for x, y, _, _ in spans)]
    # 고유어 숫자 (12장면 -> 열두 장면): 사전·용어집에 걸린 구간과 겹치면 사람이 등록한 쪽이 우선
    spans += [(a, b, say, True) for a, b, say in native_number_spans(clean) if not any(x < b and a < y for x, y, _, _ in spans)]
    spans.sort()
    if not spans:
        return Speech(clean, parsed, ())
    parts, reps, pos, out_len = [], [], 0, 0
    for start, end, say, native in spans:
        parts.append(clean[pos:start])
        out_len += start - pos
        reps.append(Replacement(clean[start:end], say, (start, end), (out_len, out_len + len(say)), native))
        parts.append(say)
        out_len += len(say)
        pos = end
    parts.append(clean[pos:])
    text = "".join(parts)
    reps_t = tuple(reps)
    markers = [Marker(mk.id, to_speech_index(mk.char_index, reps_t)) for mk in parsed.markers]
    return Speech(text, ParsedScript(text, markers, list(parsed.warnings)), reps_t)


def clean_char_times(
    speech: Speech, clean_text: str, stamps: list[CharTimestamp] | None
) -> tuple[list[list[float]] | None, str | None]:
    """원래 글자(clean_text)마다 [시작, 끝] 초. 바꾼 단어의 글자는 그 단어 음성 구간 전체. (값, 못 만든 이유)"""
    if not stamps:
        return None, "타임스탬프 없음"
    if len(stamps) != len(speech.text):
        return None, f"타임스탬프 수({len(stamps)})와 음성 글자 수({len(speech.text)})가 다름"
    times: list[list[float]] = []
    pos = 0
    for r in (*speech.replacements, None):
        end = r.clean[0] if r else len(clean_text)
        for k in range(pos, end):
            s = stamps[to_speech_index(k, speech.replacements)]
            times.append([round(s.start, 3), round(s.end, 3)])
        if r:
            c, d = r.speech
            span = [round(stamps[c].start, 3), round(stamps[d - 1].end, 3)]
            times += [list(span) for _ in range(r.clean[1] - r.clean[0])]
            pos = r.clean[1]
    return times, None


def timing_record(speech: Speech, clean_text: str, stamps: list[CharTimestamp] | None, source: str) -> dict:
    """씬 timing.json 내용 (Architecture 5-2 "timing.json")."""
    chars, reason = clean_char_times(speech, clean_text, stamps)
    return {
        "version": TIMING_VERSION,
        "clean_text": clean_text,
        "speech_text": speech.text,
        "source": source,  # measured | estimated | mock
        "chars": chars,  # len == len(clean_text), 없으면 null
        "reason": reason,
        "replacements": [{"word": r.word, "say": r.say, "clean": list(r.clean), "speech": list(r.speech)}
                         for r in speech.replacements],  # fmt: skip
    }

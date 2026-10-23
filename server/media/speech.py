"""음성으로 보낼 글자(speech text) 만들기: 발음 사전(`pronunciation_ko.json`)으로 영어 단어만 바꾼다.

대본·clean_text 는 그대로 두고 TTS 에 보낼 때만 바꾼다. 바꾼 구간을 남겨 두어
(1) 마커 위치를 음성 글자 위치로 옮겨 큐를 계산하고 (2) 원래 글자별 시각(timing.json)을 만든다.
사전에 걸리는 단어가 없으면 입력 ParsedScript 를 그대로 돌려준다 (큐·음성 요청이 바이트까지 같음).
"""

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from media.cues import Marker, ParsedScript
from providers.base import CharTimestamp

DICTIONARY_PATH = Path(__file__).with_name("pronunciation_ko.json")
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*")
TIMING_VERSION = 1


class PronunciationError(ValueError):
    """발음 사전 파일 형식 오류."""


@dataclass(frozen=True)
class Replacement:
    word: str
    say: str
    clean: tuple[int, int]  # clean_text[a:b] == word
    speech: tuple[int, int]  # speech_text[c:d] == say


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


@lru_cache(maxsize=1)
def load_dictionary(path: Path = DICTIONARY_PATH) -> dict[str, str]:
    return check_dictionary(json.loads(Path(path).read_text(encoding="utf-8")))


def _pattern(words: dict[str, str]) -> re.Pattern | None:
    if not words:
        return None
    alts = "|".join(re.escape(w) for w in sorted(words, key=lambda w: (-len(w), w)))  # 긴 단어 먼저
    return re.compile(rf"(?<![A-Za-z0-9])(?:{alts})(?![A-Za-z0-9])")  # 대소문자 구분, 영어 단어 경계만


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


def to_speech(parsed: ParsedScript, words: dict[str, str] | None = None) -> Speech:
    words = load_dictionary() if words is None else words
    pat = _pattern(words)
    clean = parsed.clean_text
    matches = list(pat.finditer(clean)) if pat else []
    if not matches:
        return Speech(clean, parsed, ())
    parts, reps, pos, out_len = [], [], 0, 0
    for m in matches:
        parts.append(clean[pos : m.start()])
        out_len += m.start() - pos
        say = words[m.group(0)]
        reps.append(Replacement(m.group(0), say, (m.start(), m.end()), (out_len, out_len + len(say))))
        parts.append(say)
        out_len += len(say)
        pos = m.end()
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

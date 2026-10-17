"""대본의 {{요소id}} 마커 처리: 마커 제거 + 강조 큐 계산 (Architecture 5장).

마커 규칙: ``{{e숫자}}`` 만 인정. 그 외 ``{{ }}`` 는 CueMarkerError.
clean_text 는 마커만 제거하고 공백은 건드리지 않는다 (TTS에 보내는 텍스트와 동일).
"""

import hashlib
import re
from dataclasses import dataclass, field

from providers.base import CharTimestamp

_MARKER = re.compile(r"\{\{(.*?)\}\}", re.DOTALL)
_VALID_ID = re.compile(r"e\d+")


class CueMarkerError(ValueError):
    """형식이 틀린 마커."""


@dataclass(frozen=True)
class Marker:
    id: str
    char_index: int  # clean_text 에서 이 마커 바로 뒤에 오는 글자의 위치


@dataclass
class ParsedScript:
    clean_text: str
    markers: list[Marker]
    warnings: list[str] = field(default_factory=list)


@dataclass
class CueResult:
    cues: list[dict]
    reason: str | None = None
    warnings: list[str] = field(default_factory=list)


def parse_markers(script: str) -> ParsedScript:
    parts: list[str] = []
    markers: list[Marker] = []
    warnings: list[str] = []
    seen: set[str] = set()
    length = 0
    pos = 0

    def check_stray(segment: str, offset: int) -> None:
        for token in ("{{", "}}"):
            i = segment.find(token)
            if i != -1:
                raise CueMarkerError(
                    f"짝이 맞지 않는 '{token}' (위치 {offset + i}): "
                    f"{script[max(0, offset + i - 5): offset + i + 10]!r}"
                )

    for m in _MARKER.finditer(script):
        text = script[pos : m.start()]
        check_stray(text, pos)
        parts.append(text)
        length += len(text)
        pos = m.end()

        marker_id = m.group(1)
        if not _VALID_ID.fullmatch(marker_id):
            raise CueMarkerError(
                f"잘못된 마커 형식 {m.group(0)!r} (위치 {m.start()}): {{{{e숫자}}}} 형식만 허용"
            )
        if marker_id in seen:
            warnings.append(f"중복 마커 {marker_id} 무시 (위치 {m.start()})")
            continue
        seen.add(marker_id)
        markers.append(Marker(id=marker_id, char_index=length))

    tail = script[pos:]
    check_stray(tail, pos)
    parts.append(tail)
    return ParsedScript("".join(parts), markers, warnings)


def compute_cues(
    parsed: ParsedScript,
    char_timestamps: list[CharTimestamp] | None,
    action: str = "highlight",
) -> CueResult:
    warnings = list(parsed.warnings)
    if not char_timestamps:
        return CueResult([], "타임스탬프 없음: 강조 없이 렌더", warnings)
    if len(char_timestamps) != len(parsed.clean_text):
        warnings.append(
            f"타임스탬프 수({len(char_timestamps)})와 글자 수"
            f"({len(parsed.clean_text)})가 달라 큐를 만들지 않음"
        )
        return CueResult([], "타임스탬프와 텍스트 길이 불일치", warnings)

    cues = []
    for mk in parsed.markers:
        if mk.char_index < len(char_timestamps):
            t = char_timestamps[mk.char_index].start
        else:  # 텍스트 맨 끝의 마커
            t = char_timestamps[-1].end
        cues.append({"t": round(t, 3), "target": mk.id, "action": action})
    cues.sort(key=lambda c: c["t"])
    return CueResult(cues, None, warnings)


def script_hash(script: str) -> str:
    """마커를 제거한 clean_text 의 sha256 (TTS 캐시 키)."""
    return hashlib.sha256(parse_markers(script).clean_text.encode("utf-8")).hexdigest()

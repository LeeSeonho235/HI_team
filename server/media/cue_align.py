"""강조 마커를 그 항목을 실제로 말하는 곳으로 옮긴다 (화면 강조와 목소리 맞추기).

대본 프롬프트는 "마커는 그 항목을 처음 말하는 구절 바로 앞"이라고 지시하지만 코드로 확인하지 않았다 (11-3 한계).
모델이 마커를 한두 어절 앞이나 다음 문장 앞에 두면 강조가 목소리보다 먼저 또는 늦게 켜진다.

규칙 (결정적):
- 마커 id 마다 찾을 말(target)을 받는다 ({"e1": 항목 글, ...}). None 이면 그 마커는 그대로 둔다 (그림 e1 등).
  id 로 짝지으므로 대본 속 마커 순서가 항목 순서와 달라도(e3, e1, e2) 각 마커가 자기 항목의 말을 찾는다.
- 찾는 범위: 마커가 있는 문장의 시작(앞 마커보다 뒤) ~ 다음 마커의 원래 위치 앞. 앞 문장으로는 가지 않는다
  (도입 문장의 미리 보기 나열로 모든 강조가 몰리지 않게).
- 찾는 말: 항목 글 전체, 없으면 항목의 낱말(2글자 이상, 뒤 조사를 뗀 것) 중 범위에서 가장 먼저 나오는 것.
- 찾은 글자가 든 어절의 첫 글자 바로 앞으로 옮긴다. 못 찾으면 그대로 둔다.
- clean_text(마커를 지운 대본)는 바뀌지 않는다: 음성, 음성 캐시, script_hash 가 그대로이고 큐 시각만 바뀐다.
"""

import re
from dataclasses import dataclass

from media.cues import parse_markers

_WORD = re.compile(r"[0-9A-Za-z가-힣]+")
_PARTICLES = ("으로", "에서", "에게", "까지", "부터", "보다", "처럼", "이란", "이나", "은", "는", "이", "가", "을", "를",
              "의", "에", "로", "와", "과", "도", "만")  # fmt: skip
_SENTENCE_END = re.compile(r"[.?!。！？]\s")
_BOUNDARY = re.compile(r"[\s\"'“”‘’(\[「『<]")


@dataclass(frozen=True)
class Move:
    marker: str
    from_index: int  # clean_text 글자 위치
    to_index: int

    def as_dict(self) -> dict:
        return {"marker": self.marker, "from": self.from_index, "to": self.to_index}


def target_words(target: str) -> list[str]:
    """찾을 낱말: 2글자 이상, 뒤 조사를 뗀 것 (뗀 뒤 2글자 미만이면 그대로). 중복 없이 나온 순서대로."""
    out: list[str] = []
    for w in _WORD.findall(target):
        for p in _PARTICLES:
            if w.endswith(p) and len(w) - len(p) >= 2:
                w = w[: -len(p)]
                break
        if len(w) >= 2 and w not in out:
            out.append(w)
    return out


def _sentence_start(text: str, index: int) -> int:
    """index 가 든 문장의 첫 글자 위치."""
    start = 0
    for m in _SENTENCE_END.finditer(text, 0, index):
        start = m.end()
    return start


def _word_start(text: str, index: int, lo: int) -> int:
    """index 글자가 든 어절의 첫 글자 위치 (lo 보다 앞으로 가지 않는다)."""
    while index > lo and not _BOUNDARY.match(text[index - 1]):
        index -= 1
    return index


def _find(text: str, target: str, lo: int, hi: int) -> int | None:
    """범위 [lo, hi) 에서 target 이 처음 나오는 위치. 글 전체가 먼저, 없으면 낱말 중 가장 먼저 나오는 것."""
    whole = " ".join(target.split())
    if len(whole) >= 2:
        i = text.find(whole, lo, hi)
        if i != -1:
            return i
    hits = [i for w in target_words(target) if (i := text.find(w, lo, hi)) != -1]
    return min(hits) if hits else None


def align_markers(script: str, targets: dict[str, str | None]) -> tuple[str, list[Move]]:
    """(마커를 옮긴 대본, 옮긴 기록). targets: {마커 id: 그 항목 글 또는 None}.

    대본의 마커 id 집합이 targets 의 키와 다르거나 중복 마커가 있으면 손대지 않는다. 찾는 범위는 대본에 나온 차례로 정한다
    (앞 마커보다 앞으로 가지 않고 다음 마커의 원래 위치를 넘지 않는다): 마커 순서는 그대로 두고 자리만 옮긴다.
    """
    parsed = parse_markers(script)
    text, markers = parsed.clean_text, parsed.markers
    if parsed.warnings or sorted(m.id for m in markers) != sorted(targets):
        return script, []
    old = [m.char_index for m in markers]
    new: list[int] = []
    moves: list[Move] = []
    for k, m in enumerate(markers):
        target = targets[m.id]
        floor = new[-1] if new else 0  # 앞 마커보다 앞으로 가지 않는다 (원래 같은 자리면 그대로)
        pos = max(old[k], floor)
        if target:  # 찾기는 앞 마커 바로 뒤 글자부터 (같은 낱말을 가진 앞 항목의 어절로 끌려가지 않게)
            lo = max(_sentence_start(text, old[k]), floor + 1 if new else 0)
            hi = old[k + 1] if k + 1 < len(old) else len(text)
            found = _find(text, target, lo, hi)
            if found is not None:
                pos = max(_word_start(text, found, lo), floor)
        if pos != old[k]:
            moves.append(Move(m.id, old[k], pos))
        new.append(pos)
    if not moves:
        return script, []
    parts, last = [], 0
    for m, pos in zip(markers, new, strict=True):
        parts += [text[last:pos], "{{" + m.id + "}}"]
        last = pos
    parts.append(text[last:])
    return "".join(parts), moves

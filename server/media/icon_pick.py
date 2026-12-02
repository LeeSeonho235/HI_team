"""설명형 장면 항목의 아이콘 고르기. 이름은 renderer/src/icons/catalog.json(허용 목록) 안에서만 고른다.

규칙(mock, 결정적): 항목의 머리(콜론·대시·여는 괄호 앞, 없으면 전체. 머리에 후보가 없으면 괄호 덧붙임을 지우고 다시)에 카탈로그의 뜻(ko)이 낱말 시작으로 나오거나, 영어 이름이 항목의 영어 낱말과 같으면 후보다.
다른 후보 안에 들어 있는 짧은 후보(예: "사람들" 안의 "사람")는 버리고, 남은 후보가 정확히 하나일 때만 고른다.
뜻이 너무 넓은 낱말(AMBIGUOUS_KO)은 규칙으로 고르지 않는다. 확실하지 않으면 null 이다.
LLM(real): 덱 하나에 한 번 호출해 모든 항목을 고르게 하고, 목록 밖 이름은 null 로 바꾼다 (프롬프트 server/prompts/icons.md).
"""

import json
import re
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel

from media.explainer import ICON_CATALOG, icon_names

PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "icons.md"
MIN_KO_CHARS = 2  # 한 글자 뜻(배, 비, 눈, 새 등)은 다른 낱말 안에 너무 자주 나온다
# 뜻이 넓어 항목 글에 나와도 그 그림이 맞다고 보기 어려운 낱말 (규칙에서만 제외, LLM 은 판단한다)
AMBIGUOUS_KO = frozenset({
    "보기", "확인", "표시", "추가", "제거", "시작", "정보", "중요", "작성", "성공", "실패", "취소", "반복", "나누기", "합치기",
    "공정", "대기", "이력", "신호", "계산", "측정", "강조", "목록", "진행중", "완료", "주의", "경고", "위험", "금지", "질문",
    "새기능", "목표", "구성요소", "표", "코드", "연결", "교환", "보호", "저장", "공유", "만족", "불만", "좋아함", "성장",
    "터미널",  # 버스 터미널과 컴퓨터 터미널
})  # fmt: skip
# 항목의 머리와 설명을 나누는 기호. 설명 부분의 낱말은 그 항목의 뜻이 아닐 때가 많다 ("공개 금지 — 코드·문서에 ...")
_HEAD_SPLIT = re.compile(r"\s*(?:[:：(（]|\s[—–-]\s|[—–])")
_EN_WORD = re.compile(r"[a-z]+")
# 괄호 덧붙임 ("모래시계소프트(가상) 정보 보안 수칙"의 "(가상)"). 머리에 후보가 없을 때만 지우고 머리를 다시 찾는다.
# 괄호 뒤가 띄어쓰기·글 끝일 때만 덧붙임으로 본다 ("…(가상)의 임직원, … 회사 정보" 처럼 조사가 붙은 긴 설명 문장은 그대로)
_PAREN_NOTE = re.compile(r"\s*[(（][^()（）]*[)）](?=\s|$)")
EN_BASE = 1_000_000


class IconPick(BaseModel):
    id: str
    icon: str | None = None


class IconsOut(BaseModel):
    icons: list[IconPick]


@lru_cache(maxsize=1)
def catalog() -> tuple[tuple[str, tuple[str, ...]], ...]:
    """(이름, 뜻들). 뜻 "달러, 외화" 같은 쉼표 목록은 나눈다."""
    data = json.loads(Path(ICON_CATALOG).read_text(encoding="utf-8"))
    return tuple((i["name"], tuple(k.strip() for k in i["ko"].split(",") if k.strip())) for i in data["icons"])


def _word_start(text: str, at: int) -> bool:
    return at == 0 or not ("가" <= text[at - 1] <= "힣" or text[at - 1].isalnum())


def _matches(text: str) -> list[tuple[int, int, str]]:
    """(시작, 끝, 아이콘 이름) 후보."""
    out: list[tuple[int, int, str]] = []
    words = _EN_WORD.findall(text.lower())
    for name, kos in catalog():
        for ko in kos:
            if len(ko) < MIN_KO_CHARS or ko in AMBIGUOUS_KO:
                continue
            at = text.find(ko)
            while at >= 0:
                if _word_start(text, at):
                    out.append((at, at + len(ko), name))
                    break
                at = text.find(ko, at + 1)
        parts = name.split("-")
        if len(name) >= 3 and all(p.isalpha() for p in parts):
            for k in range(len(words) - len(parts) + 1):
                if words[k : k + len(parts)] == parts:  # 영어 낱말 순번으로 위치를 센다 (한글 위치와 겹치지 않게 큰 수를 더함)
                    out.append((EN_BASE + k, EN_BASE + k + len(parts), name))
                    break
    return out


def head(text: str) -> str:
    """항목의 머리: 첫 구분 기호 앞 (비면 전체)."""
    h = _HEAD_SPLIT.split(text, maxsplit=1)[0].strip()
    return h or text


def rule_icon(text: str) -> str | None:
    """항목 글 하나의 아이콘 (확실할 때만, 아니면 None).

    머리에 후보가 없고 글에 괄호 덧붙임(뒤가 띄어쓰기·글 끝)이 있으면, 괄호를 지운 글의 머리로 한 번 더 찾는다
    (머리가 회사 이름 같은 고유명사라 빈칸이 되던 항목. 머리에서 찾던 항목과 콜론·대시 뒤 설명은 그대로 보지 않는다).
    """
    ms = _matches(head(text))
    if not ms and (plain := _PAREN_NOTE.sub("", text)) != text:
        ms = _matches(head(plain))
    kept = [m for m in ms if not any(o is not m and o[0] <= m[0] and m[1] <= o[1] and (o[1] - o[0]) > (m[1] - m[0]) for o in ms)]
    names = {m[2] for m in kept}
    return next(iter(names)) if len(names) == 1 else None


def _load_sections() -> dict[str, str]:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in PROMPT_PATH.read_text(encoding="utf-8").splitlines():
        m = re.fullmatch(r"<!-- (\S+) -->", line.strip())
        if m:
            current = m.group(1)
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    return {k: "\n".join(v).strip() for k, v in sections.items()}


def build_prompts(items: list[tuple[str, str, str]]) -> tuple[str, str]:
    """items: (id, 장면 제목, 항목 글)."""
    sec = _load_sections()
    vals = {
        "COUNT": str(len(items)),
        "CATALOG": "\n".join(f"{name} {', '.join(kos)}" for name, kos in catalog()),
        "ITEMS": "\n".join(f"{i} | {t} | {x}" for i, t, x in items),
    }
    fill = lambda s: re.sub(r"\{\{([A-Z]+)\}\}", lambda m: vals.get(m.group(1), m.group(0)), s)  # noqa: E731
    return "\n\n".join([sec["system"], fill(sec["rules"])]), fill(sec["user"])


def llm_icons(llm: object, items: list[tuple[str, str, str]]) -> tuple[dict[str, str | None], int]:
    """({id: 이름 또는 None}, 목록 밖이라 None 으로 바꾼 수). 응답에 없는 id 는 None. 호출 실패는 예외 그대로."""
    system, user = build_prompts(items)
    out = llm.generate_json(system, user, IconsOut)  # type: ignore[attr-defined]
    allowed = icon_names()
    picks: dict[str, str | None] = {i: None for i, _, _ in items}
    outside = 0
    for p in out.icons:
        if p.id not in picks or picks[p.id] is not None:
            continue
        name = (p.icon or "").strip()
        if name and name.lower() != "null" and name not in allowed:
            outside += 1
            name = ""
        picks[p.id] = name if name and name.lower() != "null" else None
    return picks, outside

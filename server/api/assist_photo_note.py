"""사진이 장면 주제와 관련 없어 보일 때의 알림 (막지는 않는다). 도우미 지시문 한 줄과 응답 필드(photo_note) 정리.

AI 에게는 "관련 없어 보이면 photo_note 로 알리되 요청대로 만들라"고만 한다. 응답의 photo_note 는 있을 때만 미리보기에 나가고,
화면은 AI 의 글 대신 정해 둔 문구만 보여 준다 (AI 의 글은 서버 로그에도 남기지 않는다).
"""

import re

RULE = (
    '6. 사진이 이 장면의 주제와 관련 없어 보이면, 그래도 요청대로 장면을 만들되 JSON 에 "photo_note" (짧은 한 문장: 무엇이 달라 보이는지)를 더해 그 사실을 알립니다. '
    "관련 있어 보이면 photo_note 는 쓰지 않습니다. 사진을 거부하거나 장면을 만들지 않는 일은 없습니다.\n"
)
MAX_CHARS = 120
_UNSAFE = re.compile(r"https?://|<|>|```|\{|\}|[\x00-\x08\x0b-\x1f]", re.IGNORECASE)


def clean(note: object) -> str | None:
    """AI 가 준 photo_note 를 정리한다. 문자열이 아니거나 비었거나 안전하지 않은 글이면 None (아무것도 보이지 않는다)."""
    if not isinstance(note, str):
        return None
    text = " ".join(note.split())
    if not text or _UNSAFE.search(text):
        return None
    return text[:MAX_CHARS]

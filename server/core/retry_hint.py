"""다시 시도(POST /api/jobs/{id}/retry)가 대본 단계에서 같은 응답을 되풀이하지 않게 하는 표시.

Claude 응답은 규칙 검사 전에 캐시에 저장된다. 규칙을 어긴 응답이 캐시에 남으면 같은 요청은 같은 응답을 받아 다시 실패한다.
다시 시도하는 작업 스레드만 이 표시를 세운다: 실패했던 장면 번호(fresh_scenes)의 호출은 캐시 읽기를 건너뛴다 (새 응답은 캐시에 덮어쓴다).
표시를 세우지 않으면(기본) 아무것도 바뀌지 않는다: 요청 내용, 캐시 키, 캐시 읽기는 그대로다. 표시는 스레드(컨텍스트)마다 따로라 다른 작업에 새지 않는다.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_fresh_scenes: ContextVar[frozenset[int]] = ContextVar("fresh_scenes", default=frozenset())
_skip_cache: ContextVar[bool] = ContextVar("skip_cache_read", default=False)


def fresh_scenes() -> frozenset[int]:
    return _fresh_scenes.get()


def skip_cache_read() -> bool:
    return _skip_cache.get()


@contextmanager
def use_fresh_scenes(indexes: "frozenset[int] | set[int] | None") -> Iterator[None]:
    """이 안에서 만드는 대본은 indexes 에 든 장면(0부터)의 LLM 캐시 읽기를 건너뛴다. 비어 있거나 None 이면 아무것도 하지 않는다."""
    token = _fresh_scenes.set(frozenset(indexes or ()))
    try:
        yield
    finally:
        _fresh_scenes.reset(token)


@contextmanager
def skipping_cache(active: bool) -> Iterator[None]:
    """active 일 때만 이 안의 LLM 호출이 캐시 읽기를 건너뛴다."""
    if not active:
        yield
        return
    token = _skip_cache.set(True)
    try:
        yield
    finally:
        _skip_cache.reset(token)

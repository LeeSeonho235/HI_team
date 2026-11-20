"""같은 이름 영상 구별 번호: "제목", "제목 (2)", "제목 (3)" …

번호가 붙는 곳은 이어서 만들기(새 작업)와 PPT 진짜 승인(원본과 같은 이름의 새 작업) 둘뿐이다. 처음 올린 영상·같은 자료 재업로드·직접 고친 제목은 그대로 둔다.
소유자별로 센다 (다른 사용자의 영상은 세지 않는다). 기본 제목 끝의 " (N)" 은 먼저 떼어낸 뒤 다음 번호를 붙인다 ("(2) (2)" 방지).
제목은 80자 제한이라 번호가 들어갈 자리만큼 기본 제목을 줄인다. 번호 계산과 job.json 쓰기는 LOCK 안에서 해야 동시 요청끼리 같은 번호를 받지 않는다.
"""

import re
import threading
from pathlib import Path

from api.jobs import JobStore, read_json, write_json_atomic
from api.uploads import DISPLAY_NAME_MAX

LOCK = threading.Lock()  # 번호를 정하고 job.json 에 쓰는 동안 잡는다 (프로세스 하나 안에서만. 서버는 한 프로세스)
_SUFFIX = re.compile(r"^(.*\S)\s+\(([2-9]|[1-9]\d{1,2})\)$")  # " (2)" ~ " (999)". 연도 같은 네 자리 괄호는 번호로 보지 않는다


def split_number(name: str) -> tuple[str, int]:
    """"제목 (3)" -> ("제목", 3), "제목" -> ("제목", 1)."""
    m = _SUFFIX.match((name or "").strip())
    return (m.group(1), int(m.group(2))) if m else ((name or "").strip(), 1)


def with_number(base: str, n: int) -> str:
    """번호 1 은 붙이지 않는다. 80자를 넘기지 않게 기본 제목을 줄인다."""
    if n <= 1:
        return base[:DISPLAY_NAME_MAX]
    tail = f" ({n})"
    return base[: DISPLAY_NAME_MAX - len(tail)].rstrip() + tail


def next_title(store: JobStore, name: str, owner: str | None, exclude: str | None = None) -> str:
    """name 의 기본 제목으로 이 소유자가 이미 가진 가장 큰 번호 + 1 을 붙인 제목. exclude: 세지 않을 작업 id (번호를 매길 그 작업)."""
    base, _ = split_number(name)
    if not base:
        return name
    top = 0
    for job_id in store.all_ids():
        if job_id == exclude:
            continue
        meta = store.meta(store.root / job_id)
        if meta.get("kind") == "example" or (meta.get("owner") or None) != (owner or None):
            continue
        b, n = split_number(str(meta.get("display_name") or ""))
        if b == base:
            top = max(top, n)
    return with_number(base, max(top, 1) + 1) if top else base


def renumber_in_place(store: JobStore, job_dir: Path, owner: str | None) -> str | None:
    """이미 있는 작업(job_dir)의 display_name 에 번호를 다시 적용하고 job.json 을 고친다 (목차 제목으로 덮어쓴 뒤). LOCK 안에서 부른다. 바뀌었으면 새 이름."""
    meta = read_json(job_dir / "job.json") or {}
    name = str(meta.get("display_name") or "")
    new = next_title(store, name, owner, exclude=job_dir.name)
    if new == name:
        return None
    write_json_atomic(job_dir / "job.json", {**meta, "display_name": new})
    return new

"""글자 없는 PDF(그림으로만 된 쪽)를 AI 로 읽어 글자로 옮긴다.

흐름: PDF -> pdftoppm 으로 쪽 이미지(jpeg, 긴 변 1568px) -> 5쪽씩 묶어 llm.generate_json(images=...) -> <read_dir>/<pdf sha256>.json.
- 외부 호출은 주입받은 llm 으로만 한다 (이 모듈은 키를 읽지도, 네트워크를 부르지도 않는다).
  llm 은 max_tokens=READ_MAX_TOKENS 이상으로 만들어 넘긴다.
- 쪽 이미지는 임시 폴더에 만들고 끝나면 지운다. 이미지·경로는 로그와 오류 메시지에 남기지 않는다.
- 자동 재호출은 없다. 실패하면 멈추고, 다시 실행하면 이미 읽은 묶음(<sha>.partial.json)은 다시 부르지 않는다.
"""

import hashlib
import json
import re
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel

from core.proc import child_env

PROMPT_VERSION = "read-pages-v1"
BUNDLE_PAGES = 5
MAX_PAGES = 60
READ_MAX_TOKENS = 8000
READ_MODEL = "claude-sonnet-5-5"  # 그림을 읽는 것이 확인된 모델 (웹 서버가 읽기용 llm 을 만들 때 쓴다)
READ_TIMEOUT_S = 180.0
SCALE_TO = 1568
PDF_TIMEOUT_S = 120
TRUNCATED_CODE = "pdf_pages_truncated"  # sources.py 의 기존 경고 코드를 재사용한다

SYSTEM = (
    "You transcribe page images of a document into text. Output JSON only, no commentary."
)
PROMPT = (
    "첨부한 이미지는 문서의 {first}쪽부터 {last}쪽까지이며, 이미지 순서가 쪽 순서입니다.\n"
    "각 쪽에 보이는 글자를 그대로 옮겨 적으세요.\n"
    "- 요약, 추측, 없는 내용 추가는 금지입니다. 보이는 글자만 옮깁니다.\n"
    "- 제목은 줄 맨 앞에 두고, 표는 칸을 | 로 구분한 줄로, 목록은 '- ' 로 시작하는 줄로 적습니다.\n"
    "- 읽을 수 없는 곳은 [읽을 수 없음] 으로 표시합니다.\n"
    "- 쪽마다 쪽 번호(page, 위에 적은 문서 안의 쪽 번호)를 함께 돌려줍니다.\n"
    '다음 JSON 형식으로만 답하세요: {{"pages":[{{"page":정수,"text":"문자열"}}]}}'
)


class PageText(BaseModel):
    page: int
    text: str


class PagesResult(BaseModel):
    pages: list[PageText]


class PageReadError(Exception):
    """code: pdf_unreadable | pdf_convert_failed | page_mismatch. 메시지에 경로·이미지는 없다."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


def pdf_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def result_path(read_dir: Path, sha: str) -> Path:
    return read_dir / f"{sha}.json"


def load_read_pages(read_dir: Path | None, sha: str) -> list[str] | None:
    """저장된 읽기 결과의 쪽 글(1쪽부터 순서대로). 없거나 깨졌으면 None."""
    if read_dir is None:
        return None
    try:
        data = json.loads(result_path(read_dir, sha).read_text(encoding="utf-8"))
        pages = sorted(data["pages"], key=lambda p: p["page"])
        if data.get("sha256") != sha or not pages or [p["page"] for p in pages] != list(range(1, len(pages) + 1)):
            return None
        return [str(p["text"]) for p in pages]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _page_count(pdf: Path) -> int:
    try:
        r = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, timeout=PDF_TIMEOUT_S, env=child_env())
    except (FileNotFoundError, subprocess.TimeoutExpired):
        raise PageReadError("pdf_unreadable", "pdfinfo 를 실행하지 못함") from None
    m = re.search(rb"^Pages:\s+(\d+)", r.stdout, re.M)
    if r.returncode != 0 or not m:
        raise PageReadError("pdf_unreadable", "PDF 쪽 수를 읽지 못함")
    return int(m.group(1))


def _render(pdf: Path, first: int, last: int, out_dir: Path) -> list[str]:
    """first..last 쪽을 jpeg 로 만들어 쪽 순서대로 경로를 돌려준다."""
    try:
        r = subprocess.run(
            ["pdftoppm", "-jpeg", "-scale-to", str(SCALE_TO), "-f", str(first), "-l", str(last), str(pdf), str(out_dir / "p")],
            capture_output=True,
            timeout=PDF_TIMEOUT_S,
            env=child_env(),
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        raise PageReadError("pdf_convert_failed", "pdftoppm 을 실행하지 못함") from None
    files = sorted(out_dir.glob("p-*.jpg"), key=lambda f: int(f.stem.split("-")[-1]))
    if r.returncode != 0 or len(files) != last - first + 1:
        raise PageReadError("pdf_convert_failed", "쪽 이미지를 만들지 못함")
    return [str(f) for f in files]


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def read_pdf_pages(
    pdf: Path,
    read_dir: Path,
    llm,
    *,
    on_progress: Callable[[int, int], None] | None = None,
    max_pages: int = MAX_PAGES,
) -> dict:
    """PDF 의 쪽을 읽어 <read_dir>/<sha256>.json 에 저장하고 그 내용을 돌려준다.

    {"sha256", "pages":[{"page","text"}], "model", "prompt_version", "truncated"}.
    쪽이 max_pages 보다 많으면 앞쪽만 읽고 truncated=True (경고 코드는 TRUNCATED_CODE).
    on_progress(읽은 쪽, 전체 쪽) 는 묶음이 끝날 때마다 부른다.
    """
    sha = pdf_sha256(pdf)
    model = str(getattr(llm, "model", "unknown"))
    total = _page_count(pdf)
    last = min(total, max_pages)
    if last <= 0:
        raise PageReadError("pdf_unreadable", "읽을 쪽이 없음")
    truncated = total > max_pages
    final = result_path(read_dir, sha)
    partial = read_dir / f"{sha}.partial.json"

    def _same(d: dict) -> bool:
        return d.get("sha256") == sha and d.get("model") == model and d.get("prompt_version") == PROMPT_VERSION

    try:  # 이미 끝까지 읽은 결과가 같은 조건이면 그대로 쓴다
        done = json.loads(final.read_text(encoding="utf-8"))
        if _same(done) and [p["page"] for p in done["pages"]] == list(range(1, last + 1)):
            if on_progress:
                on_progress(last, last)
            return done
    except (OSError, ValueError, KeyError, TypeError):
        pass

    got: dict[int, str] = {}
    try:  # 중간에 멈춘 묶음 이어받기
        part = json.loads(partial.read_text(encoding="utf-8"))
        if _same(part):
            got = {int(p["page"]): str(p["text"]) for p in part["pages"] if 1 <= int(p["page"]) <= last}
    except (OSError, ValueError, KeyError, TypeError):
        got = {}

    if on_progress:
        on_progress(len(got), last)
    for first in range(1, last + 1, BUNDLE_PAGES):
        end = min(first + BUNDLE_PAGES - 1, last)
        want = list(range(first, end + 1))
        if all(n in got for n in want):
            continue
        with tempfile.TemporaryDirectory(prefix="pageread-") as tmp:
            images = _render(pdf, first, end, Path(tmp))
            res = llm.generate_json(
                SYSTEM, PROMPT.format(first=first, last=end), PagesResult, images=images, timeout=READ_TIMEOUT_S
            )
        if sorted(p.page for p in res.pages) != want:
            raise PageReadError("page_mismatch", f"{first}~{end}쪽 묶음의 응답 쪽 번호가 맞지 않음")
        for p in res.pages:
            got[p.page] = p.text
        _write_json(
            partial,
            {"sha256": sha, "model": model, "prompt_version": PROMPT_VERSION, "pages": [{"page": n, "text": got[n]} for n in sorted(got)]},
        )
        if on_progress:
            on_progress(len(got), last)

    out = {
        "sha256": sha,
        "pages": [{"page": n, "text": got[n]} for n in range(1, last + 1)],
        "model": model,
        "prompt_version": PROMPT_VERSION,
        "truncated": truncated,
    }
    _write_json(final, out)
    partial.unlink(missing_ok=True)
    return out

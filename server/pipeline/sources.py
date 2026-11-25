"""참고 자료 읽기 (SOURCES): python -m pipeline.sources <파일...> --out <dir> [--root <dir>]

TXT, Markdown, 글이 있는 PDF, PPTX 를 읽어 출처를 가리킬 수 있는 조각으로 정리한 <out>/sources.json 을 만든다.
외부 호출 없음. 목차·대본 만들기는 이 단계의 범위가 아니다.

id (다시 실행해도 같다. 시각·난수·입력 순서를 쓰지 않는다):
  - 자료 id = "s" + 파일 바이트 sha256 앞 8자리. 이름이나 순서가 바뀌어도 같고, 내용이 바뀌면 달라진다.
  - 조각 id = "{자료id}:{위치}:{순번}". 위치는 p3(PDF 쪽), s5(슬라이드), l12(TXT·MD 시작 줄), 순번은 같은 위치 안에서 1부터.

조용히 버리지 않는다: 건너뛰거나 자른 것은 모두 warnings 에 경고 코드로 남긴다 (Architecture.md 11-7).
PDF 에서 뺀 머리말·꼬리말·쪽번호(pdf_repeated_lines_removed)와 글자가 깨진 쪽(pdf_pages_garbled)도 경고로 남긴다.
"""

import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from api.settings import ApiSettings
from api.uploads import ApiError, display_name, validate_pptx
from core.config import REPO_ROOT
from media.page_reader import load_read_pages
from media.pptx_parse import parse_pptx
from media.source_parse import (
    CHUNK_MAX,
    GARBLED_RATIO,
    SourceReadError,
    decode_text,
    garbled_ratio,
    markdown_sections,
    pack,
    pdf_heading_lines,
    pdf_pages,
    pdf_sections,
    pptx_sections,
    strip_repeated,
    text_sections,
)

SCHEMA_VERSION = 1
MAX_FILES = 10
MAX_TOTAL_CHARS = 50_000
PDF_MAX_PAGES = 200
SCAN_MIN_CHARS_PER_PAGE = 20  # 쪽당 평균 글자(공백 제외)가 이보다 적으면 스캔본으로 보고 건너뛴다
KINDS = {".txt": "txt", ".md": "md", ".markdown": "md", ".pdf": "pdf", ".pptx": "pptx"}
MAX_FILE_BYTES = {"txt": 2 << 20, "md": 2 << 20, "pdf": 30 << 20, "pptx": 30 << 20}
_LOC_PREFIX = {"page": "p", "slide": "s", "line": "l"}


@dataclass
class Limits:
    max_files: int = MAX_FILES
    max_total_chars: int = MAX_TOTAL_CHARS
    chunk_max_chars: int = CHUNK_MAX
    pdf_max_pages: int = PDF_MAX_PAGES

    def as_dict(self) -> dict:
        return {
            "max_files": self.max_files,
            "max_file_bytes": MAX_FILE_BYTES,
            "max_total_chars": self.max_total_chars,
            "chunk_max_chars": self.chunk_max_chars,
            "pdf_max_pages": self.pdf_max_pages,
            "scan_min_chars_per_page": SCAN_MIN_CHARS_PER_PAGE,
        }


def _warn(warnings: list, code: str, file: str, detail: str = "", source: str | None = None, chunk: str | None = None):
    w = {"code": code, "file": file, "source": source}
    if chunk is not None:
        w["chunk"] = chunk
    w["detail"] = detail
    warnings.append(w)


def _pages(nos: list[int]) -> str:
    """[1, 2, 3, 7] -> "1-3, 7" """
    runs: list[list[int]] = []
    for n in nos:
        if runs and n == runs[-1][-1] + 1:
            runs[-1].append(n)
        else:
            runs.append([n])
    return ", ".join(f"{r[0]}-{r[-1]}" if len(r) > 1 else str(r[0]) for r in runs)


def _check_path(path: Path, root: Path) -> str | None:
    """거절 사유를 돌려준다 (없으면 None). 심볼릭 링크, 일반 파일이 아닌 것, root 밖은 거절."""
    if path.is_symlink():
        return "심볼릭 링크는 읽지 않습니다"
    if not path.is_file():
        return "일반 파일이 아닙니다"
    if not path.resolve().is_relative_to(root.resolve()):
        return "허용된 폴더 밖입니다"
    return None


def _pdf_clean_sections(path: Path, clean: list[str], warnings: list, name: str, sid: str):
    """머리말·꼬리말·쪽번호를 빼고 쪽 글을 구역으로 나눈다 (글이 있는 PDF 와 AI 로 읽은 PDF 가 같이 쓴다)."""
    clean, repeated, numbered = strip_repeated(clean)
    if repeated or numbered:
        what = [", ".join(f'"{t}"' for t in repeated)] if repeated else []
        what += [f"쪽번호 {numbered}개"] if numbered else []
        _warn(warnings, "pdf_repeated_lines_removed", name, "여러 쪽에 되풀이되는 줄을 뺌: " + ", ".join(what), sid)
    return pdf_sections(clean, pdf_heading_lines(path, len(clean), set(repeated)))


def _sections(
    path: Path, kind: str, raw: bytes, limits: Limits, meta: dict, warnings: list, name: str, sid: str,
    digest: str = "", read_dir: Path | None = None,
):
    if kind in ("txt", "md"):
        text, enc = decode_text(raw)
        meta["encoding"] = enc
        if enc != "utf-8":
            _warn(warnings, "encoding_fallback", name, f"UTF-8 이 아니어서 {enc} 로 읽음", sid)
        return markdown_sections(text) if kind == "md" else text_sections(text)
    if kind == "pdf":
        if not raw.startswith(b"%PDF-"):
            raise SourceReadError("pdf_unreadable", "PDF 시그니처가 없습니다")
        pages, total = pdf_pages(path, limits.pdf_max_pages)
        meta["pages"] = total
        garbled = [no for no, p in enumerate(pages, start=1) if garbled_ratio(p) > GARBLED_RATIO]
        clean = ["" if no in garbled else p for no, p in enumerate(pages, start=1)]
        visible = sum(len("".join(p.split())) for p in clean)
        readable = len(pages) - len(garbled)  # 스캔본 판정은 깨지지 않은 쪽의 평균으로
        if not readable or visible / readable < SCAN_MIN_CHARS_PER_PAGE:
            read = load_read_pages(read_dir, digest)  # 글자 없는 PDF 를 AI 로 읽어 둔 결과가 있으면 그 글을 쪽 글로 쓴다
            if not read:
                why = f"글꼴 문제로 {len(garbled)}쪽의 글자가 깨짐" if garbled else "스캔본으로 보임"
                raise SourceReadError("pdf_no_text", f"{len(pages)}쪽에 읽을 글자 {visible}자 ({why})")
            clean = read[: limits.pdf_max_pages]
            _warn(warnings, "pdf_read_by_ai", name, f"{len(clean)}쪽을 AI가 그림에서 읽어 옮김", sid)
            if total > len(clean):
                _warn(warnings, "pdf_pages_truncated", name, f"{total}쪽 중 {len(clean)}쪽까지만 읽음", sid)
            return _pdf_clean_sections(path, clean, warnings, name, sid)
        if garbled:
            _warn(warnings, "pdf_pages_garbled", name, f"글꼴 문제로 글자가 깨진 쪽은 읽지 않음: {_pages(garbled)}", sid)
        if total > limits.pdf_max_pages:
            _warn(warnings, "pdf_pages_truncated", name, f"{total}쪽 중 {limits.pdf_max_pages}쪽까지만 읽음", sid)
        return _pdf_clean_sections(path, clean, warnings, name, sid)
    # pptx: 웹 업로드와 같은 검증 (PK 시그니처, zip 구조, 해제 총 크기, 슬라이드 수)
    s = ApiSettings()
    try:
        meta["slides"] = validate_pptx(path, max_unzipped_bytes=s.max_unzipped_mb << 20, max_slides=s.max_slides)
    except ApiError as e:
        raise SourceReadError("pptx_invalid", e.code) from None
    return pptx_sections(parse_pptx(path).data)


def _split_budget(sizes: list[int], total: int) -> list[int]:
    """파일별 글자 수 몫. 합이 total 이하면 전부 그대로. 넘으면 작은 파일부터 "남은 몫 / 남은 파일 수"와 비교해 작으면 전부 주고, 남는 몫은 큰 파일들이 똑같이 나눈다."""
    if sum(sizes) <= total:
        return list(sizes)
    out = [0] * len(sizes)
    left, remaining = total, len(sizes)
    for i in sorted(range(len(sizes)), key=lambda k: sizes[k]):
        share = left // remaining
        out[i] = min(sizes[i], share)
        left -= out[i]
        remaining -= 1
    return out


def build_sources(paths: list[Path], root: Path = REPO_ROOT, limits: Limits | None = None, read_dir: Path | None = None) -> dict:
    limits = limits or Limits()
    warnings: list[dict] = []
    sources: list[dict] = []
    seen: dict[str, str] = {}
    prepared: list[dict] = []  # 읽은 파일들 (글자 수를 나누기 전)

    if len(paths) > limits.max_files:
        dropped = [display_name(str(p)) for p in paths[limits.max_files :]]
        _warn(warnings, "too_many_files", ", ".join(dropped), f"{len(paths)}개 중 앞 {limits.max_files}개만 읽음")
        paths = paths[: limits.max_files]

    for path in paths:
        name = display_name(str(path))
        reason = _check_path(path, root)
        if reason:
            _warn(warnings, "path_rejected", name, reason)
            continue
        kind = KINDS.get(path.suffix.lower())
        if kind is None:
            _warn(warnings, "unsupported_kind", name, f"지원하지 않는 확장자 {path.suffix or '(없음)'}")
            continue
        size = path.stat().st_size
        if size > MAX_FILE_BYTES[kind]:
            _warn(warnings, "file_too_large", name, f"{size}바이트 > 상한 {MAX_FILE_BYTES[kind]}바이트")
            continue
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        sid = "s" + digest[:8]
        if sid in seen:
            _warn(warnings, "duplicate_source", name, f"{seen[sid]} 와 내용이 같음", sid)
            continue
        seen[sid] = name

        meta: dict = {}
        try:
            sections = _sections(path, kind, raw, limits, meta, warnings, name, sid, digest, read_dir)
        except SourceReadError as e:
            _warn(warnings, e.code, name, e.detail, sid)
            continue
        pieces = pack(sections, limits.chunk_max_chars)
        if not pieces:
            _warn(warnings, "empty_source", name, "읽을 글이 없음", sid)
            continue

        prepared.append({"name": name, "sid": sid, "kind": kind, "digest": digest, "meta": meta, "pieces": pieces})

    # 합계가 상한을 넘으면 파일마다 몫을 나눈다 (앞 파일이 다 차지하고 뒤 파일이 통째로 빠지지 않게): 작은 파일은 전부 쓰고, 남는 몫은 큰 파일들이 똑같이 나눠 가진다
    budgets = _split_budget([sum(len(pc.text) for pc in e["pieces"]) for e in prepared], limits.max_total_chars)
    total = 0
    for e, budget in zip(prepared, budgets, strict=True):
        name, sid = e["name"], e["sid"]
        chunks: list[dict] = []
        counter: dict[str, int] = {}
        used = 0
        cut_from = None
        for i, pc in enumerate(e["pieces"]):
            n = len(pc.text)
            if chunks and used + n > budget:  # 파일마다 첫 조각은 늘 넣는다 (일부라도 들어가게)
                cut_from = i
                break
            (key, val), = pc.loc.items()
            loc_key = f"{_LOC_PREFIX[key]}{val}"
            counter[loc_key] = counter.get(loc_key, 0) + 1
            cid = f"{sid}:{loc_key}:{counter[loc_key]}"
            used += n
            chunks.append({"id": cid, "loc": pc.loc, "heading": pc.heading, "origin": pc.origin, "text": pc.text, "char_count": n})
        if cut_from is not None:
            rest = sum(len(p.text) for p in e["pieces"][cut_from:])
            _warn(
                warnings, "total_chars_truncated", name,
                f"전체 글자 상한 {limits.max_total_chars}자를 파일마다 나눔: 이 파일은 앞 {used}자만 넣고 {len(e['pieces']) - cut_from}조각 {rest}자를 넣지 않음",
                sid, chunks[-1]["id"],
            )  # fmt: skip
        total += used
        src = {"id": sid, "file": name, "kind": e["kind"], "sha256": e["digest"], **e["meta"]}
        src["truncated"] = cut_from is not None
        src["char_count"] = used
        src["chunks"] = chunks
        sources.append(src)

    return {
        "version": SCHEMA_VERSION,
        "limits": limits.as_dict(),
        "total_chars": total,
        "sources": sources,
        "warnings": warnings,
    }


def write_sources(paths: list[Path], out_dir: Path, root: Path = REPO_ROOT, limits: Limits | None = None) -> Path:
    data = build_sources(paths, root, limits, read_dir=out_dir / "read")  # AI 로 읽은 결과(<out>/read/<sha>.json)가 있으면 쓴다
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "sources.json"
    out_file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out_file


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline.sources", description="참고 자료(TXT, MD, PDF, PPTX) -> sources.json")
    ap.add_argument("files", type=Path, nargs="+")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--root", type=Path, default=REPO_ROOT, help="이 폴더 밖의 파일은 읽지 않는다 (기본: 저장소 루트)")
    args = ap.parse_args(argv)
    out_file = write_sources(args.files, args.out, args.root)
    data = json.loads(out_file.read_text(encoding="utf-8"))
    for s in data["sources"]:
        print(f"{s['id']} {s['file']} ({s['kind']}): {len(s['chunks'])} chunks, {s['char_count']} chars")
    for w in data["warnings"]:
        print(f"warning {w['code']}: {w['file']} {w['detail']}")
    print(f"wrote {out_file} ({len(data['sources'])} sources, {data['total_chars']} chars)")
    return 0 if data["sources"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

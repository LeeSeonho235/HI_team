"""목차 사람 확인: outline.json <-> outline.md

python -m pipeline.outline_md apply <outline.md> [--sources sources.json] [--out <dir>] [--approve --by 이름]

사람은 outline.md 를 고치고, 기준 데이터는 outline.json 이다. apply 는 고친 outline.md 를 읽어 검증(경고만, 재요청 없음)하고
outline.json 과 정리된 outline.md 를 다시 쓴다. 형식이 틀리면 "outline.md:12: ..."처럼 줄 번호를 알려 주고 아무것도 쓰지 않는다.

승인: --approve 를 붙이면 review.status="approved" 와 내용 해시(content_sha256)를 남긴다. 없는 조각 id 가 있으면 승인하지 않는다.
다음 단계는 load_approved_outline() 으로만 읽는다 (승인 안 됨, 승인 뒤 내용이 바뀜, sources.json 이 바뀜 → 거절).
--approve 없이 apply 하면 다시 draft 가 된다.

outline.md 형식 (보기용 줄: '>' 로 시작하는 줄, <!-- --> 한 줄 주석, '근거'·'확인' 줄):
  # 강의 제목
  - 주제: … / - 대상: … / - 분량: 5분
  ## 학습 목표
  - 목표 문장
  ## 1. 섹션 제목
  - 핵심 내용 한 문장 [조각id, 조각id]      (자료 없이 쓴 내용은 [출처 없음(AI 지식)])
"""

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationError

from pipeline.outline import (
    NO_SOURCE_LABEL,
    OutlineInputError,
    OutlineOut,
    PointOut,
    SectionOut,
    Sources,
    assemble,
    budget,
    content_sha256,
    heading_dropped_violations,
    key_words,
    load_sources,
    loc_label,
    squash,
    squash_markdown,
    validate_outline,
    write_outline,
)

META_KEYS = {"주제": "topic", "대상": "audience", "분량": "minutes"}
VIEW_ONLY_KEYS = ("근거", "확인")
OBJECTIVES_HEADING = "학습 목표"
EXCERPT_CHARS = 60

_COMMENT = re.compile(r"^<!--.*-->$")
_POINT = re.compile(r"^- (.*?)\s*\[([^\[\]]*)\]$")
_SECTION = re.compile(r"^##\s+(\d+\.\s*)?(.+)$")  # (번호, 제목). 학습 목표는 번호 없이 쓰고(render_md) 섹션은 늘 번호가 있다
_MINUTES = re.compile(r"^(\d+)\s*분?$")
_SHA = re.compile(r"sha256 ([0-9a-f]{12})")


class OutlineNotApproved(RuntimeError):
    """확인(승인)되지 않았거나 승인 뒤 바뀐 목차."""


# ---------------------------------------------------------------- 쓰기


def _excerpt(point_text: str, chunk_text: str) -> str:
    flat = " ".join(squash_markdown(chunk_text).split())
    strong, weak = key_words(point_text)
    start = 0
    for w in sorted(strong + weak, key=len, reverse=True):  # 긴 낱말이 위치를 더 잘 짚는다
        m = re.search(r"\s*".join(map(re.escape, squash(w))), flat, re.IGNORECASE)
        if m:
            start = max(0, m.start() - 15)
            break
    body = flat[start : start + EXCERPT_CHARS]
    return ("…" if start else "") + body + ("…" if start + EXCERPT_CHARS < len(flat) else "")


def render_md(outline: dict, sources: Sources) -> str:
    warns: dict[str, list[dict]] = {}
    for w in outline["warnings"]:
        warns.setdefault(w["where"], []).append(w)

    def warn_lines(where: str, indent: str) -> list[str]:
        return [f"{indent}> ⚠ {w['code']}: {w['detail']}" for w in warns.get(where, [])]

    ref = outline.get("sources_ref")
    basis = f"참고 자료 {ref['file']} (sha256 {ref['sha256'][:12]})" if ref else NO_SOURCE_LABEL
    review = outline["review"]
    status = f"완료 ({review['by']})" if review["status"] == "approved" else "미완료"
    lines = [
        f"# {outline['title']}",
        "",
        f"- 주제: {outline['topic']}",
        f"- 대상: {outline['audience']}",
        f"- 분량: {outline['minutes']}분",
        f"- 근거: {basis}",
        f"- 확인: {status}",
        "",
        "<!-- 고치는 법: 제목(#), 주제·대상·분량 줄, 학습 목표, 섹션(## 번호. 제목), 핵심 내용('- 한 문장 [조각id, …]')을 고칩니다. -->",
        "<!-- '>'로 시작하는 줄(출처 발췌, ⚠ 경고)과 근거·확인 줄은 보기용이라 되돌릴 때 무시합니다. 번호는 다시 매깁니다. -->",
        "<!-- 고친 뒤: python -m pipeline.outline_md apply outline.md --sources <sources.json> [--approve --by 이름] -->",
    ]
    budget_info = outline["budget"]
    lines.append(f"<!-- 분량 기준: 핵심 내용 {budget_info['points']}개(허용 {budget_info['points_range'][0]}~"
                 f"{budget_info['points_range'][1]}), 섹션 {budget_info['sections']}개, 섹션마다 "
                 f"{budget_info['per_section'][0]}~{budget_info['per_section'][1]}개, 핵심 내용 한 문장 "
                 f"{budget_info['point_max_chars']}자 이하 -->")  # fmt: skip
    if warns.get("outline"):
        lines += ["", *warn_lines("outline", "")]
    lines += ["", f"## {OBJECTIVES_HEADING}", ""]
    lines += [f"- {o}" for o in outline["objectives"]]
    for si, sec in enumerate(outline["sections"], start=1):
        lines += ["", f"## {si}. {sec['title']}"]
        sw = warn_lines(sec["id"], "")
        if sw:
            lines += ["", *sw]
        lines.append("")
        for p in sec["points"]:
            tag = ", ".join(p["sources"]) if p["sources"] else NO_SOURCE_LABEL
            lines.append(f"- {p['text']} [{tag}]")
            for cid in p["sources"]:
                c = sources.chunks.get(cid)
                if c is None:
                    continue
                head = f" · {c.heading.split(' > ')[-1]}" if c.heading else ""
                lines.append(f'  > {loc_label(c)}{head}: "{_excerpt(p["text"], c.text)}"')
            lines += warn_lines(p["id"], "  ")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- 읽기


@dataclass
class ParsedMd:
    title: str | None = None
    meta: dict = field(default_factory=dict)
    meta_lines: dict = field(default_factory=dict)  # 키 -> 줄 번호
    basis_sha: str | None = None
    objectives: list[str] = field(default_factory=list)
    sections: list[dict] = field(default_factory=list)  # {"title", "line", "points": [{"text", "sources", "line"}]}


def parse_md(text: str) -> tuple[ParsedMd, list[tuple[int, str]]]:
    """(내용, [(줄 번호, 오류)]). 오류가 있으면 쓰지 않는다."""
    md = ParsedMd()
    errors: list[tuple[int, str]] = []
    mode = "meta"  # meta -> objectives | section
    for no, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped or stripped.startswith(">") or _COMMENT.match(stripped):
            continue
        if line[0].isspace():
            errors.append((no, "들여쓴 줄은 '>'로 시작하는 보기용 줄만 쓸 수 있습니다"))
            continue
        if line.startswith("# "):
            if md.title is not None:
                errors.append((no, "강의 제목(# )은 한 번만 씁니다. 섹션은 '## 번호. 제목'"))
            elif md.objectives or md.sections or md.meta:
                errors.append((no, "강의 제목(# )은 맨 앞에 와야 합니다"))
            md.title = line[2:].strip()
            if not md.title:
                errors.append((no, "강의 제목이 비었습니다"))
            continue
        if md.title is None:
            errors.append((no, "첫 줄은 '# 강의 제목' 이어야 합니다"))
            md.title = ""
        if line.startswith("##"):
            m = _SECTION.match(line)
            if not m:
                errors.append((no, "섹션 제목 형식이 아닙니다: '## 번호. 제목'"))
                continue
            name = m.group(2).strip()
            # 번호 없는 "## 학습 목표"만 학습 목표 칸이다. "## 1. 학습 목표"는 문서 제목이 "학습 목표"인 섹션 (예전에는 학습 목표로 읽혀 섹션이 사라졌다, 2026-11-26)
            if name == OBJECTIVES_HEADING and not m.group(1) and not md.sections:
                mode = "objectives"
            else:
                mode = "section"
                md.sections.append({"title": name, "line": no, "points": []})
            continue
        if not line.startswith("- "):
            errors.append((no, "'- '로 시작하는 목록 줄, '# '·'## ' 제목, '>' 보기용 줄만 쓸 수 있습니다"))
            continue
        if mode == "meta":
            key, sep, val = line[2:].partition(":")
            key, val = key.strip(), val.strip()
            if not sep or (key not in META_KEYS and key not in VIEW_ONLY_KEYS):
                errors.append((no, f"머리 줄은 '- 키: 값' 형식이고 키는 {', '.join([*META_KEYS, *VIEW_ONLY_KEYS])} 중 하나입니다"))
            elif key in META_KEYS:
                md.meta[META_KEYS[key]] = val
                md.meta_lines[META_KEYS[key]] = no
            elif key == "근거":
                m = _SHA.search(val)
                md.basis_sha = m.group(1) if m else None
        elif mode == "objectives":
            obj = line[2:].strip()
            if obj:
                md.objectives.append(obj)
            else:
                errors.append((no, "학습 목표가 비었습니다"))
        else:
            m = _POINT.match(line)
            if not m:
                errors.append((no, f"핵심 내용은 '- 한 문장 [조각id, …]' 형식입니다 (출처가 없으면 [{NO_SOURCE_LABEL}])"))
                continue
            text_, tag = m.group(1).strip(), m.group(2).strip()
            if not text_:
                errors.append((no, "핵심 내용 문장이 비었습니다"))
                continue
            ids = [] if tag in (NO_SOURCE_LABEL, "출처 없음") else [i for i in re.split(r"[,\s]+", tag) if i]
            if not ids and tag not in (NO_SOURCE_LABEL, "출처 없음"):
                errors.append((no, f"대괄호 안에 조각 id 또는 '{NO_SOURCE_LABEL}'를 씁니다"))
                continue
            md.sections[-1]["points"].append({"text": text_, "sources": ids, "line": no})
    if md.title is None:
        errors.append((1, "첫 줄은 '# 강의 제목' 이어야 합니다"))
    for key, label in (("topic", "주제"), ("minutes", "분량")):
        if key not in md.meta:
            errors.append((1, f"'- {label}: …' 줄이 없습니다"))
    if not md.objectives:
        errors.append((1, f"'## {OBJECTIVES_HEADING}' 아래 목표가 하나도 없습니다"))
    if not md.sections:
        errors.append((1, "섹션('## 1. 제목')이 하나도 없습니다"))
    for sec in md.sections:
        if not sec["points"]:
            errors.append((sec["line"], "이 섹션에 핵심 내용이 없습니다"))
    return md, sorted(errors)


# ---------------------------------------------------------------- apply / 승인


class ApplyError(ValueError):
    def __init__(self, messages: list[str]) -> None:
        super().__init__("\n".join(messages))
        self.messages = messages


def apply_md(
    md_path: Path,
    *,
    sources_path: Path | None = None,
    out_dir: Path | None = None,
    approve: bool = False,
    by: str | None = None,
) -> dict:
    md_path = Path(md_path)
    out_dir = Path(out_dir) if out_dir else md_path.parent
    name = md_path.name
    try:
        text = md_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise ApplyError([f"{name}: 읽을 수 없습니다 ({type(e).__name__})"]) from None
    md, errors = parse_md(text)
    msgs = [f"{name}:{no}: {msg}" for no, msg in errors]

    b = None
    if "minutes" in md.meta:
        m = _MINUTES.match(md.meta["minutes"])
        try:
            b = budget(int(m.group(1))) if m else None
            if b is None:
                msgs.append(f"{name}:{md.meta_lines['minutes']}: 분량은 '5분'처럼 정수 분으로 씁니다")
        except OutlineInputError as e:
            msgs.append(f"{name}:{md.meta_lines['minutes']}: {e}")
    if md.basis_sha and sources_path is None:
        msgs.append(f"{name}: 참고 자료로 만든 목차입니다. --sources 로 같은 sources.json 을 주세요")
    if approve and not (by or "").strip():
        msgs.append("--approve 에는 --by 이름이 필요합니다")
    if msgs:
        raise ApplyError(msgs)

    try:
        sources = load_sources(sources_path)
    except OutlineInputError as e:
        raise ApplyError([str(e)]) from None
    if md.basis_sha and sources.sha256[:12] != md.basis_sha:
        raise ApplyError([f"{name}: sources.json 이 목차를 만들 때와 다릅니다 (sha256 {md.basis_sha} ≠ {sources.sha256[:12]})"])

    try:
        out = OutlineOut(
            title=md.title,
            audience=md.meta.get("audience", ""),
            objectives=md.objectives,
            sections=[SectionOut(title=s["title"], points=[PointOut(text=p["text"], sources=p["sources"]) for p in s["points"]])
                      for s in md.sections],
        )  # fmt: skip
    except ValidationError:
        raise ApplyError([f"{name}: 제목·학습 목표·섹션·핵심 내용 중 빈 것이 있습니다"]) from None

    violations = validate_outline(out, b, sources)
    unknown = [v for v in violations if v.kind == "unknown_source_id"]
    if approve and unknown:
        raise ApplyError([f"{name}: 승인하지 않았습니다. 자료에 없는 조각 id: "
                          + "; ".join(f"{v.where} {', '.join(v.detail['ids'])}" for v in unknown)])  # fmt: skip

    llm_info = None
    previous = None
    prev = out_dir / "outline.json"
    if prev.exists():
        try:
            previous = json.loads(prev.read_text(encoding="utf-8"))
            llm_info = previous.get("llm")
        except ValueError:
            llm_info = None
    # 웹의 제목 순서 mock 이 남긴 빠진 제목 기록만 이어받는다 (기록이 없는 명령줄·LLM 목차는 예전과 같다)
    dropped_vs, dropped = heading_dropped_violations(previous if isinstance(previous, dict) else None, out)
    outline = assemble(out, topic=md.meta["topic"], audience=md.meta.get("audience"), b=b, sources=sources,
                       warnings=violations + dropped_vs, llm_info=llm_info, headings_dropped=dropped)  # fmt: skip
    if approve:
        outline["review"] = {"status": "approved", "content_sha256": content_sha256(outline), "by": by.strip()}
    write_outline(outline, out_dir, sources)
    return outline


def load_approved_outline(path: Path, sources_path: Path | None = None) -> dict:
    """다음 단계 입구: 확인 완료이고 승인 뒤 바뀌지 않은 목차만 돌려준다."""
    try:
        outline = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise OutlineNotApproved(f"outline.json 을 읽을 수 없습니다: {type(e).__name__}") from None
    review = outline.get("review") or {}
    if review.get("status") != "approved":
        raise OutlineNotApproved("확인되지 않은 목차입니다 (pipeline.outline_md apply --approve)")
    if review.get("content_sha256") != content_sha256(outline):
        raise OutlineNotApproved("승인 뒤 목차 내용이 바뀌었습니다. outline.md 를 apply --approve 로 다시 승인하세요")
    ref = outline.get("sources_ref")
    if ref and sources_path is not None:
        sha = load_sources(sources_path).sha256
        if sha != ref["sha256"]:
            raise OutlineNotApproved("sources.json 이 승인한 목차의 자료와 다릅니다")
    return outline


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline.outline_md", description="사람이 고친 outline.md -> outline.json (+ 승인)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("apply", help="outline.md 를 읽어 outline.json 으로 되돌림")
    a.add_argument("md", type=Path)
    a.add_argument("--sources", type=Path, help="목차를 만들 때 쓴 sources.json")
    a.add_argument("--out", type=Path, help="쓸 폴더 (기본: outline.md 가 있는 폴더)")
    a.add_argument("--approve", action="store_true", help="확인 완료로 표시 (다음 단계는 승인된 목차만 받음)")
    a.add_argument("--by", help="확인한 사람 (--approve 에 필요)")
    args = ap.parse_args(argv)
    try:
        outline = apply_md(args.md, sources_path=args.sources, out_dir=args.out, approve=args.approve, by=args.by)
    except ApplyError as e:
        for m in e.messages:
            print(f"error: {m}", file=sys.stderr)
        return 1
    out_dir = args.out or args.md.parent
    for w in outline["warnings"]:
        print(f"⚠ {w['where']} {w['code']}: {w['detail']}")
    state = f"확인 완료 ({outline['review']['by']})" if outline["review"]["status"] == "approved" else "미확인(draft)"
    print(f"wrote {out_dir / 'outline.json'}, {out_dir / 'outline.md'}: {state}, 경고 {len(outline['warnings'])}개")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

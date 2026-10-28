"""회귀 세트: python -m pipeline.regress <덱 폴더> --baseline <기준.json> [--update] [--style classic|explainer] [--table 표.md]

폴더 안 모든 .pptx 를 deck_to_video --dry-run(mock, 외부 호출 0회, 대본·음성·렌더 없음)으로 돌려 씬 수, 템플릿 분포,
건너뛴 슬라이드 수와 이유를 기준 파일과 비교한다. 기준 파일에는 덱 파일 이름, sha256, 숫자만 넣는다 (본문, 경로 없음).
비교는 기준 파일을 고치지 않는다. 기준은 --update 로만 새로 쓴다. 종료 코드: 같으면 0, 다르면 1, 사용법 오류·기준 파일 없음은 2.
덱마다 새 빈 작업 폴더를 쓰고 끝나면 지운다 (같은 --out 을 다시 쓰면 단계를 재사용해 코드 변경을 놓친다).
"""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

from pipeline.deck_to_video import STAGE_DIRS, DeckSettings, run_deck_to_video, summarize_scenes
from pipeline.slides_to_scenes import STYLES

BASELINE_VERSION = 1
NUMBER_FIELDS = (("slides", "슬라이드 수"), ("scenes", "씬 수"), ("skipped_slides", "건너뛴 슬라이드 수"))
COUNT_FIELDS = (("templates", "템플릿"), ("skipped_reasons", "건너뜀"))


class RegressError(RuntimeError):
    """사용법 오류 (종료 코드 2)."""


def measure_deck(pptx: Path, work_root: Path, style: str) -> dict:
    """덱 하나를 --dry-run 으로 돌려 숫자만 돌려준다. 실패하면 {"error": 짧은 코드}."""
    with tempfile.TemporaryDirectory(dir=work_root, prefix="regress_") as tmp:
        out = Path(tmp) / "out"
        try:
            run_deck_to_video(pptx, out, dry_run=True, llm_mode="mock", tts_mode="mock", style=style,
                              settings=DeckSettings(_env_file=None), say=lambda _m: None)  # fmt: skip
            scenes_dir = out / STAGE_DIRS["scenes"]
            plan = json.loads((scenes_dir / "plan.json").read_text(encoding="utf-8"))
            scenes = json.loads((scenes_dir / "scenes_input.json").read_text(encoding="utf-8"))["scenes"]
            sha = json.loads((out / "status.json").read_text(encoding="utf-8"))["input_sha256"]
        except Exception as e:  # noqa: BLE001  (덱 하나가 실패해도 나머지는 돈다. 메시지는 남기지 않고 코드만)
            return {"error": getattr(e, "code", None) or type(e).__name__}
    s = summarize_scenes(plan, scenes)
    return {"sha256": sha, "slides": s["slide_count"], "scenes": s["scene_count"], "templates": s["templates"],
            "skipped_slides": s["skipped_slides"], "skipped_reasons": s["skipped_reasons"]}  # fmt: skip


def measure_all(decks_dir: Path, work_root: Path, style: str, say=print) -> dict:  # noqa: ANN001
    decks = sorted(p for p in Path(decks_dir).glob("*.pptx") if p.is_file())
    if not decks:
        raise RegressError("덱 폴더에 .pptx 가 없습니다")
    work_root.mkdir(parents=True, exist_ok=True)
    out = {}
    try:
        for p in decks:
            out[p.name] = rec = measure_deck(p, work_root, style)
            say(f"  {p.name}: " + (f"오류 {rec['error']}" if "error" in rec else f"씬 {rec['scenes']}개, 건너뜀 {rec['skipped_slides']}장"))
    finally:
        try:
            work_root.rmdir()  # 비었을 때만 지운다 (덱마다 임시 폴더는 이미 지웠다)
        except OSError:
            pass
    return {"version": BASELINE_VERSION, "style": style, "decks": out}


def compare(base: dict, now: dict) -> list[tuple[str, str, str, str]]:
    """(덱, 항목, 기준, 지금) 목록. 비어 있으면 같다."""
    rows: list[tuple[str, str, str, str]] = []
    b_decks, n_decks = base["decks"], now["decks"]
    for name in sorted(set(b_decks) | set(n_decks)):
        b, n = b_decks.get(name), n_decks.get(name)
        if b is None:
            rows.append((name, "새 덱", "–", "있음"))
            continue
        if n is None:
            rows.append((name, "없어진 덱", "있음", "–"))
            continue
        if "error" in b or "error" in n:
            if b.get("error") != n.get("error"):
                rows.append((name, "실행 오류", b.get("error", "없음"), n.get("error", "없음")))
            continue
        if b["sha256"] != n["sha256"]:
            rows.append((name, "파일 해시", "바뀜", "덱 파일이 바뀌어 차이가 코드 때문이 아닐 수 있음"))
        for key, label in NUMBER_FIELDS:
            if b[key] != n[key]:
                rows.append((name, label, str(b[key]), str(n[key])))
        for key, label in COUNT_FIELDS:
            for k in sorted(set(b[key]) | set(n[key])):
                if b[key].get(k, 0) != n[key].get(k, 0):
                    rows.append((name, f"{label} {k}", str(b[key].get(k, 0)), str(n[key].get(k, 0))))
    return rows


def format_table(rows: list[tuple[str, str, str, str]], base: dict, now: dict) -> list[str]:
    total = len(set(base["decks"]) | set(now["decks"]))
    if not rows:
        return [f"달라진 점 없음 (덱 {total}개, 스타일 {now['style']})"]
    lines = ["| 덱 | 항목 | 기준 | 지금 |", "|---|---|---|---|"]
    lines += [f"| {d} | {item} | {b} | {n} |" for d, item, b, n in rows]
    lines += ["", f"달라진 덱 {len({r[0] for r in rows})}개 / 전체 {total}개. 기준을 바꾸려면 --update"]
    return lines


def _write_json_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def load_baseline(path: Path, style: str) -> dict:
    if not path.is_file():
        raise RegressError("기준 파일이 없습니다. 먼저 --update 로 만드세요")
    try:
        base = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise RegressError("기준 파일을 읽을 수 없습니다") from None
    if base.get("version") != BASELINE_VERSION or not isinstance(base.get("decks"), dict):
        raise RegressError(f"기준 파일 형식이 다릅니다 (version {BASELINE_VERSION} 필요)")
    if base.get("style") != style:
        raise RegressError(f"기준 파일의 스타일({base.get('style')})이 --style({style})과 다릅니다")
    return base


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline.regress", description="폴더 안 PPTX 모두 --dry-run 으로 돌려 기준 파일과 비교 (mock, 외부 호출 0회)")
    ap.add_argument("decks", type=Path, help=".pptx 가 들어 있는 폴더")
    ap.add_argument("--baseline", type=Path, required=True, help="기준 파일 (숫자만, 예: tmp/regress/baseline.json)")
    ap.add_argument("--update", action="store_true", help="비교하지 않고 기준 파일을 지금 결과로 새로 쓴다")
    ap.add_argument("--style", choices=STYLES, default="classic")
    ap.add_argument("--table", type=Path, help="비교 표를 Markdown 파일로도 저장")
    ap.add_argument("--work", type=Path, help="덱마다 임시 작업 폴더를 만들 곳 (기본: 기준 파일 옆 work/, 끝나면 지움)")
    args = ap.parse_args(argv)
    work = args.work or args.baseline.parent / "work"
    try:
        if not args.decks.is_dir():
            raise RegressError("덱 폴더가 없습니다")
        base = None if args.update else load_baseline(args.baseline, args.style)
        print(f"덱 폴더의 .pptx 를 --dry-run 으로 실행 (스타일 {args.style}, mock)")
        now = measure_all(args.decks, work, args.style)
    except RegressError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if base is None:
        _write_json_atomic(args.baseline, now)
        print(f"기준 파일을 썼습니다: {args.baseline} (덱 {len(now['decks'])}개)")
        return 0
    rows = compare(base, now)
    lines = format_table(rows, base, now)
    print("\n".join(lines))
    if args.table:
        args.table.parent.mkdir(parents=True, exist_ok=True)
        args.table.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 1 if rows else 0


if __name__ == "__main__":
    raise SystemExit(main())

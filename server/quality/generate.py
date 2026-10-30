"""API 없이 대본 생성: script_gen 을 그대로 돌리되 LLM 만 Claude Code CLI 로 바꾼다. 끝나면 eval 을 자동으로 돌린다.

입력은 PPTX 또는 script_gen 입력(scenes_input.json). PPTX 면 deck_to_video --dry-run 을 먼저 돌려(외부 호출 0회)
<out>/deck/ 에 씬 목록을 만든다:
  .venv/bin/python -m quality.generate "../발표.pptx" --out ../tmp/x_gen                      # 기본: haiku, effort low, 파이프라인 분량
  .venv/bin/python -m quality.generate ../tmp/x/2_scenes/scenes_input.json --out ../tmp/x_gen --minutes 5

분량: 기본(--minutes 0)은 파이프라인이 정한 씬별 목표를 그대로 쓴다. 비교도 이 조건으로 한다.
  --minutes N 을 주면 씬별 target_chars 를 비율 그대로 늘리거나 줄여 전체가 N분이 되게 한다 (시험용).

씬마다 script_gen 을 따로 돌린다. 한 씬이 실패해도 멈추지 않고 그 씬의 마지막 응답을 남겨 평가한다 (scenes.json 의 "failed": true).
분량·문장 50자 위반으로 자주 멈추면 --allow-length-warning (경고로 통과, 파이프라인과 같은 옵션).

출력 <out>/: scenes_input.json (분량을 맞춘 입력), scenes.json, result.json (script_gen 과 같은 형식), errors.json (실패 씬)
  + generate_meta.json (시간·호출 기록) + eval.md, eval.json, scripts.txt (슬라이드별 대본)
"""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from pipeline.deck_to_video import DeckError, run_deck_to_video
from pipeline.script_gen import (
    DEFAULT_MAX_SCENES,
    DEFAULT_TARGET_CHARS,
    ScriptGenError,
    ScriptInputError,
    ScriptLimitError,
    neighbor_context,
    run_script_gen,
    validate_slides,
)
from providers.llm.claude import LLMError
from quality.claude_code import DEFAULT_EFFORT, DEFAULT_MODEL, EFFORTS, MODELS, ClaudeCodeLLM

META_NAME = "generate_meta.json"
# 대본 전체 목표 길이(분). 0 이면 파이프라인 씬별 목표 그대로 (기본). 예전 기본 10분은 중간보고 발표 시간에 맞춘 시험값이었고
# 실제 대본 목표가 아니다 (분량을 원문의 약 2.5배로 늘려 지어낸 내용이 늘었다)
DEFAULT_MINUTES = 0
SECONDS_PER_CHAR = 0.135  # 실제 음성 실측 (Handoff ⑥, 씬 3개 84초). 분량 환산과 eval 의 예상 음성 길이가 같이 쓴다
_RAW_HEAD = re.compile(r"^=== 씬 \d+ 시도 \d+ .*===$", re.MULTILINE)  # script_gen debug_raw.txt 의 시도 머리줄


def scale_to_minutes(data: dict, minutes: float) -> dict:
    """씬별 target_chars 를 비율 그대로 바꿔 합계가 minutes 분 분량(글자당 SECONDS_PER_CHAR초)이 되게 한다."""
    targets = [int(sc.get("target_chars", DEFAULT_TARGET_CHARS)) for sc in data["scenes"]]
    factor = minutes * 60 / SECONDS_PER_CHAR / sum(targets)
    return {**data, "scenes": [{**sc, "target_chars": max(1, round(t * factor))} for sc, t in zip(data["scenes"], targets, strict=True)]}


def prepare_input(input_path: Path, out_dir: Path, minutes: float | None, say=print) -> tuple[Path, Path]:
    """(script_gen 에 줄 입력, 원래 씬 목록). PPTX 면 dry-run 으로 씬 목록을 만든다.
    입력은 늘 <out>/scenes_input.json 으로 옮기고(minutes 가 있으면 분량을 맞춰), 그림 폴더도 옆에 복사한다."""
    source = input_path
    if input_path.suffix.lower() == ".pptx":
        run_deck_to_video(input_path, out_dir / "deck", dry_run=True, say=say)
        source = out_dir / "deck" / "2_scenes" / "scenes_input.json"
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ScriptInputError(f"입력 파일을 읽을 수 없습니다: {type(e).__name__}") from None
    if minutes:
        data = scale_to_minutes(data, minutes)
    (out_dir / "scenes_input.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if (source.parent / "media").is_dir() and source.parent.resolve() != out_dir.resolve():  # 그림 경로는 입력 폴더 기준 상대경로다
        shutil.copytree(source.parent / "media", out_dir / "media", dirs_exist_ok=True)
    return out_dir / "scenes_input.json", source


def _last_raw(path: Path) -> str:
    """debug_raw.txt 의 마지막 시도 대본 (없으면 빈 문자열)"""
    if not path.exists():
        return ""
    blocks = _RAW_HEAD.split(path.read_text(encoding="utf-8"))
    last = blocks[-1].strip() if len(blocks) > 1 else ""
    return "" if last.startswith("(JSON 형식이 아니어서") else last


def _generate_each(input_path: Path, out_dir: Path, llm: ClaudeCodeLLM, *, allow_length_warning: bool, say) -> tuple[list[dict], list[dict]]:
    """씬마다 script_gen 을 따로 돌린다. 앞뒤 장면 제목(context)은 전체 순서로 채워 넣으므로 결과는 한 번에 돌린 것과 같다.
    script_gen 은 한 씬이 실패하면 전체를 버리지만, 평가는 나머지 씬도 봐야 하므로 실패한 씬은 마지막 응답을 남기고 계속한다.
    <out>/scenes.json, result.json, errors.json(실패가 있을 때)을 쓰고 (호출 기록, 오류 목록)을 돌려준다."""
    data = json.loads(input_path.read_text(encoding="utf-8"))
    one, work = out_dir / "_scene_input.json", out_dir / "_scene"
    out_scenes, stats, errors, calls = [], [], [], []
    checked = validate_slides(data)
    for i, sc in enumerate(data["scenes"]):
        say(f"씬 {i + 1}/{len(data['scenes'])} 생성 ...")
        one_sc = sc if "context" in sc else {**sc, "context": neighbor_context(checked, i)}  # 씬 하나만 넘기면 앞뒤를 잃는다
        one.write_text(json.dumps({**data, "scenes": [one_sc]}, ensure_ascii=False), encoding="utf-8")
        shutil.rmtree(work, ignore_errors=True)
        n0 = len(llm.records())

        def relay(msg: str, i=i) -> None:  # script_gen 안내 중 시도별 위반과 경고만, 씬 번호를 전체 기준으로
            if "시도" in msg or "⚠" in msg:
                say(msg.replace("씬 0", f"씬 {i}"))

        try:
            res = run_script_gen(one, work, llm=llm, model_label=f"claude-code:{llm.model_id}", max_scenes=None,
                                 say=relay, debug_save_raw=True, allow_length_warning=allow_length_warning)  # fmt: skip
            out_scenes.append(json.loads((work / "scenes.json").read_text(encoding="utf-8"))["scenes"][0])
            stats.append({**res["scenes"][0], "scene_index": i})
        except (ScriptGenError, LLMError) as e:
            n = len(llm.records()) - n0
            err_path = work / "errors.json"
            err = json.loads(err_path.read_text(encoding="utf-8"))["errors"][0] if err_path.exists() else {"error": type(e).__name__, "violations": [], "attempts": n}
            errors.append({**err, "scene_index": i})
            say(f"  씬 {i} 실패: {err['error'] or ', '.join(v['kind'] for v in err['violations'])} (마지막 응답으로 평가)")
            keep = {k: sc[k] for k in ("section", "title", "bullets", "template", "image", "label", "theme") if k in sc}
            out_scenes.append({**keep, "script": _last_raw(work / "debug_raw.txt"), "failed": True})
            stats.append({"scene_index": i, "role": sc.get("role"), "target_chars": sc.get("target_chars"), "llm_calls": n, "failed": True})
        calls += [{**c, "scene_index": i, "attempt": k} for k, c in enumerate(llm.records()[n0:], start=1)]
    shutil.rmtree(work, ignore_errors=True)
    one.unlink(missing_ok=True)
    (out_dir / "scenes.json").write_text(json.dumps({"scenes": out_scenes}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    warned = [s["scene_index"] for s in stats if s.get("length_warnings")]
    result = {"model": f"claude-code:{llm.model_id}", "scene_count": len(stats), "scenes": stats,
              **({"allow_length_warning": True, "length_warning_scenes": warned} if allow_length_warning else {})}  # fmt: skip
    (out_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if errors:
        (out_dir / "errors.json").write_text(json.dumps({"errors": errors}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return calls, errors


def run_generate(
    input_path: Path,
    out_dir: Path,
    *,
    llm: ClaudeCodeLLM,
    max_scenes: int | None = DEFAULT_MAX_SCENES,
    allow_length_warning: bool = False,
    minutes: float | None = None,
    cli_version: str | None = None,
    say=print,
) -> dict:
    """씬별 대본 생성 + generate_meta.json 기록. 실패한 씬이 있어도 끝까지 돌고 메타를 남긴다 (실패도 평가 대상)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in ("scenes.json", "result.json", "errors.json", "debug_raw.txt", META_NAME, "eval.md", "eval.json", "scripts.txt"):  # 이전 실행과 섞이지 않게
        (out_dir / name).unlink(missing_ok=True)
    input_path, source_path = prepare_input(input_path, out_dir, minutes, say=say)
    n_scenes = len(validate_slides(json.loads(input_path.read_text(encoding="utf-8"))))
    if max_scenes is not None and n_scenes > max_scenes:
        raise ScriptLimitError(f"씬 {n_scenes}개가 상한 {max_scenes}개를 넘습니다 (--max-scenes 로 올릴 수 있음)")
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    t0 = time.monotonic()
    calls, errors = _generate_each(input_path, out_dir, llm, allow_length_warning=allow_length_warning, say=say)
    wall = round(time.monotonic() - t0, 2)
    status = "ok" if not errors else "failed" if len(errors) == n_scenes else "partial"
    meta = {
        "tool": "quality.generate",
        "llm": "claude-code-cli (API 키 미사용)",
        "cli_version": cli_version,
        "model": llm.model,
        "model_id": llm.model_id,
        "effort": llm.effort,
        "resolved_models": sorted({c["resolved_model"] for c in calls if c["resolved_model"]}),
        "aux_models": sorted({m for c in calls for m in c["aux_models"]}),
        "input": str(input_path),
        "source_input": str(source_path),
        "minutes": minutes or None,
        "input_sha256": hashlib.sha256(Path(input_path).read_bytes()).hexdigest(),
        "started_at": started,
        "wall_seconds": wall,
        "status": status,
        "failed_scenes": [e["scene_index"] for e in errors],
        "calls": calls,
    }
    (out_dir / META_NAME).write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    say(f"생성 {status}: {wall}초, 호출 {len(calls)}회" + (f", 실패 씬 {meta['failed_scenes']}" if errors else "") + f" -> {out_dir / META_NAME}")
    return meta


def _cli_version() -> str | None:
    try:
        return subprocess.run(["claude", "--version"], capture_output=True, text=True, timeout=30).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="API 없이(Claude Code CLI) 대본 생성 후 eval 자동 실행")
    ap.add_argument("input", type=Path, help="PPTX 또는 script_gen 입력 (<deck_to_video --dry-run 출력>/2_scenes/scenes_input.json)")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--model", default=DEFAULT_MODEL, help=f"{' / '.join(MODELS)} 또는 전체 모델 id (기본 {DEFAULT_MODEL})")
    ap.add_argument("--effort", choices=EFFORTS, default=DEFAULT_EFFORT,
                    help=f"CLI --effort (기본 {DEFAULT_EFFORT}: thinking 이 꺼져 파이프라인 API 호출과 같은 조건)")
    ap.add_argument("--minutes", type=float, default=DEFAULT_MINUTES,
                    help=f"대본 전체 목표 길이(분, 기본 {DEFAULT_MINUTES}: 파이프라인 씬별 목표 그대로). N 을 주면 전체를 N분으로 맞춤 (시험용)")
    ap.add_argument("--max-scenes", type=int, default=DEFAULT_MAX_SCENES, help=f"씬 수 상한 (기본 {DEFAULT_MAX_SCENES})")
    ap.add_argument("--allow-length-warning", action="store_true", help="분량·문장 50자 위반만 남으면 경고로 통과 (script_gen 과 같음)")
    ap.add_argument("--no-eval", action="store_true", help="생성만 하고 eval 을 돌리지 않음")
    ap.add_argument("--judge-model", default=DEFAULT_MODEL, help=f"eval 채점 에이전트 모델 (기본 {DEFAULT_MODEL})")
    ap.add_argument("--judge-effort", choices=EFFORTS, default=DEFAULT_EFFORT, help=f"채점 에이전트 --effort (기본 {DEFAULT_EFFORT})")
    ap.add_argument("--no-judge", action="store_true", help="eval 에서 코드 검사만 (에이전트 호출 0회)")
    args = ap.parse_args(argv)
    try:
        meta = run_generate(
            args.input, args.out, llm=ClaudeCodeLLM(args.model, args.effort), max_scenes=args.max_scenes,
            allow_length_warning=args.allow_length_warning, minutes=args.minutes, cli_version=_cli_version(),
        )  # fmt: skip
    except (ScriptInputError, ScriptLimitError, DeckError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if not args.no_eval:
        from quality.eval import run_eval

        run_eval(args.out, judge=None if args.no_judge else ClaudeCodeLLM(args.judge_model, args.judge_effort))
    return 0 if meta["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())

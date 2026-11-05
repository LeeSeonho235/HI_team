"""같은 씬 하나를 보이스 여러 개로 만들어 비교: python -m pipeline.voice_compare <scenes.json> --scene N --voices ID ID ... --out <폴더> [--tts mock|real]

입력은 {"scenes": [...]} (script_gen 의 scenes.json). 씬 N(1부터)의 음성 글자(발음 사전 적용 후)를 보이스마다 한 번씩 만든다.
출력: <out>/<보이스ID>.mp3, compare.md(표), compare.json. 목소리 설정(ELEVENLABS_*)과 앞뒤 글 전달은 lecture 와 같이 적용된다.

--dry-run 은 표(예상 글자 수, 캐시 적중)만 보여 주고 끝 (호출 0회, 파일 안 씀).
--tts real 은 같은 표를 보여 준 뒤 확인을 받는다 (--yes 없이 비대화형이면 종료 코드 2). 새로 부를 글자 수가 --max-chars 를 넘으면 호출 전에 종료 코드 2.
"""

import argparse
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path

from core.config import get_settings
from media.cues import parse_markers
from media.speech import Lexicon, build_lexicon, load_glossary, to_speech
from providers.base import TTSProvider
from providers.factory import get_tts
from providers.tts.elevenlabs import TTSError, is_cached
from providers.tts.mock import MockTTS
from providers.tts.voice_config import tts_settings

from pipeline.lecture import DEFAULT_MAX_CHARS, LectureAborted, _cli_confirm, neighbor_speech, validate_lecture_input
from pipeline.scene import SceneInputError, audio_ext

_VOICE_ID = re.compile(r"[A-Za-z0-9_-]{4,64}")


def plan_compare(scenes: list[dict], scene_no: int, voices: list[str], tts_mode: str, lexicon: Lexicon | None = None) -> dict:
    """호출 없이 보이스별 (음성 글자 수, 캐시 적중)을 계산한다. lexicon: 공통 사전 + 용어집 (없으면 공통 사전만)."""
    if not 1 <= scene_no <= len(scenes):
        raise SceneInputError(f"--scene 은 1~{len(scenes)} 사이여야 합니다 (현재: {scene_no})")
    if not voices or len(set(voices)) != len(voices):
        raise SceneInputError("--voices 에는 서로 다른 보이스 ID를 1개 이상 넣으세요")
    for v in voices:
        if not _VOICE_ID.fullmatch(v):
            raise SceneInputError(f"보이스 ID 형식이 이상합니다: {v!r}")
    settings = get_settings()
    speech = to_speech(parse_markers(scenes[scene_no - 1]["script"]), lexicon=lexicon)
    prev, nxt = neighbor_speech(scenes, lexicon)[scene_no - 1] if settings.elevenlabs_context_chars > 0 else (None, None)
    opts = tts_settings(settings, prev, nxt) if tts_mode == "real" else {}
    rows = []
    for v in voices:
        cached = None
        if tts_mode == "real":
            cached = is_cached(speech.text, v, model_id=settings.elevenlabs_model_id,
                               output_format=settings.elevenlabs_output_format, settings=opts)  # fmt: skip
        rows.append({"voice": v, "chars": len(speech.text), "cached": cached})
    return {"scene": scene_no, "tts_mode": tts_mode, "text": speech.text, "options": opts, "rows": rows,
            "new_chars": sum(r["chars"] for r in rows if not r["cached"])}  # fmt: skip


def format_plan(plan: dict, max_chars: int) -> list[str]:
    real = plan["tts_mode"] == "real"
    lines = [f"  씬 {plan['scene']}, 음성 글자 {len(plan['text'])}자, 음성 {plan['tts_mode']}", "  보이스                       글자  캐시"]
    for r in plan["rows"]:
        cache = ("적중" if r["cached"] else "새로") if real else "-"
        lines.append(f"  {r['voice']:<26} {r['chars']:>6}  {cache}")
    if real:
        lines.append(f"  ElevenLabs 새로 부를 글자 {plan['new_chars']:,}자 (보이스 {len(plan['rows'])}개, 상한 {max_chars:,}자)")
    else:
        lines.append("  mock: 호출 없음")
    return lines


def run_compare(scenes: list[dict], plan: dict, out_dir: Path, tts: TTSProvider) -> list[dict]:
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for r in plan["rows"]:
        res = tts.synthesize(plan["text"], r["voice"], plan["options"])
        file = f"{r['voice']}.{audio_ext(res.audio_bytes)}"
        (out_dir / file).write_bytes(res.audio_bytes)
        rows.append({"voice": r["voice"], "chars": r["chars"], "duration_sec": round(res.duration_sec, 3), "file": file,
                     "cache_hit": bool(getattr(tts, "last_cached", False))})  # fmt: skip
    model = getattr(tts, "model_id", "mock")
    (out_dir / "compare.json").write_text(json.dumps(
        {"scene": plan["scene"], "text": plan["text"], "model_id": model, "options": plan["options"], "rows": rows},
        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")  # fmt: skip
    md = [f"# 보이스 비교 (씬 {plan['scene']}, 모델 {model})", "", f"> {plan['text']}", "",
          "| 보이스 | 글자 수 | 길이(초) | 파일 |", "|---|---|---|---|"]  # fmt: skip
    md += [f"| {r['voice']} | {r['chars']} | {r['duration_sec']} | {r['file']} |" for r in rows]
    if plan["options"]:
        md += ["", f"설정: `{json.dumps(plan['options'], ensure_ascii=False)}`"]
    (out_dir / "compare.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return rows


def main(argv: list[str] | None = None, tts: TTSProvider | None = None,
         confirm: Callable[[], bool] = _cli_confirm) -> int:  # fmt: skip
    ap = argparse.ArgumentParser(prog="pipeline.voice_compare", description="씬 하나를 보이스 여러 개로 만들어 비교")
    ap.add_argument("input", type=Path, help="scenes.json")
    ap.add_argument("--scene", type=int, required=True, help="씬 번호 (1부터)")
    ap.add_argument("--voices", nargs="+", required=True, help="보이스 ID 여러 개")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--tts", choices=["mock", "real"], default="mock", help="real 은 실제 API 호출(비용)")
    ap.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS, help=f"real 일 때 새로 부를 글자 수 상한 (기본 {DEFAULT_MAX_CHARS})")
    ap.add_argument("--yes", action="store_true", help="real 확인을 건너뜀 (비대화형 실행에 필요)")
    ap.add_argument("--dry-run", action="store_true", help="표만 보여 줌 (호출 0회, 파일 안 씀)")
    ap.add_argument("--glossary", type=Path, help="용어집 JSON (등록한 읽는 법이 맞게 들리는지 비교할 때)")
    args = ap.parse_args(argv)
    try:
        scenes = validate_lecture_input(json.loads(args.input.read_text(encoding="utf-8")))
        lexicon = build_lexicon(load_glossary(args.glossary)) if args.glossary else None
        plan = plan_compare(scenes, args.scene, args.voices, args.tts, lexicon)
        if args.dry_run or args.tts == "real":
            print(("[dry-run] " if args.dry_run else "") + ("외부 호출 0회" if args.dry_run else "실행 전 확인"))
            print("\n".join(format_plan(plan, args.max_chars)))
        if args.dry_run:
            return 0
        if args.tts == "real":
            if plan["new_chars"] > args.max_chars:
                raise LectureAborted(f"새로 부를 글자 {plan['new_chars']:,}자가 상한 {args.max_chars:,}자를 넘어 호출하지 않았습니다 (--max-chars)")
            if not args.yes and not confirm():
                raise LectureAborted("사용자가 중단했습니다 (호출 0회)")
        if tts is None:
            tts = get_tts(get_settings().model_copy(update={"provider_mode": "real"})) if args.tts == "real" else MockTTS()
        rows = run_compare(scenes, plan, args.out, tts)
    except LectureAborted as e:
        print(f"중단: {e}", file=sys.stderr)
        return 2
    except (SceneInputError, TTSError, ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"wrote {args.out / 'compare.md'} ({len(rows)}개)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

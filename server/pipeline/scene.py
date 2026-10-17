"""씬 1개 -> 클립: python -m pipeline.scene <input.json> --out <dir>

입력(title, bullets 3개, script, voice_id) -> MockTTS -> 큐 계산 -> Remotion 렌더.
출력: <out>/clip.mp4, props.json, result.json (+ 렌더용 public/ 디렉터리)
"""

import argparse
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from media.cues import compute_cues, parse_markers
from providers.base import TTSProvider
from providers.tts.mock import MockTTS

REPO_ROOT = Path(__file__).resolve().parents[2]
RENDERER_DIR = REPO_ROOT / "renderer"
COMPOSITION_ID = "TitleBullets"
AUDIO_REL = "audio/scene.wav"  # public/ 기준 상대 경로 (renderer 의 staticFile 규칙)
PADDING_SEC = 0.8
BULLET_COUNT = 3  # 렌더러(title_bullets) 제한


class SceneInputError(ValueError):
    """입력 JSON이 규칙에 맞지 않음."""


class RenderError(RuntimeError):
    """렌더러 실행 실패 (원문 출력 포함)."""


Renderer = Callable[[Path, Path, Path], None]  # (props_path, public_dir, out_mp4)


def validate_input(data: dict) -> None:
    if not isinstance(data, dict):
        raise SceneInputError("입력은 JSON 객체여야 합니다")
    for key in ("title", "script"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise SceneInputError(f"'{key}' 는 비어 있지 않은 문자열이어야 합니다")
    bullets = data.get("bullets")
    if not isinstance(bullets, list) or len(bullets) != BULLET_COUNT:
        got = len(bullets) if isinstance(bullets, list) else type(bullets).__name__
        raise SceneInputError(f"bullets 는 정확히 {BULLET_COUNT}개여야 합니다 (현재: {got})")
    if not all(isinstance(b, str) and b.strip() for b in bullets):
        raise SceneInputError("bullets 의 각 항목은 비어 있지 않은 문자열이어야 합니다")


def prepare_public_dir(public_dir: Path, wav_bytes: bytes) -> Path:
    """렌더용 public/ 구성: audio/scene.wav + fonts 링크. renderer/ 는 건드리지 않는다."""
    (public_dir / "audio").mkdir(parents=True, exist_ok=True)
    (public_dir / AUDIO_REL).write_bytes(wav_bytes)

    fonts_src = RENDERER_DIR / "public" / "fonts"
    if not fonts_src.is_dir():
        raise RenderError(f"폰트 디렉터리가 없음: {fonts_src}")
    link = public_dir / "fonts"
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(fonts_src)
    # 링크 대상이 실제로 열리는지 확인 (깨지면 한글이 다른 글꼴로 렌더됨)
    for name in ("Pretendard-Regular.woff2", "Pretendard-Bold.woff2"):
        f = link / name
        if not f.is_file():
            raise RenderError(f"폰트 파일을 찾을 수 없음: {f} (링크 대상: {fonts_src})")
    return public_dir


def remotion_render(props_path: Path, public_dir: Path, out_mp4: Path) -> None:
    cmd = [
        "npx", "remotion", "render", "src/index.ts", COMPOSITION_ID,
        f"--props={props_path.resolve()}",
        f"--output={out_mp4.resolve()}",
        f"--public-dir={public_dir.resolve()}",
    ]  # fmt: skip
    proc = subprocess.run(cmd, cwd=RENDERER_DIR, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RenderError(
            f"렌더 실패 (exit {proc.returncode}): {' '.join(cmd)}\n"
            f"--- stdout ---\n{proc.stdout}\n--- stderr ---\n{proc.stderr}"
        )


def run_scene(
    input_path: Path,
    out_dir: Path,
    tts: TTSProvider | None = None,
    render: Renderer = remotion_render,
) -> dict:
    data = json.loads(Path(input_path).read_text(encoding="utf-8"))
    validate_input(data)
    tts = tts or MockTTS()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    parsed = parse_markers(data["script"])
    tts_result = tts.synthesize(parsed.clean_text, data.get("voice_id", "mock"), {})  # 마커 제거본만
    cue_result = compute_cues(parsed, tts_result.char_timestamps)

    duration = round(tts_result.duration_sec + PADDING_SEC, 3)
    warnings = list(cue_result.warnings)
    cues = []
    for c in cue_result.cues:
        if c["t"] < duration:
            cues.append(c)
        else:
            warnings.append(f"큐 {c['target']} 의 t={c['t']} 가 영상 길이({duration}) 밖이라 제외")

    props = {
        "title": data["title"],
        "bullets": data["bullets"],
        "audioSrc": AUDIO_REL,
        "durationInSeconds": duration,
        "cues": cues,
    }
    props_path = out_dir / "props.json"
    props_path.write_text(json.dumps(props, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    result = {
        "clean_text": parsed.clean_text,
        "audio_duration_sec": round(tts_result.duration_sec, 3),
        "duration_sec": duration,
        "cues": cues,
        "warnings": warnings,
        "reason": cue_result.reason,
    }
    (out_dir / "result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    public_dir = prepare_public_dir(out_dir / "public", tts_result.audio_bytes)
    render(props_path, public_dir, out_dir / "clip.mp4")
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline.scene", description="씬 JSON -> clip.mp4")
    ap.add_argument("input", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    try:
        result = run_scene(args.input, args.out)
    except (SceneInputError, RenderError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"wrote {args.out / 'clip.mp4'} ({result['duration_sec']}s, cues={len(result['cues'])})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

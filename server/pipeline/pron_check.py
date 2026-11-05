"""읽는 법 확인이 필요한 낱말 목록: python -m pipeline.pron_check <결과 폴더 | scenes.json> [--glossary 파일] [--out 표.md]

결과 폴더면 대본(scenes.json)과 그 폴더의 glossary.json(이 영상 용어집)을 쓴다. 외부 호출 없음, 파일은 --out 만 쓴다.
사전·용어집에 이미 있는 낱말은 빠지고, 남은 영어 낱말을 많이 나온 순으로 보여 준다. 추천 읽기는 참고용이다.
"""

import argparse
import json
import sys
from pathlib import Path

from media.pron_check import KIND_TEXT, UnsureWord, find_unsure_words
from media.speech import PronunciationError, build_lexicon, job_lexicon, load_glossary
from pipeline.scene import SceneInputError

SCRIPT_FILES = ("3_script/scenes.json", "2_script/scenes.json")  # deck_to_video, outline_to_video 의 대본 단계


def scenes_path(target: Path) -> Path:
    if target.is_file():
        return target
    for rel in SCRIPT_FILES:
        if (target / rel).is_file():
            return target / rel
    raise SceneInputError(f"{target} 에서 대본(scenes.json)을 찾을 수 없습니다 ({', '.join(SCRIPT_FILES)})")


def check_target(target: Path, glossary: Path | None = None) -> list[UnsureWord]:
    """결과 폴더나 scenes.json -> 확인 필요 낱말. glossary 를 주면 그것을, 없으면 결과 폴더의 glossary.json 을 쓴다."""
    target = Path(target)
    path = scenes_path(target)
    data = json.loads(path.read_text(encoding="utf-8"))
    scenes = data.get("scenes") if isinstance(data, dict) else None
    if not isinstance(scenes, list) or not all(isinstance(s, dict) and isinstance(s.get("script"), str) for s in scenes):
        raise SceneInputError('입력은 {"scenes": [{"script": "...", ...}, ...]} 형식이어야 합니다')  # 대본 글자만 쓴다
    if glossary is not None:
        lexicon = build_lexicon(load_glossary(glossary))
    else:
        lexicon = job_lexicon(target) if target.is_dir() else None
    return find_unsure_words([s["script"] for s in scenes], lexicon)


def format_table(words: list[UnsureWord]) -> list[str]:
    if not words:
        return ["읽는 법을 확인할 영어 낱말이 없어요 (모두 사전·용어집에 있거나 영어가 없음)."]
    lines = [
        f"읽는 법 확인이 필요한 낱말 {len(words)}개 (추천 읽기는 참고용, 맞으면 용어집에 등록)",
        "",
        "| 낱말 | 종류 | 추천 읽기 | 횟수 | 장면 |",
        "|---|---|---|---|---|",
    ]
    for u in words:
        lines.append(f"| {u.word} | {KIND_TEXT[u.kind]} | {' / '.join(u.hints) or '-'} | {u.count} | {', '.join(map(str, u.scenes))} |")
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline.pron_check", description="읽는 법 확인이 필요한 영어 낱말 목록 (외부 호출 없음)")
    ap.add_argument("target", type=Path, help="deck_to_video·outline_to_video 결과 폴더 또는 scenes.json")
    ap.add_argument("--glossary", type=Path, help="용어집 JSON (없으면 결과 폴더의 glossary.json)")
    ap.add_argument("--out", type=Path, help="표를 Markdown 파일로도 저장")
    args = ap.parse_args(argv)
    try:
        words = check_target(args.target, args.glossary)
    except (SceneInputError, PronunciationError, OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    lines = format_table(words)
    print("\n".join(lines))
    if args.out:
        args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

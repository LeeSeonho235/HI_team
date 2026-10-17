"""IMPORT 단계 (PPTX 요소 추출 부분): python -m pipeline.import_ <pptx> --out <dir>

PPT -> 이미지 변환(LibreOffice/pdftoppm)은 이 모듈의 범위가 아니다.
"""

import argparse
import json
from pathlib import Path

from media.pptx_parse import parse_pptx


def import_pptx(pptx_path: Path, out_dir: Path) -> Path:
    deck = parse_pptx(pptx_path)
    out_dir.mkdir(parents=True, exist_ok=True)
    for rel, blob in deck.media.items():
        target = out_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(blob)
    out_file = out_dir / "slides.json"
    out_file.write_text(json.dumps(deck.data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out_file


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline.import_", description="PPTX -> slides.json")
    ap.add_argument("pptx", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    out_file = import_pptx(args.pptx, args.out)
    data = json.loads(out_file.read_text(encoding="utf-8"))
    print(f"wrote {out_file} ({len(data['slides'])} slides)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

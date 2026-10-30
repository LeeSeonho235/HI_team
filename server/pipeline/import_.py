"""IMPORT 단계 (PPTX 요소 추출 부분): python -m pipeline.import_ <pptx> --out <dir>

표·도형이 많아 장면으로 다시 그리기 어려운 슬라이드(slide_image_candidates)는 원본 슬라이드 그림도 만든다
(media/slide_render.py, LibreOffice). 그 슬라이드의 slides.json 항목에만 "slide_image": "media/slide_NN.png" 가 붙는다.
설정 slide_images(기본 켬)나 --no-slide-images 로 끄면 그리지 않는다. 그리지 못해도 가져오기는 실패하지 않는다.
"""

import argparse
import json
from pathlib import Path

from core.config import get_settings
from media.pptx_parse import parse_pptx
from media.slide_render import render_slide_pngs


def slide_image_candidates(data: dict) -> list[int]:
    """원본 그림이 필요한 슬라이드 번호: slides_to_scenes 가 건너뛸 표 슬라이드(table_slide)와 도형이 많은 슬라이드(complex_shapes).

    숨긴 슬라이드는 영상에 나오지 않으므로 그리지 않는다. 판정은 slides_to_scenes 와 같은 함수·상수를 쓴다.
    """
    from pipeline import slides_to_scenes as s2s  # 순환 import 방지 (slides_to_scenes 는 import_ 를 쓰지 않지만 무겁다)

    out = []
    for slide in data.get("slides") or []:
        if slide.get("hidden"):
            continue
        els = slide.get("elements") or []
        stats = slide.get("stats") or {}
        complex_ = int(stats.get("empty_shape_count", 0)) >= s2s.SKIP_EMPTY_SHAPE_THRESHOLD
        tables = any(e.get("type") == "table" for e in els) or int(stats.get("table_count", 0))
        if complex_ or (tables and s2s.table_items(els) is None and s2s.compare_table(els) is None):
            out.append(int(slide["index"]))
    return out


def import_pptx(pptx_path: Path, out_dir: Path, slide_images: bool | None = None, say=print) -> Path:
    deck = parse_pptx(pptx_path)
    out_dir.mkdir(parents=True, exist_ok=True)
    for rel, blob in deck.media.items():
        target = out_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(blob)
    if get_settings().slide_images if slide_images is None else slide_images:
        wanted = slide_image_candidates(deck.data)
        if wanted:
            res = render_slide_pngs(Path(pptx_path), out_dir, wanted, len(deck.data["slides"]))
            for slide in deck.data["slides"]:
                if slide["index"] in res.images:
                    slide["slide_image"] = res.images[slide["index"]]
            if res.reason:
                say(f"경고: 원본 슬라이드 그림을 만들지 못했습니다 ({res.reason}). 표·도형 슬라이드는 건너뜁니다")
    out_file = out_dir / "slides.json"
    out_file.write_text(json.dumps(deck.data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out_file


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline.import_", description="PPTX -> slides.json")
    ap.add_argument("pptx", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--no-slide-images", action="store_true", help="표·도형 슬라이드의 원본 그림을 만들지 않는다 (LibreOffice 렌더 생략)")
    args = ap.parse_args(argv)
    out_file = import_pptx(args.pptx, args.out, slide_images=False if args.no_slide_images else None)
    data = json.loads(out_file.read_text(encoding="utf-8"))
    print(f"wrote {out_file} ({len(data['slides'])} slides)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

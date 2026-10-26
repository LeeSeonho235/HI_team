"""원본 슬라이드 ↔ 강의 영상 시각 (slide_timeline.json). 영상을 보며 원본 슬라이드를 찾거나, 챕터 목록을 만들 때 쓴다.

입력: 2단계 plan.json(슬라이드 -> 씬 순번)과 4단계 lectures.json(씬 -> 강의 파일, 강의 안 시작·끝 초).
deck_to_video 가 마지막에 쓰고, 이미 만든 결과 폴더에도 `python -m pipeline.slide_timeline <deck_to_video --out 폴더>`로 만들 수 있다.

슬라이드마다 status:
- shown: 그 슬라이드의 씬이 영상에 나온다 (씬이 여러 개면 times 도 여러 개)
- merged: 다른 슬라이드에 합쳐졌다. 쌓아 보여 주기(build_step)는 into_slide 의 시각, 길어서 씬이 되지 못한 표지는 첫 씬의 시각
- skipped: 영상에 없다 (reason: 건너뛴 사유 코드)
"""

import argparse
import json
import sys
from pathlib import Path

VERSION = 1
LECTURE_DIR = "4_lecture"
SCENES_DIR = "2_scenes"


def clock(sec: float) -> str:
    """챕터 시각: 1시간 미만이면 mm:ss, 넘으면 h:mm:ss (초는 버림)."""
    s = int(sec)
    h, rem = divmod(s, 3600)
    return f"{h}:{rem // 60:02d}:{rem % 60:02d}" if h else f"{rem // 60:02d}:{rem % 60:02d}"


def build_timeline(plan: dict, lectures: dict, source: str | None = None) -> dict:
    """plan.json 과 lectures.json -> slide_timeline dict. 시각은 강의 파일 안의 초 (0초 = 그 강의 시작)."""
    at: dict[int, dict] = {}  # 씬 번호(1부터) -> {lecture, scene, start, end, title}
    for lec in lectures.get("lectures") or []:
        for b in lec.get("scene_boundaries") or []:
            at[b["scene"]] = {"lecture": f"{LECTURE_DIR}/{lec['file']}", "scene": b["scene"], "start": b["start"],
                              "end": b["end"], "title": b.get("title", "")}  # fmt: skip
    entries = plan.get("slides") or []
    scenes_of = {e["index"]: [i + 1 for i in e.get("scene_indexes") or []] for e in entries}
    slide_of_scene = {sc: idx for idx, scs in scenes_of.items() for sc in scs}

    def times(scene_numbers: list[int]) -> list[dict]:
        return [{k: at[n][k] for k in ("lecture", "scene", "start", "end")} for n in scene_numbers if n in at]

    slides: list[dict] = []
    for e in entries:
        idx, row = e["index"], {"slide": e["index"]}
        if scenes_of[idx]:
            row |= {"status": "shown", "times": times(scenes_of[idx])}
        elif e.get("merged_into") is not None:
            target = e["merged_into"]
            row |= {"status": "merged", "into_slide": target, "times": times(scenes_of.get(target, []))}
        elif e.get("action") == "merged_into_intro":
            row |= {"status": "merged", "into_scene": 1, "times": times([1])}
        else:
            row |= {"status": "skipped", "reason": e.get("reason")}
        slides.append(row)

    chapters: list[dict] = []
    for lec in lectures.get("lectures") or []:
        lines: list[str] = []
        last = None
        for b in lec.get("scene_boundaries") or []:
            slide = slide_of_scene.get(b["scene"])
            key = (b.get("title", ""), slide)
            if key == last:  # 한 슬라이드가 나뉜 씬은 챕터 하나
                continue
            last = key
            lines.append(f"{clock(b['start'])} {b.get('title', '')}" + (f" (슬라이드 {slide})" if slide else ""))
        chapters.append({"lecture": f"{LECTURE_DIR}/{lec['file']}", "lines": lines})
    return {"version": VERSION, **({"source": source} if source else {}), "slides": slides, "chapters": chapters}


def write_timeline(out_dir: Path, source: str | None = None) -> dict:
    """deck_to_video --out 폴더에서 plan.json, lectures.json 을 읽어 slide_timeline.json 을 쓴다."""
    plan = json.loads((out_dir / SCENES_DIR / "plan.json").read_text(encoding="utf-8"))
    lectures = json.loads((out_dir / LECTURE_DIR / "lectures.json").read_text(encoding="utf-8"))
    timeline = build_timeline(plan, lectures, source)
    (out_dir / "slide_timeline.json").write_text(json.dumps(timeline, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return timeline


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline.slide_timeline", description="원본 슬라이드 ↔ 강의 영상 시각 (slide_timeline.json)")
    ap.add_argument("out_dir", type=Path, help="deck_to_video --out 폴더 (2_scenes/plan.json, 4_lecture/lectures.json)")
    args = ap.parse_args(argv)
    try:
        timeline = write_timeline(args.out_dir)
    except (OSError, ValueError, KeyError) as e:
        print(f"error: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    for ch in timeline["chapters"]:
        print(ch["lecture"])
        for line in ch["lines"]:
            print(f"  {line}")
    print(f"wrote {args.out_dir / 'slide_timeline.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

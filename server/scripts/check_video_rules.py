"""목차 -> 영상 결과(outline_to_video 폴더)의 화면 글과 대본에 꼭 들어가야 할 규칙이 들어갔는지 점검한다. 외부 호출 없음.

check_outline_rules.py 와 같은 규칙 파일(samples/sources/expected_rules.json)과 같은 낱말 묶음 비교(공백·Markdown 강조 기호 무시,
영문 대소문자 무시)를 쓴다. 규칙마다 (가) 어떤 장면의 화면 글(제목, 항목, hub, 열 이름, 강조 라벨)이나 대본에 낱말 묶음이 모두 있고,
(나) 그 장면의 근거 글(인용 조각 + 대본에 넘긴 source_text)에도 있으면 PASS. (가)만이면 SOURCE_MISMATCH, 없으면 MISSING.
함께 보여 주는 것: 화면 글이나 대본에 있는데 그 장면의 근거 글과 화면 글에 없는 숫자(지어낸 숫자 후보, 대본이 자료 밖으로 나갔는지 보는 용도).

사용 (server 폴더에서):
  .venv/bin/python scripts/check_video_rules.py <outline_to_video --out 폴더> <sources.json> [--rules ../samples/sources/expected_rules.json]
  (폴더 안의 1_scenes/scenes_input.json, 1_scenes/plan.json, 2_script/scenes.json 을 읽는다)
종료 코드: 모든 규칙 PASS 이고 지어낸 숫자 후보가 없으면 0, 아니면 1. 단계가 끝나지 않은 폴더면 2.
"""

import argparse
import json
import re
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))

from pipeline.outline import _NUMBER, has_word, load_sources, squash  # noqa: E402
from pipeline.outline_to_scenes import screen_text  # noqa: E402
from scripts.check_outline_rules import DEFAULT_RULES, _has_all  # noqa: E402

_MARKER = re.compile(r"\{\{e\d+\}\}")


def check(scenes_in: list[dict], plan_rows: list[dict], script_scenes: list[dict], chunks: dict[str, str], rules: list[dict]) -> dict:
    rows = []
    for i, (sc_in, row, sc) in enumerate(zip(scenes_in, plan_rows, script_scenes, strict=True), 1):
        hay = "\n".join([sc_in.get("source_text", ""), *(chunks.get(c, "") for c in row.get("sources", []))])
        rows.append({"scene": i, "screen": screen_text(sc_in), "script": _MARKER.sub("", sc.get("script", "")), "hay": hay})
    results = []
    for r in rules:
        hits, grounded = [], []
        for x in rows:
            where = [name for name, text in (("화면", x["screen"]), ("대본", x["script"])) if _has_all(text, r["groups"])]
            if where:
                hits.append((x["scene"], "+".join(where)))
                if _has_all(x["hay"], r["groups"]):
                    grounded.append((x["scene"], "+".join(where)))
        status = "PASS" if grounded else ("SOURCE_MISMATCH" if hits else "MISSING")
        results.append({"id": r["id"], "name": r["name"], "status": status, "scenes": [f"{n}({w})" for n, w in (grounded or hits)]})
    numbers = []
    for x in rows:
        allowed = squash(x["hay"] + "\n" + x["screen"])
        for name, text in (("화면", x["screen"]), ("대본", x["script"])):
            missing = [n for n in dict.fromkeys(_NUMBER.findall(text)) if not has_word(n, allowed)]
            if missing:
                numbers.append({"scene": x["scene"], "where": name, "numbers": missing})
    return {"rules": results, "unsupported_numbers": numbers}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="outline_to_video 결과의 화면 글·대본에 꼭 들어가야 할 규칙이 들어갔는지 점검")
    ap.add_argument("run_dir", type=Path, help="outline_to_video 의 --out 폴더")
    ap.add_argument("sources", type=Path)
    ap.add_argument("--rules", type=Path, default=DEFAULT_RULES)
    args = ap.parse_args(argv)
    needed = {"1_scenes/scenes_input.json": "장면 단계", "1_scenes/plan.json": "장면 단계", "2_script/scenes.json": "대본 단계"}
    for rel, stage in needed.items():
        if not (args.run_dir / rel).is_file():
            print(f"{rel} 이 없음: {stage}가 끝나지 않았다 ({args.run_dir})", file=sys.stderr)
            return 2
    read = lambda p: json.loads((args.run_dir / p).read_text(encoding="utf-8"))  # noqa: E731
    scenes_in = read("1_scenes/scenes_input.json")["scenes"]
    plan_rows = read("1_scenes/plan.json")["scenes"]
    script_scenes = read("2_script/scenes.json")["scenes"]
    chunks = {cid: c.text for cid, c in load_sources(args.sources).chunks.items()}
    rules = json.loads(args.rules.read_text(encoding="utf-8"))["rules"]
    res = check(scenes_in, plan_rows, script_scenes, chunks, rules)

    print("| # | 규칙 | 결과 | 장면(위치) |")
    print("|---|------|------|------------|")
    for r in res["rules"]:
        print(f"| {r['id']} | {r['name']} | {r['status']} | {', '.join(r['scenes']) or '-'} |")
    passed = sum(r["status"] == "PASS" for r in res["rules"])
    print(f"\nPASS {passed}/{len(res['rules'])}")
    if res["unsupported_numbers"]:
        print("근거 글에 없는 숫자 (지어낸 숫자 후보):")
        for n in res["unsupported_numbers"]:
            print(f"  장면 {n['scene']} {n['where']}: {', '.join(n['numbers'])}")
    else:
        print("근거 글에 없는 숫자: 없음")
    return 0 if passed == len(res["rules"]) and not res["unsupported_numbers"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

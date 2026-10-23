"""목차(outline.json)에 꼭 들어가야 할 규칙이 들어갔는지 점검한다. 외부 호출 없음.

규칙마다 (가) 낱말 묶음을 모두 담은 핵심 내용이 있는지, (나) 그 핵심 내용이 인용한 조각 글에도 같은 낱말이 있는지 본다.
비교는 공백과 Markdown 강조 기호를 지우고, 영문 대소문자를 무시한다 (pipeline.outline.squash).
함께 보여 주는 것: 인용 조각에 없는 숫자(지어낸 숫자 후보), outline.json 의 경고 수.

사용 (server 폴더에서):
  .venv/bin/python scripts/check_outline_rules.py <outline.json> <sources.json> [--rules ../samples/sources/expected_rules.json]
종료 코드: 모든 규칙 PASS 이고 지어낸 숫자 후보가 없으면 0, 아니면 1.
"""

import argparse
import json
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))

from pipeline.outline import _NUMBER, has_word, load_sources, squash  # noqa: E402

DEFAULT_RULES = SERVER.parent / "samples" / "sources" / "expected_rules.json"


def _has_all(text: str, groups: list[list[str]]) -> bool:
    flat = squash(text).lower()
    return all(any(squash(w).lower() in flat for w in g) for g in groups)


def check(outline: dict, chunks: dict[str, str], rules: list[dict]) -> dict:
    points = [p for s in outline["sections"] for p in s["points"]]
    results = []
    for r in rules:
        hits = [p for p in points if _has_all(p["text"], r["groups"])]
        grounded = [p for p in hits if _has_all("\n".join(chunks.get(i, "") for i in p["sources"]), r["groups"])]
        status = "PASS" if grounded else ("SOURCE_MISMATCH" if hits else "MISSING")
        results.append({"id": r["id"], "name": r["name"], "status": status, "points": [p["id"] for p in (grounded or hits)]})
    numbers = []
    for p in points:
        cited = squash("\n".join(chunks.get(i, "") for i in p["sources"]))
        missing = [n for n in dict.fromkeys(_NUMBER.findall(p["text"])) if not has_word(n, cited)]
        if missing:
            numbers.append({"point": p["id"], "numbers": missing})
    return {"rules": results, "unsupported_numbers": numbers, "warnings": len(outline.get("warnings", []))}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="outline.json 에 꼭 들어가야 할 규칙이 들어갔는지 점검")
    ap.add_argument("outline", type=Path)
    ap.add_argument("sources", type=Path)
    ap.add_argument("--rules", type=Path, default=DEFAULT_RULES)
    args = ap.parse_args(argv)
    outline = json.loads(args.outline.read_text(encoding="utf-8"))
    chunks = {cid: c.text for cid, c in load_sources(args.sources).chunks.items()}
    rules = json.loads(args.rules.read_text(encoding="utf-8"))["rules"]
    res = check(outline, chunks, rules)

    print("| # | 규칙 | 결과 | 핵심 내용 |")
    print("|---|------|------|-----------|")
    for r in res["rules"]:
        print(f"| {r['id']} | {r['name']} | {r['status']} | {', '.join(r['points']) or '-'} |")
    passed = sum(r["status"] == "PASS" for r in res["rules"])
    print(f"\nPASS {passed}/{len(res['rules'])}")
    if res["unsupported_numbers"]:
        print("인용 조각에 없는 숫자 (지어낸 숫자 후보):")
        for n in res["unsupported_numbers"]:
            print(f"  {n['point']}: {', '.join(n['numbers'])}")
    else:
        print("인용 조각에 없는 숫자: 없음")
    print(f"outline.json 경고 {res['warnings']}개 (outline.md 의 ⚠ 줄에서 확인)")
    print(f"근거: {outline.get('grounding')}, 확인: {outline.get('review', {}).get('status')}")
    return 0 if passed == len(res["rules"]) and not res["unsupported_numbers"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""설명형 화면 글 한도: 렌더러(textBudget.ts)와 같은 예시 입력·기대값 파일로 Python 구현을 확인한다.

렌더러 쪽은 `node renderer/scripts/check-text-budget.mjs` 가 같은 파일을 읽는다. 두 쪽 전체 결과가 같은지는
`python -m tests.test_text_budget_shared --dump <파일>` 과 `node ... --dump <파일>` 의 출력이 바이트까지 같은지로 본다.
"""

import json
import math
import sys
from pathlib import Path

import pytest

from media import text_budget as tb

CASES_PATH = Path(__file__).resolve().parents[2] / "shared" / "explainer_text_budget_cases.json"
CASES = json.loads(CASES_PATH.read_text(encoding="utf-8"))["cases"]


def normalize(x):
    """덤프 형식: 정수인 실수는 정수로 (JS 와 숫자 표기를 맞춤), 키는 정렬."""
    if isinstance(x, bool):
        return x
    if isinstance(x, float) and x.is_integer():
        return int(x)
    if isinstance(x, dict):
        return {k: normalize(x[k]) for k in sorted(x)}
    if isinstance(x, list):
        return [normalize(v) for v in x]
    return x


def matches(actual, expect) -> bool:
    if isinstance(expect, dict):
        return isinstance(actual, dict) and all(k in actual and matches(actual[k], v) for k, v in expect.items())
    if isinstance(expect, list):
        return isinstance(actual, list) and len(actual) == len(expect) and all(map(matches, actual, expect))
    if isinstance(expect, bool) or isinstance(actual, bool):
        return actual is expect
    if isinstance(expect, (int, float)):
        return isinstance(actual, (int, float)) and math.isclose(actual, expect, abs_tol=1e-9)
    return actual == expect


def run(case):
    return tb.BY_TS_NAME[case["fn"]](*case["args"])


def test_cases_file_covers_every_function():
    assert {c["fn"] for c in CASES} >= set(tb.BY_TS_NAME) - {"validMark", "titleFits"}
    assert len({c["id"] for c in CASES}) == len(CASES) >= 50


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_shared_case(case):
    assert matches(run(case), case["expect"]), (case["id"], run(case))


def dump(path: Path) -> None:
    out = [{"id": c["id"], "result": normalize(run(c))} for c in CASES]
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":  # python -m tests.test_text_budget_shared --dump <파일>  (server 폴더에서)
    assert sys.argv[1] == "--dump"
    dump(Path(sys.argv[2]))

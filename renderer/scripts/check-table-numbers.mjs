// 배치 버전 3 글 칸 표 숫자 강조 확인 (src/explainer/textBudget.ts 의 numberPieces·numberScaleFits).
// 사용 (renderer 폴더에서): node --experimental-strip-types scripts/check-table-numbers.mjs   실패가 있으면 종료 코드 1.
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const tb = await import(resolve(here, "../src/explainer/textBudget.ts"));

let failed = 0;
const check = (name, ok, detail = "") => {
  if (!ok) failed += 1;
  console.log(`${ok ? "ok  " : "FAIL"} ${name}${detail ? "  " + detail : ""}`);
};
const nums = (t) => tb.numberPieces(t).filter((p) => p.num).map((p) => p.text);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// 칸 안의 숫자 전부. 단위·영문 글자는 숫자가 아니다.
const CASES = [
  ["최대 12장면", ["12"]],
  ["30MB·PPT 60장", ["30", "60"]],
  ["5번까지", ["5"]],
  ["3편", ["3"]],
  ["1,000원부터 2.5배", ["1,000", "2.5"]],
  ["예산에 맞춰 조정", []],
  ["MP4 파일", []],
  ["H2 제목", []],
  ["v1.2 이후", []],
  ["2026년 3월", ["2026", "3"]],
  ["1, 2, 3단계", ["1", "2", "3"]],
];
for (const [t, want] of CASES) {
  const got = nums(t);
  check(`numberPieces("${t}")`, same(got, want), JSON.stringify(got));
  check(`numberPieces("${t}") 이어 붙이면 원문`, tb.numberPieces(t).map((p) => p.text).join("") === t);
}

// 숫자로 시작하는 칸만 있으면 예전 numberEmphasis 와 판정이 같다 (같은 한 줄 규칙).
const SAMES = [
  [[["12장면", "조정 가능"], ["5번", "조정 가능"], ["3편", "조정 가능"]], 2],
  [[["30MB", "50MB까지", "서버에 맞춰"], ["60장", "100장까지", "서버에 맞춰"], ["1명", "단계적으로 늘림", "여러 명"]], 3],
  [[["12장면이 넘는 영상은 나눠서", "조정"], ["5번", "조정"]], 2],
];
for (const [texts, k] of SAMES) {
  for (const size of [40, 36, 32]) {
    const a = tb.numberEmphasis(texts, k, size);
    const b = tb.numberScaleFits(texts, k, size);
    check(`numberScaleFits = numberEmphasis (앞 숫자만, ${k}열 ${size}px)`, a === b, `${a} ${b}`);
  }
}

// 숫자가 앞에 없어도 같은 판정: 실제 작업(제작 한도와 업로드 크기) 칸은 40px 에서 1.25배가 들어간다.
const REAL = [["최대 12장면", "예산에 맞춰 조정"], ["5번까지", "예산에 맞춰 조정"], ["3편", "사용량에 맞춰 조정"], ["30MB·PPT 60장", "회사 서버에 맞춰 상향"]];
check("실제 작업 표: 40px 에서 1.25배", tb.numberScaleFits(REAL, 2, 40) === true);
// 숫자가 중간에 있는 칸이 한 줄을 넘으면 장면 전체가 1배
const LONG = [["최대 12장면", "조정"], ["업로드 크기는 지금 30MB까지", "상향"]];
check("가운데 숫자 칸이 한 줄을 넘으면 1배", tb.numberScaleFits(LONG, 2, 40) === false);
check("숫자 칸이 없으면 1배", tb.numberScaleFits([["조정", "상향"], ["있음", "없음"]], 2, 40) === false);

console.log(failed ? `\n${failed} failed` : "\nall passed");
process.exit(failed ? 1 : 0);

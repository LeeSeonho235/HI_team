// 설명형 화면 글 한도: 서버(server/media/text_budget.py)와 같은 예시 입력·기대값 파일로 textBudget.ts 를 확인한다.
// 사용 (renderer 폴더에서): node --experimental-strip-types scripts/check-text-budget.mjs [--dump <파일>]
// 기대값과 다르면 종료 코드 1. --dump 는 전체 결과를 서버 테스트의 --dump 와 같은 형식으로 쓴다 (두 파일을 바이트로 비교).
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const tb = await import(resolve(here, "../src/explainer/textBudget.ts"));
const { cases } = JSON.parse(readFileSync(resolve(here, "../../shared/explainer_text_budget_cases.json"), "utf8"));

const normalize = (x) => {
  if (Array.isArray(x)) return x.map(normalize);
  if (x !== null && typeof x === "object") return Object.fromEntries(Object.keys(x).sort().map((k) => [k, normalize(x[k])]));
  return x;
};
const matches = (actual, expect) => {
  if (Array.isArray(expect)) return Array.isArray(actual) && actual.length === expect.length && expect.every((v, i) => matches(actual[i], v));
  if (expect !== null && typeof expect === "object")
    return actual !== null && typeof actual === "object" && Object.entries(expect).every(([k, v]) => k in actual && matches(actual[k], v));
  if (typeof expect === "number") return typeof actual === "number" && Math.abs(actual - expect) <= 1e-9;
  return actual === expect;
};

const results = [];
let failed = 0;
for (const c of cases) {
  const result = tb[c.fn](...c.args);
  if (!matches(result, c.expect)) {
    failed += 1;
    console.error(`FAIL ${c.id}: ${JSON.stringify(result)} (expect ${JSON.stringify(c.expect)})`);
  }
  results.push({ id: c.id, result: normalize(result) });
}
const at = process.argv.indexOf("--dump");
if (at > 0) writeFileSync(process.argv[at + 1], JSON.stringify(results, null, 1) + "\n");
console.log(`${cases.length - failed}/${cases.length} cases ok`);
process.exit(failed ? 1 : 0);

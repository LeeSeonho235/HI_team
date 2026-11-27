// 배치 버전 3 숫자 카운트업 값 확인 (src/explainer/countUp.ts).
// 사용 (renderer 폴더에서): node --experimental-strip-types scripts/check-count-up.mjs   실패가 있으면 종료 코드 1.
// 표(ExplainTable)·본문(V3Text)은 프레임 f 에서 p = clamp((f - 시작) / COUNT.frames, 0, 1) 로 countText 를 부른다. 같은 식으로 프레임마다 값을 뽑아 본다.
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const { COUNT, countOf, countText } = await import(resolve(here, "../src/explainer/countUp.ts"));

let failed = 0;
const check = (name, ok, detail = "") => {
  if (!ok) failed += 1;
  console.log(`${ok ? "ok  " : "FAIL"} ${name}${detail ? "  " + detail : ""}`);
};
const pAt = (f) => Math.min(1, Math.max(0, f / COUNT.frames));
const valueOf = (s) => Number(s.replace(/,/g, ""));
// 시작 5프레임 전부터 끝난 뒤 5프레임까지
const series = (num) => Array.from({ length: COUNT.frames + 11 }, (_, i) => countText(num, pAt(i - 5)));

const COUNTED = ["2", "3", "5", "12", "30", "60", "99", "100", "999", "1,000", "12,345", "2.5", "3.14", "1.5"];

for (const num of COUNTED) {
  const s = series(num);
  const v = s.map(valueOf);
  const target = valueOf(num);
  check(`${num}: 카운트업 값은 프레임에 따라 줄어들지 않는다`, v.every((x, i) => i === 0 || x >= v[i - 1]), s.join(" "));
  check(`${num}: 카운트업 값은 목표값을 넘지 않는다`, v.every((x) => x <= target), `max ${Math.max(...v)}`);
  const mid = s.slice(0, 5 + COUNT.frames); // 다 세기 전 프레임
  check(`${num}: 세는 중에는 정수만`, mid.every((x) => /^\d{1,3}(,\d{3})*$/.test(x) && Number.isInteger(valueOf(x))), mid.join(" "));
  check(`${num}: 시작은 0, 끝은 원문 그대로`, s[0] === "0" && s[s.length - 1] === num);
}

// 세지 않는 숫자: 어느 프레임에서도 원문 그대로
for (const num of ["0", "1", "02", "0.5", "1900", "2026", "2099", "1.2.3", "12a"]) {
  check(`${num}: 세지 않음`, countOf(num) === null && series(num).every((x) => x === num));
}
// 연도 범위 밖 네 자리는 센다
check("1899·2100 은 센다", countOf("1899") !== null && countOf("2100") !== null);

console.log(failed ? `\n${failed} failed` : "\nall passed");
process.exit(failed ? 1 : 0);

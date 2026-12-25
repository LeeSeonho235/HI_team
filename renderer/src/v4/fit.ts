// 배치 버전 4 큰 숫자 크기 맞추기 (BigNumbers·BarChart·DonutChart). 한도가 아니라 그릴 크기만 정한다 (글 한도는 textBudget.ts).
// remotion·tsx 를 불러오지 않는 순수 함수라 scripts/check-v4-adapter.mjs 가 node 로 바로 시험한다.
//
// 글자 폭 (Pretendard Bold woff2 의 hmtx advance 실측, 2026-12-22): 숫자 최대 0.66em ("0"), 쉼표 0.287, 마침표 0.282, % 0.96,
// 라틴 최대 0.999 ("W"), 한글 0.864. Bold 는 Medium 보다 숫자 2~7%, 라틴 2~7% 넓다.
// 아래 추정 폭은 모두 실측 이상이고(자간 -0.03~-0.04em 도 빼지 않는다) 숫자·단위 사이 간격까지 더하므로 넘치지 않는 쪽으로 어긋난다.
// 숫자·쉼표·마침표·% 밖의 글자는 textBudget.ts charEm 과 같은 추정 (한글 0.88, 좁은 글자 0.5, 그 밖 1).
// node 가 바로 읽도록 다른 모듈을 불러오지 않는다 (값을 바꾸면 textBudget.ts 와 같이).
const DIGIT_EM = 0.66;
const PUNCT_EM: Record<string, number> = { ",": 0.29, ".": 0.29, "%": 0.96 };
const NARROW = new Set(` !:;'"()[]-/·\u00a0`);
const otherEm = (ch: string) => (ch >= "가" && ch <= "힣" ? 0.88 : NARROW.has(ch) ? 0.5 : ch === "℃" || ch === "㎞" ? 1.5 : 1);
export const boldEm = (s: string) =>
  Array.from(s).reduce((w, ch) => w + (ch >= "0" && ch <= "9" ? DIGIT_EM : PUNCT_EM[ch] ?? otherEm(ch)), 0);

export type NumberFit = { size: number; unit: number; width: number; ok: boolean };

// 숫자(크기 size)와 단위(크기 unitOf(size), 간격 gap)를 한 줄로 폭 안에 넣는 가장 큰 숫자 크기 (max 부터 step 씩, 최소 min).
// 가장 작은 크기에서도 넘치면 ok: false (그 크기로 그린다).
export const fitNumber = (
  num: string,
  unit: string,
  width: number,
  opt: { max: number; min: number; step?: number; unitOf: (size: number) => number; gap: number },
): NumberFit => {
  const step = opt.step ?? 4;
  const widthAt = (size: number) => {
    const u = opt.unitOf(size);
    return boldEm(num) * size + (unit ? opt.gap + boldEm(unit) * u : 0);
  };
  for (let size = opt.max; size >= opt.min; size -= step) {
    const w = widthAt(size);
    if (w <= width) return { size, unit: opt.unitOf(size), width: Math.ceil(w), ok: true };
  }
  return { size: opt.min, unit: opt.unitOf(opt.min), width: Math.ceil(widthAt(opt.min)), ok: false };
};

// 여러 숫자를 같은 크기로 (막대 그래프처럼 줄마다 크기가 다르면 비교가 어긋나는 곳): 모두 들어가는 가장 큰 크기
export const fitNumbersSame = (
  items: { num: string; unit: string }[],
  width: number,
  opt: { max: number; min: number; step?: number; unitOf: (size: number) => number; gap: number },
): NumberFit => {
  const step = opt.step ?? 4;
  for (let size = opt.max; size >= opt.min; size -= step) {
    const fits = items.map((it) => fitNumber(it.num, it.unit, width, { ...opt, max: size, min: size }));
    if (fits.every((f) => f.ok)) return { size, unit: opt.unitOf(size), width: Math.max(0, ...fits.map((f) => f.width)), ok: true };
  }
  const fits = items.map((it) => fitNumber(it.num, it.unit, width, { ...opt, max: opt.min, min: opt.min }));
  return { size: opt.min, unit: opt.unitOf(opt.min), width: Math.max(0, ...fits.map((f) => f.width)), ok: false };
};
